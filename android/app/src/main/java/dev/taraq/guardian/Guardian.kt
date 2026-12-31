package dev.taraq.guardian

import android.annotation.SuppressLint
import android.app.Application
import android.content.Context
import android.location.*
import android.media.MediaPlayer
import android.os.SystemClock
import androidx.compose.runtime.*
import androidx.lifecycle.*
import androidx.room.Room
import kotlinx.coroutines.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import okhttp3.WebSocket
import org.json.JSONObject

class Guardian(app: Application): AndroidViewModel(app) {
    private val api = Service(app)
    private val db = Room.databaseBuilder(app,LocalStore::class.java,"drill.db").addMigrations(Upgrade).build()
    private val dao = db.dao()
    private val prefs = app.getSharedPreferences("settings", Context.MODE_PRIVATE)
    private val lock = Mutex()
    private var socket: WebSocket? = null
    // Loading audio can stall for seconds. One background lane owns the player so the countdown never waits.
    @OptIn(ExperimentalCoroutinesApi::class)
    private val audioLane = CoroutineScope(SupervisorJob()+Dispatchers.IO.limitedParallelism(1))
    private var sound: MediaPlayer? = null
    @Volatile private var cue = 0
    private var origin = 0L
    private var lastCue = -1
    var session by mutableStateOf<Session?>(null); private set
    var remaining by mutableLongStateOf(35000L); private set
    var loaded by mutableStateOf(false); private set
    var connection by mutableStateOf("Checking"); private set
    var online by mutableStateOf(false); private set
    var contact by mutableStateOf(prefs.getString("contact","").orEmpty()); private set
    var number by mutableStateOf(prefs.getString("number","").orEmpty()); private set
    var consent by mutableStateOf(prefs.getBoolean("sms",false)); private set
    var contactCall by mutableStateOf(""); private set
    var smsMeta by mutableStateOf("")
    var smsNote by mutableStateOf("")
    var contactSms by mutableStateOf(""); private set
    var audio by mutableStateOf(prefs.getBoolean("audio",true)); private set
    var fix by mutableStateOf<Location?>(null); private set
    // Separate, revocable permission. Off until the driver turns it on.
    var sharing by mutableStateOf(prefs.getBoolean("journey",false)); private set
    private val buffer = JourneyBuffer()
    private val map = viewModelScope.async(Dispatchers.IO,CoroutineStart.LAZY) {
        app.resources.openRawResource(R.raw.roads).bufferedReader().useLines { RoadMap.parse(it) }
    }
    var settings by mutableStateOf(false)
    private var gps: LocationListener? = null
    private val manager = app.getSystemService(LocationManager::class.java)

    var vehicleLine by mutableStateOf("")
    @Volatile private var simulatedOffline=false
    private var sampleTime=0L
    private fun reportImpact(id:String,result:String,reason:String) {
        viewModelScope.launch(Dispatchers.IO) {
            repeat(3) {
                try { api.reportImpact(id,result,reason);return@launch }
                catch(e:java.io.IOException){ delay(400) }
                catch(_:IllegalStateException){ return@launch }
            }
        }
    }
    private suspend fun sample() {
        val j=withContext(Dispatchers.IO){ api.signal() }
        if(!j.has("id")){
            if(session==null && fix?.provider=="simulator"){
                fix=null; buffer.clear();vehicleLine=""
                simulatedOffline=false
            }
            return
        }
        val id=j.getString("id")
        if(id==prefs.getString("lastSample",""))return
        val now=SystemClock.elapsedRealtime()
        val lat=j.getDouble("lat");val lon=j.getDouble("lon")
        val error=j.getDouble("accuracy");val speed=j.getDouble("speed")
        require(lat in -90.0..90.0 && lon in -180.0..180.0 && error>0 && error<=1000 && speed in 0.0..240.0)
        val impact=triggers(j.getDouble("g"),j.getDouble("threshold"),j.getBoolean("airbag"),j.getBoolean("rollover"))
        prefs.edit().putString("lastSample",id).apply()
        simulatedOffline=!j.getBoolean("network")
        if(session!=null){
            if(j.getBoolean("impact"))reportImpact(id,"rejected","Existing incident. Return to standby first.")
            return
        }
        if(fix?.provider!="simulator" || now-sampleTime>4000)buffer.clear()
        sampleTime=now
        fix=Location("simulator").apply {latitude=lat;longitude=lon;accuracy=error.toFloat();time=System.currentTimeMillis()}
        if(sharing)buffer.add(Fix("fix-$now",now,lat,lon,error))
        vehicleLine="Simulated · ${speed.toInt()} km/h · "+j.getDouble("g")+" g · "+j.getString("direction")
        if(j.getBoolean("impact")){
            if(impact){
                settings=false
                val v=JSONObject().put("source","simulator").put("impact_g",j.getDouble("g"))
                    .put("impact_direction",j.getString("direction")).put("pre_event_speed_kmh",speed)
                    .put("airbag_signal",j.getBoolean("airbag")).put("driver_response",j.getString("response"))
                for(key in listOf("engine","belt","rollover"))v.put(key,j.getBoolean(key))
                val reason=when{
                    j.getBoolean("rollover")->"Rollover signal"
                    j.getBoolean("airbag")->"Airbag signal"
                    else->"Impact at or above "+j.getDouble("threshold")+" g"
                }
                start(false,v,id,reason).join()
            } else {
                vehicleLine+=" · No alert"
                reportImpact(id,"below threshold","Below "+j.getDouble("threshold")+" g, no airbag or rollover")
            }
        }
    }
    init {
        viewModelScope.launch {
            session = dao.current()
            session?.let {
                origin = SystemClock.elapsedRealtime() - (System.currentTimeMillis()-it.started).coerceAtLeast(0)
            }
            updateTimer()
            loaded = true
            launch { while(isActive){
                try { sample() } catch(e:CancellationException){throw e} catch(_:Exception){}
                delay(260)
            } }
            launch { while(isActive) { updateTimer(); delay(80) } }
            while(isActive) {
                sync()
                delay(if(session==null) 1100 else 400)
            }
        }
    }

    private suspend fun save(s: Session) {
        dao.save(s)
        session = s
    }

    private val speech=Speech()
    var voiceReply by mutableStateOf(""); private set
    var unitLabel by mutableStateOf("")
    var approach by mutableStateOf("unknown")
    private fun play(id: Int, verify:()->Boolean={true}) {
        stopSound()
        if (!audio) return
        val mine = cue
        audioLane.launch {
            if(mine!=cue) return@launch
            val player = runCatching { MediaPlayer.create(getApplication<Application>(), id) }.getOrNull() ?: return@launch
            sound = player
            if(mine==cue && runCatching(verify).getOrDefault(false) && mine==cue)
                runCatching { player.start() }
            else {player.release();sound=null}
        }
    }
    fun stopSound() {
        cue++
        audioLane.launch { sound?.release(); sound = null }
    }

    private fun updateTimer() {
        val s = session ?: return
        val elapsed = SystemClock.elapsedRealtime()-origin
        val counting = s.phase=="countdown" && !s.manual && s.choice.isEmpty()
        remaining = if(counting) (35000L-elapsed).coerceIn(0,35000) else 0
        val step = when {
            s.phase!="countdown" || s.choice=="cancel_confirmed" -> 6
            remaining==0L -> 5
            elapsed>=30000 -> 4
            elapsed>=25000 -> 3
            elapsed>=15000 -> 2
            elapsed>=5000 -> 1
            else -> 0
        }
        if(step!=lastCue) {
            if(step==6) stopSound()
            else play(intArrayOf(R.raw.impact,R.raw.checkin,R.raw.checkin,R.raw.warning,R.raw.finalfive,R.raw.requested)[step])
            lastCue=step
        }
    }

    fun start(manual: Boolean, vehicle:JSONObject?=null, sampleId:String?=null, reason:String="") = viewModelScope.launch {
        lock.withLock {
            if(!loaded || session!=null){
                sampleId?.let {reportImpact(it,"rejected","Car not in standby")}
                return@withLock
            }
            speech.reset();voiceReply="";unitLabel="";approach="unknown";lastCue=-1
            origin=SystemClock.elapsedRealtime()
            val recent=if(sharing) buffer.freeze(origin) else emptyList()
            buffer.clear()
            val row=Session.begin(manual,fix,number,consent)
            save(if(vehicle==null)row else row.copy(payload=JSONObject(row.payload).put("vehicle",vehicle).toString()))
            updateTimer()
            sampleId?.let{reportImpact(it,"possible crash",reason)}
            if(recent.isNotEmpty()) describe(row,recent,origin)
        }
    }

    /** Runs beside the alert. A failure here only loses the extra context. */
    private fun describe(row: Session, recent: List<Fix>, trigger: Long) = viewModelScope.launch {
        val text=try {
            withContext(Dispatchers.Default) { Reconstruction.run(map.await(),recent,trigger)?.payload(row.started) }
        } catch(e: CancellationException) { throw e } catch(e: Exception) { null } ?: return@launch
        lock.withLock { session?.takeIf { it.id==row.id && it.phase!="cancelled" }?.let { save(it.copy(journey=text)) } }
    }

    fun decide(cancel: Boolean) = viewModelScope.launch {
        lock.withLock {
            val s=session ?: return@withLock
            if(s.choice.isNotEmpty() || s.manual || s.phase!="countdown" || remaining==0L) return@withLock
            if(cancel && !s.attempted) save(s.copy(phase="cancelled"))
            else save(s.copy(choice=if(cancel) "cancel_confirmed" else "help_now"))
            updateTimer()
        }
    }

    fun withdrawSms() {
        val row=session ?: return
        consent=false
        prefs.edit().putBoolean("sms",false).putString("withdraw",row.id).apply()
    }

    fun reportSafe() = viewModelScope.launch {
        lock.withLock {
            val s=session ?: return@withLock
            if(s.phase=="active" && s.choice!="cancel_confirmed")
                save(s.copy(choice="cancel_confirmed", delivered=false))
        }
    }

    fun finish() = viewModelScope.launch {
        lock.withLock {
            if(session?.phase !in listOf("cancelled","closed")) return@withLock
            socket?.cancel()
            socket=null
            dao.clear()
            session=null
            contactCall=""
            contactSms=""
            online=false
            stopSound()
        }
    }

    private suspend fun snapshot(json: JSONObject) = lock.withLock {
        val s=session ?: return@withLock
        if(json.optString("incident_id")!=s.id || json.optInt("version")<s.version) return@withLock
        val wasOnline=online
        val seq=json.optInt("dispatch_sequence")
        val status=json.getString("assignment")
        val active=json.getString("activation_state")=="active"
        val ticket=speech.update(seq,status,wasOnline && active)
        if((!active && s.phase=="active") || status!=s.assignment || ticket!=null)stopSound()
        voiceReply=json.optString("voice_reply")
        unitLabel=if(json.isNull("unit")) "" else " · "+json.optString("unit").take(16)
        approach=json.optJSONObject("journey")?.optJSONObject("travel_direction")?.optString("value")?.takeUnless{it=="null"}?:"unknown"
        val notifications=json.optJSONObject("contact_notifications")
        contactCall=notifications?.optString("call").orEmpty()
        val meta=json.optJSONObject("sms_detail")
        val at=meta?.optString("at").orEmpty()
        smsMeta=if(at.length>=19) " · "+meta?.optString("masked")+" · "+at.substring(11,19)+" UTC" else ""
        smsNote=meta?.optString("reason").orEmpty()
        contactSms=notifications?.optString("sms").orEmpty().replaceFirstChar{it.uppercase()}
        save(s.copy(phase=json.getString("activation_state"),version=json.getInt("version"),
            owner=!json.isNull("owner"),assignment=json.getString("assignment"),
            call=json.optJSONObject("call")?.optString("status").orEmpty(),
            desk=json.optJSONObject("call")?.takeIf { !it.isNull("desk_name") }?.optString("desk_name").orEmpty(),
            disputed=json.optBoolean("location_disputed"),updated=System.currentTimeMillis()))
        online=true
        connection="Connected"
        updateTimer()
        if(ticket!=null){
            play(if(status=="verified")R.raw.assigned else R.raw.revoked){
                val fresh=api.send(s,"read")
                fresh.optString("activation_state")=="active" &&
                    speech.valid(ticket,fresh.optInt("dispatch_sequence"),fresh.optString("assignment"))
            }
        }
    }

    private suspend fun sync() {
        if(simulatedOffline){if(online)stopSound();socket?.cancel();socket=null;online=false;connection="Offline";return}
        val pending=prefs.getString("withdraw","").orEmpty()
        if(pending.isNotEmpty() && session?.recorded!=false) {
            try {
                withContext(Dispatchers.IO){api.withdraw(pending)}
                prefs.edit().remove("withdraw").apply()
            } catch(e:CancellationException){throw e} catch(_:Exception){}
        }
        val s=session
        if(s==null) {
            val status=withContext(Dispatchers.IO){ api.health() }
            if(session==null) connection=status
            return
        }
        if(s.phase=="cancelled" || s.phase=="closed") {
            socket?.cancel()
            socket=null
            return
        }
        if(api.token().isEmpty()){ connection="Pair device"; return }
        try {
            if(!s.recorded) {
                lock.withLock {
                    val row=session ?: return
                    if(row.phase=="cancelled") return
                    if(!row.attempted) save(row.copy(attempted=true))
                }
                val upload=if(pending==s.id && !s.attempted)
                    s.copy(payload=JSONObject(s.payload).put("sms_consent",false).toString()) else s
                if(upload!==s)lock.withLock{session?.let{save(it.copy(payload=upload.payload))}}
                withContext(Dispatchers.IO){ api.send(upload,"create") }
                lock.withLock { session?.takeIf { it.id==s.id }?.let { save(it.copy(recorded=true)) } }
            }
            val row=session ?: return
            if(row.choice.isNotEmpty() && !row.delivered) {
                try { withContext(Dispatchers.IO){ api.send(row,"decision") } }
                catch(e: IllegalStateException) {
                    if(e is CancellationException || e.message!="HTTP 409") throw e
                    // The case may have ended while offline. Adopt its final state, otherwise keep the decision.
                    snapshot(withContext(Dispatchers.IO){ api.send(row,"read") })
                    if(session?.phase in listOf("cancelled","closed")) return
                    throw e
                }
                lock.withLock { session?.takeIf { it.id==row.id && it.choice==row.choice }?.let { save(it.copy(delivered=true)) } }
            }
            if(row.journey.isNotEmpty() && !row.journeySent) {
                // Rejected context is dropped. It must never block the alert.
                try { withContext(Dispatchers.IO){ api.send(row,"journey") } }
                catch(e: IllegalStateException) {
                    if(e is CancellationException || e.message !in listOf("HTTP 409","HTTP 422")) throw e
                }
                lock.withLock { session?.takeIf { it.id==row.id }?.let { save(it.copy(journeySent=true)) } }
            }
            if(socket==null || !online || row.updated==0L || System.currentTimeMillis()-row.updated>4000 || !row.delivered && row.choice.isNotEmpty()) {
                snapshot(withContext(Dispatchers.IO){ api.send(row,"read") })
            }
            if(socket==null && session?.id==row.id) {
                socket=api.subscribe(row.id,{ json -> viewModelScope.launch { snapshot(json) } },{
                    viewModelScope.launch { if(session?.id==row.id) { socket=null; online=false;stopSound() } }
                })
            }
        } catch(e: Exception) {
            if(e is CancellationException) throw e
            if(online)stopSound()
            online=false
            // The service has no record of this case. Send it again with its original IDs and trigger time.
            if(e.message=="HTTP 404") lock.withLock {
                session?.takeIf { it.recorded }?.let { save(it.copy(recorded=false,delivered=false,journeySent=false,version=0)) }
                socket?.cancel()
                socket=null
            }
            connection=when(e.message) {
                "HTTP 401","HTTP 403" -> "Check pairing"
                "HTTP 409","HTTP 422" -> "Review required"
                else -> "Offline"
            }
            delay(1200)
        }
    }

    fun configure(name: String, phone:String, enabled: Boolean, share: Boolean, sms:Boolean) {
        consent=sms && name.isNotBlank() && phone.isNotBlank()
        sharing=share
        if(!share) buffer.clear()
        contact=name.trim().take(40)
        number=if(contact.isEmpty()) "" else phone
        audio=enabled
        prefs.edit().putBoolean("sms",consent).putString("contact",contact).putString("number",number).putBoolean("audio",enabled).putBoolean("journey",share).apply()
        settings=false
    }

    @SuppressLint("MissingPermission")
    fun locate() {
        stopLocation()
        val provider=manager.getProviders(true).firstOrNull { it=="gps" || it=="network" } ?: return
        val listener=object: LocationListener {
            override fun onLocationChanged(value: Location) {
                if(SystemClock.elapsedRealtime()-sampleTime<4000)return
                fix=value
                if(sharing && value.hasAccuracy()) {
                    val at=value.elapsedRealtimeNanos/1_000_000
                    buffer.add(Fix("fix-$at",at,value.latitude,value.longitude,value.accuracy.toDouble()))
                }
            }
            override fun onProviderDisabled(name: String) { fix=null; buffer.clear() }
            override fun onProviderEnabled(name: String) {}
            @Deprecated("Compatibility") override fun onStatusChanged(p:String,status:Int,extras:android.os.Bundle?) {}
        }
        runCatching {
            gps=listener
            fix=manager.getLastKnownLocation(provider)
            manager.requestLocationUpdates(provider,1000L,0f,listener)
        }.onFailure { fix=null }
    }
    fun stopLocation(){ gps?.let { manager.removeUpdates(it) }; gps=null; fix=null; buffer.clear() }
    override fun onCleared(){ stopLocation(); stopSound(); socket?.cancel(); db.close() }
}
