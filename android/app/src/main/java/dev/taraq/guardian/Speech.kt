package dev.taraq.guardian

class Speech {
    private var last=-1
    private var current=""
    private var epoch=0
    @Synchronized fun reset(){ last=-1;current="";epoch++ }
    @Synchronized fun update(seq:Int,status:String,connected:Boolean):Int? {
        if(seq<last || (seq==last && current==status))return null
        val fresh=connected && last>=0 && seq>last
        current=status;last=seq;epoch++
        return if(fresh && status in listOf("verified","cancelled"))epoch else null
    }
    @Synchronized fun valid(ticket:Int,seq:Int,status:String)=ticket==epoch && seq==last && status==current
}
