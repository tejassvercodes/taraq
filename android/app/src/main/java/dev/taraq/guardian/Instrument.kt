package dev.taraq.guardian

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.*
import androidx.compose.ui.graphics.*
import androidx.compose.ui.graphics.drawscope.*
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.res.imageResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.*

val Paper = lightColorScheme(
    background = Color(0xFFF5F5F7), onBackground = Color(0xFF1D1D1F),
    surface = Color(0xFFFFFFFF), onSurface = Color(0xFF1D1D1F),
    surfaceVariant = Color(0xFFE5E5EA), onSurfaceVariant = Color(0xFF636366),
    outline = Color(0xFF73767C), outlineVariant = Color(0xFFE0E1E5),
    primary = Color(0xFFB91F19), onPrimary = Color.White,
    primaryContainer = Color(0xFFBF211B), onPrimaryContainer = Color.White
)
val Ink = darkColorScheme(
    background = Color(0xFF121214), onBackground = Color(0xFFF3F4F6),
    surface = Color(0xFF1C1C1F), onSurface = Color(0xFFF3F4F6),
    surfaceVariant = Color(0xFF2C2C2E), onSurfaceVariant = Color(0xFFC3C9CE),
    outline = Color(0xFF9BA4AB), outlineVariant = Color(0xFF39393E),
    primary = Color(0xFFFF8D7F), onPrimary = Color(0xFF201D1B),
    primaryContainer = Color(0xFFB82F28), onPrimaryContainer = Color.White
)
val colors: ColorScheme @Composable get() = MaterialTheme.colorScheme
val controlShape = androidx.compose.foundation.shape.RoundedCornerShape(14.dp)

enum class Glyph(val data:String) {
    SHIELD("M12 2 L21 5 V11 Q21 18 12 22 Q3 18 3 11 V5 Z M8 12 L11 15 L16 9"),
    OFFLINE("M4 4 L20 20 M6 10 A7 7 0 0 0 6 20 H15 M10 5 Q17 3 18 11 Q23 11 21 17"),
    CAR("M3 11 L6 5 H18 L21 11 M3 11 H21 V20 H18 V17 H6 V20 H3 Z M6 14 H8 M16 14 H18 M2 9 L4 10 M20 10 L22 9"),
    SOS("M3 21 H21 M6 21 V14 A6 6 0 0 1 18 14 V21 M12 2 V4 M3 6 L5 8 M21 6 L19 8"),
    PIN("M12 22 Q4 14 4 10 A8 8 0 1 1 20 10 Q20 14 12 22 Z M9.5 10 A2.5 2.5 0 1 0 14.5 10 A2.5 2.5 0 1 0 9.5 10"),
    AUDIO("M2 9 H6 L11 5 V19 L6 15 H2 Z M15 8 Q19 12 15 16 M18.5 5 Q25 12 18.5 19"),
    MUTE("M2 9 H6 L11 5 V19 L6 15 H2 Z M16 10 L21 15 M21 10 L16 15"),
    PEOPLE("M3 21 Q3 14 10 14 Q17 14 17 21 M6 7 A4 4 0 1 0 14 7 A4 4 0 1 0 6 7 M17 4 Q23 7 17 11 M18 14 Q22 15 22 20"),
    BACK("M20 12 H4 M11 5 L4 12 L11 19"),
    CHECK("M4 12 L10 18 L21 6"),
    TIMER("M12 4 A9 9 0 1 0 12 22 A9 9 0 1 0 12 4 M12 8 V13 L16 15 M10 1 H14"),
    GEAR("M10 2 H14 L15 5 L17 6 L20 5 L22 9 L20 11 V13 L22 15 L20 19 L17 18 L15 19 L14 22 H10 L9 19 L7 18 L4 19 L2 15 L4 13 V11 L2 9 L4 5 L7 6 L9 5 Z M8.5 12 A3.5 3.5 0 1 0 15.5 12 A3.5 3.5 0 1 0 8.5 12")
}

@Composable
fun Symbol(glyph: Glyph, width:Dp, tint:Color = colors.onBackground) {
    val path = remember(glyph) { PathParser().parsePathString(glyph.data).toPath() }
    Canvas(Modifier.size(width)) {
        scale(size.width/24, Offset.Zero) {
            drawPath(path,tint,style=Stroke(1.75f,cap=StrokeCap.Round,join=StrokeJoin.Round))
        }
    }
}

@Composable
fun ClockFace(ms:Long, modifier:Modifier) {
    val red = colors.primary
    val track = colors.surfaceVariant
    BoxWithConstraints(modifier, contentAlignment=Alignment.Center) {
        val d = minOf(maxWidth,maxHeight)*.9f
        Canvas(Modifier.size(d)) {
            val stroke = Stroke(width=size.width*.036f,cap=StrokeCap.Round)
            val inset=stroke.width/2
            drawCircle(track,radius=size.width/2-inset,style=stroke)
            drawArc(red,-90f,360f*ms/Countdown.LENGTH,false,Offset(inset,inset),
                Size(size.width-2*inset,size.height-2*inset),style=stroke)
        }
        Column(horizontalAlignment=Alignment.CenterHorizontally) {
            Text(((ms+999)/1000).toString(), fontSize=(d.value*.36f).sp,
                lineHeight=(d.value*.38f).sp,fontWeight=FontWeight.Bold,color=colors.onBackground)
            Text("seconds",fontSize=(d.value*.087f).sp,color=colors.onSurfaceVariant)
        }
    }
}
