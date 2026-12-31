package dev.taraq.gateway;
import android.app.Activity;
import android.content.*;
import android.telephony.SmsMessage;
import java.io.*;

public class Receipt extends BroadcastReceiver {
    static void report(Context c,String id,String status){
        SharedPreferences p=c.getSharedPreferences("jobs",0);
        String prior=p.getString(id+"status","");
        if(prior.equals("failed")||prior.equals("delivered"))return;
        p.edit().putString("last",status).putString(id+"status",status).commit();
        try{new File(c.getFilesDir(),"receipt."+id+"."+status).createNewFile();}
        catch(IOException ignored){}
    }
    public void onReceive(Context c,Intent i){
        String id=i.getStringExtra("id"),type=i.getStringExtra("type");
        if(type.equals("sent") && getResultCode()!=Activity.RESULT_OK){report(c,id,"failed");return;}
        if(type.equals("delivered")){
            byte[] bytes=i.getByteArrayExtra("pdu");
            if(bytes==null)return;
            SmsMessage m=SmsMessage.createFromPdu(bytes,i.getStringExtra("format"));
            if(m==null)return;
            int status=m.getStatus();
            if(status>=64){report(c,id,"failed");return;}
            if(status!=0)return;
        }
        SharedPreferences p=c.getSharedPreferences("jobs",0);
        p.edit().putBoolean(id+type+i.getIntExtra("part",-1),true).commit();
        for(int j=0;j<i.getIntExtra("count",1);j++)if(!p.getBoolean(id+type+j,false))return;
        report(c,id,type);
    }
}