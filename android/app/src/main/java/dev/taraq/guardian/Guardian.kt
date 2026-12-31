package dev.taraq.guardian

import android.app.Application
import android.content.Context
import android.os.SystemClock
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.room.Room
import java.io.File
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import org.json.JSONObject

/** Connects the incident logic to this car: its settings, sound, location, storage and screen. */
class Guardian(app: Application) : AndroidViewModel(app) {
    private val prefs = app.getSharedPreferences("settings", Context.MODE_PRIVATE)
    private val db = Room.databaseBuilder(app, LocalStore::class.java, "drill.db").addMigrations(Upgrade).build()
    private val service = Service(app)
    private val prompts = Prompts(app) { audio }
    private val locator = Locator(app, viewModelScope) { sharing }
    private val clock = object : Ticker {
        override fun elapsed() = SystemClock.elapsedRealtime()
        override fun wall() = System.currentTimeMillis()
    }
    private val core = IncidentCore(SavedSession(db.dao(), prefs), service, clock, prompts, viewModelScope)
    private val simulator = Simulator(service, core, locator, prefs, viewModelScope) { crash(it) }

    var state by mutableStateOf(CoreState())
        private set
    var remaining by mutableLongStateOf(Countdown.LENGTH)
        private set
    var settings by mutableStateOf(false)
    var contact by mutableStateOf(prefs.getString("contact", "").orEmpty())
        private set
    var number by mutableStateOf(prefs.getString("number", "").orEmpty())
        private set
    var consent by mutableStateOf(prefs.getBoolean("sms", false))
        private set
    var audio by mutableStateOf(prefs.getBoolean("audio", true))
        private set

    // Separate, revocable permission. Off until the driver turns it on.
    var sharing by mutableStateOf(prefs.getBoolean("journey", false))
        private set
    private val visible = MutableStateFlow(true)
    val session get() = state.session
    val online get() = state.online
    val scene get() = locator.scene
    val vehicleLine get() = simulator.line

    init {
        viewModelScope.launch { core.state.collect { state = it } }
        viewModelScope.launch { core.remaining.collect { remaining = it } }
        viewModelScope.launch { simulator.run(visible) }
        core.start()
        if (sharing) locator.prepare()
    }

    private suspend fun trigger(manual: Boolean, vehicle: JSONObject? = null): Boolean {
        val alert = Alert(manual, locator.scene, vehicle, number, consent, contactKey(), locator.approach())
        return core.trigger(alert).also { if (it) locator.forget() }
    }

    private suspend fun crash(vehicle: JSONObject): Boolean {
        settings = false
        return trigger(manual = false, vehicle)
    }

    /** Sent to this car by install.ps1. Without it no contact is named, so nobody can be texted. */
    private fun contactKey() = runCatching {
        File(getApplication<Application>().filesDir, "contact.key").readText().trim()
            .chunked(2).map { it.toInt(16).toByte() }.toByteArray().also { require(it.size == 32) }
    }.getOrNull()

    fun start(manual: Boolean) = viewModelScope.launch { trigger(manual) }
    fun decide(cancel: Boolean) = core.decide(cancel)
    fun reportSafe() = core.reportSafe()
    fun finish() = core.finish()
    fun setVisible(on: Boolean) {
        visible.value = on
        core.setVisible(on)
    }

    fun locate() = locator.start()
    fun stopLocation() = locator.stop()
    fun stopSound() = prompts.stop()

    fun withdrawSms() {
        consent = false
        prefs.edit().putBoolean("sms", false).apply()
        core.withdrawTexts()
    }

    fun configure(name: String, phone: String, enabled: Boolean, share: Boolean, sms: Boolean) {
        contact = name.trim().take(40)
        number = if (contact.isEmpty()) "" else phone
        consent = sms && contact.isNotEmpty() && number.isNotEmpty()
        audio = enabled
        sharing = share
        if (share) locator.prepare() else locator.forget()
        prefs.edit().putBoolean("sms", consent).putString("contact", contact).putString("number", number)
            .putBoolean("audio", audio).putBoolean("journey", sharing).apply()
        settings = false
    }

    override fun onCleared() {
        stopLocation()
        stopSound()
        db.close()
    }
}
