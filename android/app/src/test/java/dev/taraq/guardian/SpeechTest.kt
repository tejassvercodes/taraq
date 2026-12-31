package dev.taraq.guardian
import org.junit.Test
import org.junit.Assert.*
class SpeechTest {
    private fun scenario(started:Boolean,finished:Boolean){
        val gate=Speech()
        gate.update(0,"unconfirmed",true)
        val old=gate.update(1,"verified",true)!!
        var playing=started && gate.valid(old,1,"verified") && !finished
        val correction=gate.update(2,"cancelled",true)!!
        playing=playing && gate.valid(old,1,"verified")
        assertFalse(playing)
        assertFalse(gate.valid(old,1,"verified"))
        assertTrue(gate.valid(correction,2,"cancelled"))
        assertNull(gate.update(1,"verified",true))
        gate.reset()
        assertNull(gate.update(2,"cancelled",false))
        assertNull(gate.update(2,"cancelled",true))
    }
    @Test fun before()=scenario(false,false)
    @Test fun during()=scenario(true,false)
    @Test fun after()=scenario(true,true)
}
