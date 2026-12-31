package dev.taraq.guardian

import android.Manifest.permission.*
import android.content.pm.PackageManager.PERMISSION_GRANTED
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.*
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.semantics.*
import androidx.compose.ui.res.vectorResource
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId
import androidx.compose.ui.graphics.*
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.*
import androidx.compose.ui.res.painterResource
import kotlinx.coroutines.delay

class MainActivity: ComponentActivity() {
    private val vm by viewModels<Guardian>()
    private val gps = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { refreshGps() }
    private fun refreshGps() {
        if(checkSelfPermission(ACCESS_COARSE_LOCATION)==PERMISSION_GRANTED) vm.locate()
        else vm.stopLocation()
    }
    override fun onStart() { super.onStart(); vm.setVisible(true); refreshGps() }
    override fun onStop() { vm.setVisible(false); vm.stopLocation(); vm.stopSound(); super.onStop() }
    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContent {
            val prefs = remember { getSharedPreferences("appearance", MODE_PRIVATE) }
            var mode by remember { mutableStateOf(prefs.getString("mode","Auto") ?: "Auto") }
            var hour by remember { mutableIntStateOf(LocalTime.now().hour) }
            LaunchedEffect(Unit) {
                while(true) {
                    hour = LocalTime.now().hour
                    delay(1000)
                }
            }
            val dark = nightMode(mode,hour)
            val ask = { gps.launch(arrayOf(ACCESS_COARSE_LOCATION,ACCESS_FINE_LOCATION)) }
            BackHandler(vm.settings) { vm.settings=false }
            MaterialTheme(colorScheme=if(dark) Ink else Paper) {
                Surface(color=colors.background) {
                    BoxWithConstraints(Modifier.fillMaxSize().safeDrawingPadding()) {
                        val compact=maxHeight<490.dp || maxWidth<960.dp
                        val margin=if(compact) 20.dp else 32.dp
                        Column(Modifier.fillMaxSize()) {
                            Toolbar(vm,compact,margin)
                            if(vm.settings) Settings(vm,ask,mode,margin,compact) {
                                mode=it
                                prefs.edit().putString("mode",it).apply()
                            } else if(vm.state.loaded) Dashboard(vm,compact,margin)
                            else Column(Modifier.fillMaxSize(),verticalArrangement=Arrangement.Center,horizontalAlignment=Alignment.CenterHorizontally) {
                                Text("Restoring session…",fontSize=28.sp,fontWeight=FontWeight.SemiBold)
                                Text("Checking saved activity before enabling controls.",fontSize=19.sp,color=colors.onSurfaceVariant,modifier=Modifier.padding(top=12.dp))
                            }
                        }
                    }
                }
            }
        }
    }
}

internal fun nightMode(mode:String,hour:Int) = when(mode) {
    "Light" -> false
    "Dark" -> true
    else -> hour !in 6..17
}

private fun Snapshot.ContactText.sentTo() = runCatching {
    " · "+masked+" · "+OffsetDateTime.parse(at).atZoneSameInstant(ZoneId.of("Asia/Kolkata")).toLocalTime().withNano(0)+" IST"
}.getOrDefault("")

@Composable
private fun Toolbar(vm:Guardian,compact:Boolean,margin:Dp) {
    Row(Modifier.fillMaxWidth().height(if(compact) 56.dp else 68.dp)
        .padding(start=margin,end=margin-8.dp),verticalAlignment=Alignment.CenterVertically) {
        
        Text("TARAQ · TRAINING DRILL",color=colors.onBackground,fontSize=25.sp,letterSpacing=(-.5).sp,fontWeight=FontWeight.Bold)
        Spacer(Modifier.weight(1f))
        if(vm.session==null && vm.state.loaded) {
            TextButton(onClick={vm.settings=!vm.settings},modifier=Modifier.height(56.dp),shape=controlShape) {
                Symbol(if(vm.settings) Glyph.BACK else Glyph.GEAR,26.dp)
                Spacer(Modifier.width(12.dp))
                Text(if(vm.settings)"Back" else "Settings",fontSize=20.sp,color=colors.onBackground)
            }
        }
    }
    
}

@Composable
private fun ServiceLine(vm:Guardian,compact:Boolean) {
    val link=vm.state.link
    val available=link==Link.CONNECTED || link==Link.REACHABLE
    val status=when(link){
        Link.REACHABLE -> "Service available"
        Link.CONNECTED -> if(vm.online) "Service connected" else "Checking service…"
        Link.CHECKING -> "Checking service…"
        Link.UNPAIRED -> "Device not paired"
        Link.OFFLINE -> "Service offline"
        Link.UNAVAILABLE -> "Service unavailable"
        Link.CHECK_PAIRING -> "Check pairing"
        Link.REVIEW -> "Review required"
    }
    Row(verticalAlignment=Alignment.CenterVertically) {
        Symbol(if(available)Glyph.SHIELD else Glyph.OFFLINE,if(compact)24.dp else 31.dp)
        Spacer(Modifier.width(12.dp))
        Text(status,color=colors.onSurfaceVariant,fontSize=if(compact)17.sp else 22.sp,fontWeight=FontWeight.Medium)
    }
}

@Composable
private fun ColumnScope.Dashboard(vm:Guardian,compact:Boolean,margin:Dp) {
    val s=vm.session
    val ticking=vm.state.counting && s!=null
    val done=s?.phase in listOf("closed","cancelled")
    val cancel=s?.choice=="cancel_confirmed"
    val title=when {
        s==null -> "Guardian standby"
        s.phase=="cancelled" -> "Alert cancelled"
        s.phase=="closed" -> "Session closed"
        ticking -> "Possible crash"
        cancel && s.phase=="active" && s.delivered -> "Review requested"
        cancel -> "Cancelling alert"
        !vm.online || s.phase!="active" -> "Sending alert"
        else -> "Alert active"
    }
    val description=when {
        s==null && vm.state.link==Link.UNPAIRED -> "Pair this device to connect to the response service."
        s==null && vm.state.link==Link.OFFLINE -> "Alerts will wait on this device.\nReconnect the local service to send."
        s==null && vm.vehicleLine.isNotEmpty() -> vm.vehicleLine
        s==null -> "Review your location and connection status."
        done -> "No further actions are scheduled."
        cancel && !s.delivered -> "Cancellation unconfirmed. A drill call may still start."
        cancel -> "Your correction needs a coordinator’s review."
        ticking -> "Are you okay? The training alert activates when the timer ends."
        !vm.online -> "Delivery unconfirmed. Retrying the same incident."
        s.assignment=="cancelled" -> "The assignment was cancelled. A replacement is unconfirmed."
        s.assignment=="stale" -> "Unit not reconfirmed. Do not assume help is on the way."
        s.assignment=="verified" -> "A unit has been assigned. Arrival time is unknown."
        s.disputed -> "Travel direction or location needs checking.\nA coordinator will review it."
        else -> "Emergency response is simulated. Contact notifications are shown separately."
    }
    BoxWithConstraints(Modifier.fillMaxWidth().weight(1f).padding(horizontal=margin,vertical=16.dp)) {
        val narrow=maxWidth<680.dp
        if(narrow) {
            Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()),verticalArrangement=Arrangement.spacedBy(16.dp)) {
                Overview(vm,title,description,ticking,done,compact,Modifier.fillMaxWidth())
                Readiness(vm,ticking,done,Modifier.fillMaxWidth())
            }
        } else {
            Row(Modifier.fillMaxSize(),horizontalArrangement=Arrangement.spacedBy(20.dp)) {
                Overview(vm,title,description,ticking,done,compact,Modifier.weight(.60f).fillMaxHeight())
                Readiness(vm,ticking,done,Modifier.weight(.40f).fillMaxHeight())
            }
        }
    }
    Column(Modifier.fillMaxWidth().padding(horizontal=margin)) {
        if (s == null) {
            Text("TRAINING DRILL · Approved phones may receive calls and SMS. No emergency response.",
                fontSize=16.sp,color=colors.onSurfaceVariant,modifier=Modifier.padding(top=4.dp))
        }
        Row(Modifier.fillMaxWidth().padding(vertical=if(compact)12.dp else 17.dp).height(if(compact)65.dp else 86.dp),
            horizontalArrangement=Arrangement.spacedBy(16.dp)) {
            when {
                s==null -> {
                    Action("SOS",Glyph.SOS,true){vm.start(true)}
                }
                done -> Action("Return to standby",Glyph.BACK){vm.finish()}
                ticking -> {
                    Action("I’m Safe",Glyph.CHECK){vm.decide(true)}
                    Action("Help Now",Glyph.SOS,true){vm.decide(false)}
                }
                s.phase=="active" && !cancel -> Action("Report I’m safe for review",Glyph.CHECK){vm.reportSafe()}
                else -> Box(Modifier.fillMaxSize(),contentAlignment=Alignment.Center) {
                    Text(if(vm.online)"Awaiting coordinator review" else "Check service and device pairing",fontSize=20.sp,modifier=Modifier.verticalScroll(rememberScrollState()))
                }
            }
        }
    }
}

@Composable
private fun Overview(vm:Guardian,title:String,description:String,ticking:Boolean,done:Boolean,compact:Boolean,modifier:Modifier) {
    Surface(modifier,shape=RoundedCornerShape(22.dp),color=colors.surface,
        border=BorderStroke(1.dp,colors.outlineVariant),shadowElevation=1.dp) {
        Column(Modifier.padding(if(compact)22.dp else 28.dp).verticalScroll(rememberScrollState())) {
            if(done) Row(verticalAlignment=Alignment.CenterVertically) {
                Symbol(Glyph.CHECK,24.dp)
                Text("Training session complete",fontSize=18.sp,color=colors.onSurfaceVariant,modifier=Modifier.padding(start=12.dp))
            } else ServiceLine(vm,compact)
            Spacer(Modifier.height(if(compact)18.dp else 26.dp))
            Text(title,fontSize=if(compact)44.sp else 56.sp,lineHeight=if(compact)48.sp else 60.sp,
                fontWeight=FontWeight.SemiBold,letterSpacing=(-1.5).sp,modifier=Modifier.semantics { heading() })
            Spacer(Modifier.height(16.dp))
            Text(description,fontSize=20.sp,lineHeight=28.sp,color=colors.onSurfaceVariant)
            Spacer(Modifier.height(24.dp))
            HorizontalDivider(color=colors.outlineVariant)
            Text(when {
                vm.session==null -> "Location and travel direction are shared according to your settings."
                ticking -> "Choose I’m Safe to cancel, or Help Now to skip the wait."
                done -> "You can return to standby when you’re ready."
                else -> "Incident "+vm.session!!.id.take(8).uppercase()+if(!vm.online) " · Status may be stale" else " · Approach: "+vm.state.latest?.approach.orEmpty().ifEmpty { "unknown" }
            },fontSize=17.sp,lineHeight=23.sp,color=colors.onSurfaceVariant,modifier=Modifier.padding(top=16.dp))
        }
    }
}

@Composable
private fun Readiness(vm:Guardian,ticking:Boolean,done:Boolean,modifier:Modifier) {
    Surface(modifier,shape=RoundedCornerShape(22.dp),color=colors.surface,
        border=BorderStroke(1.dp,colors.outlineVariant),shadowElevation=1.dp) {
        if(ticking) Column(Modifier.padding(20.dp),horizontalAlignment=Alignment.CenterHorizontally) {
            Text("Alert activates in",fontSize=20.sp,fontWeight=FontWeight.Medium)
            ClockFace(vm.remaining,Modifier.fillMaxWidth().weight(1f).heightIn(min=160.dp))
            Text("Training countdown",fontSize=17.sp,color=colors.onSurfaceVariant)
        } else Column(Modifier.padding(24.dp).verticalScroll(rememberScrollState())) {
            val active=vm.session!=null && !done
            Text(if(active)"Response status" else if(done)"Session summary" else "Readiness",fontSize=25.sp,
                fontWeight=FontWeight.SemiBold,modifier=Modifier.semantics { heading() })
            Spacer(Modifier.height(14.dp))
            if(active || done) {
                val s=vm.session!!
                Detail(Glyph.SOS,"Dispatcher call",when(s.call) {
                    "" -> "Not started"
                    "blocked" -> "Awaiting desk selection"
                    else -> s.call.replace('_',' ').replaceFirstChar { it.uppercase() }+if(s.desk.isBlank()) "" else " · "+s.desk
                })
                val reply=when(vm.state.latest?.voiceReply) {
                    "accepted" -> "Request accepted · dispatch unconfirmed"
                    "declined" -> "Request declined"
                    "dispatched" -> "Unit dispatched · reported by phone"
                    else -> ""
                }
                Detail(Glyph.SHIELD,"Ambulance"+vm.state.latest?.unit.orEmpty().let { if(it.isEmpty()) "" else " · "+it.take(16) },if(active && s.assignment=="unconfirmed" && reply.isNotEmpty()) reply else if(s.assignment=="stale") "Not reconfirmed" else s.assignment.replace('_',' ').ifBlank { "Unconfirmed" }.replaceFirstChar { it.uppercase() },false)
                val text=vm.state.latest?.text
                if (text==null || text.status.isEmpty()) Detail(Glyph.PEOPLE,"Trusted contact SMS","Status unavailable") else {
                    HorizontalDivider(color=colors.outlineVariant)
                    Detail(Glyph.PEOPLE,"Trusted contact SMS"+text.sentTo(),text.status.replace('_',' ').replaceFirstChar { it.uppercase() }+
                        if(text.reason.isBlank())"" else " · "+text.reason,false)
                    if(active && vm.consent) TextButton(onClick={vm.withdrawSms()}){Text("Stop further SMS")}
                }
                if(!vm.online && !done) Text("Last known status. Reconnecting does not confirm assistance.",fontSize=16.sp,lineHeight=22.sp,color=colors.onSurfaceVariant,modifier=Modifier.padding(top=14.dp))
            } else {
                var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
                LaunchedEffect(Unit) { while(true){delay(1000);now=System.currentTimeMillis()} }
                val fix=vm.scene?.takeIf { now-it.time in 0..60000L }
                Detail(Glyph.PIN,"Location",if(fix==null)"Unavailable" else "GPS ±"+fix.accuracy.toInt()+" m")
                Detail(if(vm.audio)Glyph.AUDIO else Glyph.MUTE,"Voice prompts",if(vm.audio)"On" else "Off")
                Detail(Glyph.PEOPLE,"Test contact",if(vm.contact.isBlank())"Not set" else "Saved locally",false)
            }
        }
    }
}

@Composable
private fun Detail(icon:Glyph,label:String,value:String,divider:Boolean=true) {
    Row(Modifier.fillMaxWidth().padding(vertical=8.dp),verticalAlignment=Alignment.CenterVertically) {
        Symbol(icon,27.dp)
        Column(Modifier.padding(start=16.dp).weight(1f)) {
            Text(label,fontSize=20.sp,fontWeight=FontWeight.Medium)
            Text(value,fontSize=18.sp,lineHeight=24.sp,color=colors.onSurfaceVariant,modifier=Modifier.padding(top=3.dp))
        }
    }
    if(divider) HorizontalDivider(color=colors.outlineVariant)
}

@Composable
private fun RowScope.Action(label:String,icon:Glyph,primary:Boolean=false,onTap:()->Unit) {
    val fg=if(primary)colors.onPrimaryContainer else colors.onBackground
    Button(onClick=onTap,modifier=Modifier.weight(1f).fillMaxHeight(),shape=controlShape,
        colors=ButtonDefaults.buttonColors(containerColor=if(primary)colors.primaryContainer else colors.surfaceVariant,contentColor=fg)) {
        Symbol(icon,34.dp,fg)
        Spacer(Modifier.width(16.dp))
        Text(label,fontSize=23.sp,fontWeight=FontWeight.SemiBold)
    }
}

@Composable
private fun ColumnScope.Settings(vm:Guardian,ask:()->Unit,mode:String,margin:Dp,compact:Boolean,saveMode:(String)->Unit) {
    var contact by remember { mutableStateOf(vm.contact) }
    var number by remember { mutableStateOf(vm.number) }
    var audio by remember { mutableStateOf(vm.audio) }
    var selected by remember { mutableStateOf(mode) }
    var sms by remember {mutableStateOf(vm.consent)}
    var share by remember { mutableStateOf(vm.sharing) }
    Column(Modifier.fillMaxWidth().weight(1f).padding(horizontal=margin,vertical=16.dp).background(colors.surface,RoundedCornerShape(22.dp)).verticalScroll(rememberScrollState()).padding(24.dp),
        verticalArrangement=Arrangement.spacedBy(if(compact)10.dp else 18.dp)) {
        Row(verticalAlignment=Alignment.CenterVertically) {
            Column(Modifier.weight(1f)){
                Text("Appearance",fontSize=22.sp,fontWeight=FontWeight.Bold)
                Text(if(selected=="Auto")"Light 06:00–18:00, then dark · local time" else "Fixed until changed",
                    color=colors.onSurfaceVariant,fontSize=16.sp)
            }
            Row(Modifier.weight(1f).background(colors.surfaceVariant,controlShape).padding(4.dp)) {
                for(item in listOf("Auto","Light","Dark")) {
                    val chosen=item==selected
                    Button({selected=item},shape=controlShape,modifier=Modifier.weight(1f).height(52.dp).semantics { this.selected=chosen },
                        colors=ButtonDefaults.buttonColors(containerColor=if(chosen) colors.onBackground else Color.Transparent,
                            contentColor=if(chosen) colors.background else colors.onBackground),contentPadding=PaddingValues(2.dp)) {
                        Text(item,fontSize=19.sp)
                    }
                }
            }
        }
        HorizontalDivider(color=colors.outlineVariant)
        Row(verticalAlignment=Alignment.CenterVertically) {
            Text("Offline English prompts",Modifier.weight(1f),fontSize=21.sp)
            Switch(checked=audio,onCheckedChange={audio=it},colors=SwitchDefaults.colors(checkedTrackColor=colors.onBackground,checkedThumbColor=colors.background),modifier=Modifier.semantics {contentDescription="Offline English prompts"})
        }
        Row(verticalAlignment=Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Share travel direction in an alert",fontSize=21.sp)
                Text("Keeps the last 30 seconds in memory. Only a summary is sent.",color=colors.onSurfaceVariant,fontSize=16.sp)
            }
            Switch(checked=share,onCheckedChange={share=it},colors=SwitchDefaults.colors(checkedTrackColor=colors.onBackground,checkedThumbColor=colors.background),modifier=Modifier.semantics {contentDescription="Share travel direction"})
        }
        Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.spacedBy(16.dp)){
            OutlinedTextField(contact,{contact=it.take(40)},label={Text("Test contact alias")},singleLine=true,
                shape=controlShape,modifier=Modifier.weight(1f))
            OutlinedTextField(number,visualTransformation=androidx.compose.ui.text.input.PasswordVisualTransformation(),onValueChange={sms=false;number=it.filter { c->c.isDigit() || c=='+' }.take(16)},
                label={Text("Test number (optional)")},singleLine=true,shape=controlShape,modifier=Modifier.weight(1f))
        }
        Row(verticalAlignment=Alignment.CenterVertically){
            Text("Contact agreed to drill SMS",Modifier.weight(1f),fontSize=20.sp)
            Switch(checked=sms,onCheckedChange={sms=it})
        }
        Text("Use your own approved test number or a consenting tester’s number. Clear the alias to remove the contact.",color=colors.onSurfaceVariant,fontSize=16.sp)
        Text("Location is optional. Only a recent fix is included with an alert.",color=colors.onSurfaceVariant,fontSize=17.sp)
        HorizontalDivider(color=colors.outlineVariant)
        Text("Developer tools",fontSize=20.sp,fontWeight=FontWeight.SemiBold)
        TextButton(onClick={
            vm.settings=false
            vm.start(false)
        },modifier=Modifier.heightIn(min=52.dp)) {
            Text("Run local crash drill",fontSize=18.sp)
        }

    }
    Row(Modifier.fillMaxWidth().padding(horizontal=margin,vertical=12.dp).height(if(compact)60.dp else 72.dp),
        horizontalArrangement=Arrangement.spacedBy(16.dp)){
        Action("Allow location",Glyph.PIN, false, ask)
        Action("Save settings",Glyph.CHECK,false){saveMode(selected);vm.configure(contact,number,audio,share,sms)}
    }
}
