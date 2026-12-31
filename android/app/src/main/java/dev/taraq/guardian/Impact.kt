package dev.taraq.guardian

fun triggers(g:Double, threshold:Double, airbag:Boolean, rollover:Boolean):Boolean {
    require(g in 0.0..100.0 && threshold in 1.21..8.0)
    return airbag || rollover || g >= threshold
}
