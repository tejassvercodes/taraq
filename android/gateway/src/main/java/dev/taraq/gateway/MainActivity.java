package dev.taraq.gateway;
import android.app.*;
import android.os.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.telephony.SmsManager;
import android.widget.*;
import android.view.Gravity;
import java.io.*;
import java.nio.file.Files;
import java.util.ArrayList;
import org.json.JSONObject;

public class MainActivity extends Activity {
    Handler loop=new Handler(Looper.getMainLooper());
    TextView label;
    Button button;
    boolean armed;
    File ready;
    public void onCreate(Bundle b){
        super.onCreate(b);
        ready=new File(getFilesDir(),"ready");
        LinearLayout view=new LinearLayout(this);
        view.setGravity(Gravity.CENTER);view.setOrientation(LinearLayout.VERTICAL);
        view.setPadding(48,40,48,40);
        label=new TextView(this); label.setTextSize(21);
        button=new Button(this);
        button.setText("Enable drill SMS");
        button.setOnClickListener(v->{
            if(checkSelfPermission("android.permission.SEND_SMS")!=PackageManager.PERMISSION_GRANTED){
                requestPermissions(new String[]{"android.permission.SEND_SMS"},1);return;
            }
            armed=!armed;
            button.setText(armed?"Stop sending":"Enable drill SMS");
            if(!armed)ready.delete();
        });
        view.addView(label);view.addView(button);setContentView(view);
    }
    public void onResume(){super.onResume();loop.post(this::tick);}
    public void onPause(){loop.removeCallbacksAndMessages(null);ready.delete();armed=false;super.onPause();}
    void tick(){
        button.setText(armed?"Stop sending":"Enable drill SMS");
        String state=getSharedPreferences("jobs",0).getString("last","unknown");
        label.setText("TRAINING DRILL\n\nUSB SMS gateway\n"+(armed?"Enabled":"Stopped")+
          "\nLatest callback: "+state+"\n\nReal SIM messages may cost money. Use only with consenting test contacts.\n");
        try{
            if(armed){
                Files.write(ready.toPath(),Long.toString(System.currentTimeMillis()).getBytes());
                File f=new File(getFilesDir(),"job");
                if(f.exists()){
                    JSONObject o=new JSONObject(new String(Files.readAllBytes(f.toPath())));
                    if(f.delete())send(o);
                }
            }
        }catch(Exception ex){armed=false;ready.delete();}
        loop.postDelayed(this::tick,350);
    }
    ArrayList<PendingIntent> callbacks(String id,String type,int n){
        ArrayList<PendingIntent> list=new ArrayList<>();
        for(int i=0;i<n;i++){
            Intent intent=new Intent(this,Receipt.class).setAction(id+"."+type+"."+i)
              .putExtra("id",id).putExtra("type",type).putExtra("count",n).putExtra("part",i);
            list.add(PendingIntent.getBroadcast(this,0,intent,(Build.VERSION.SDK_INT>=31?PendingIntent.FLAG_MUTABLE:0)|PendingIntent.FLAG_ONE_SHOT));
        }
        return list;
    }
    void send(JSONObject o)throws Exception{
        String id=o.getString("id"),to=o.getString("to"),text=o.getString("text");
        SharedPreferences p=getSharedPreferences("jobs",0);
        if(!id.matches("[a-f0-9]{32}")||p.contains(id)||!p.edit().putBoolean(id,true).commit())return;
        if(!to.matches("\\+[1-9][0-9]{7,14}")||!text.startsWith("TRAINING DRILL ")||
          Math.abs(System.currentTimeMillis()-o.getLong("at"))>3000){Receipt.report(this,id,"failed");return;}
        try{
            SmsManager m=SmsManager.getDefault();
            ArrayList<String> parts=m.divideMessage(text);
            m.sendMultipartTextMessage(to,null,parts,callbacks(id,"sent",parts.size()),callbacks(id,"delivered",parts.size()));
        }catch(RuntimeException e){Receipt.report(this,id,"failed");}
    }
}