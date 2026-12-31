package dev.taraq.guardian
import org.junit.Test
import org.junit.Assert.*
class ImpactTest {
 @Test fun decision() {
    assertFalse(triggers(1.2,5.0,false,false))
    assertTrue(triggers(8.0,5.0,false,false))
    assertTrue(triggers(0.0,5.0,true,false))
    assertTrue(triggers(0.0,5.0,false,true))
 }
}
