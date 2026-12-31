"""Non-sending local readiness check. No provider clients are called."""
import argparse, hashlib, os, socket, sqlite3, subprocess
from pathlib import Path
from xml.etree import ElementTree as ET
from dotenv import load_dotenv
from backend.config import ROOT, credentials
from backend.settings import Settings
from backend.communications import contact_digest
from backend.store import Store
from backend.delivery import quota_used

BASE=ROOT.parent
APK=BASE/"android/app/build/outputs/apk/debug/app-debug.apk"
PACKAGE="dev.taraq.guardian"
ADB=Path(os.getenv("ANDROID_HOME") or Path.home()/"AppData/Local/Android/Sdk")/"platform-tools/adb.exe"


def check(serial,port=8040,live=False):
    errors=[]
    def report(name,ok,fix="",required=True):
        label="NOT CHECKED" if ok is None else ("PASS" if ok else "FAIL")
        print(label,name,("- "+fix) if ok is not True else "")
        if required and ok is not True:errors.append(name)
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1",port))
        except OSError:
            report(f"Port {port}",False,"Already in use or unavailable. Release it yourself.")
            return False
    report(f"Port {port}",True)
    load_dotenv(BASE/".env",override=True,interpolate=False)
    try:
        cfg=Settings()
    except ValueError as exc:
        report("Settings",False,"Check "+str(exc) if all(not c.isdigit() for c in str(exc)) else "Check provider settings")
        return False
    print("Configured live services: calls", "ON" if cfg.calls else "OFF", "SMS","ON" if cfg.sms else "OFF")
    report("Live services requested",cfg.calls or cfg.sms,"Set the required LIVE switches only after approval",live)
    for key in "DISPATCHER_NUMBER APPROVED_RECIPIENTS DRILL_AGENT_CONFIRMED LIVE_CALLS".split():
        ok=bool(os.getenv(key,"").strip()) if key not in ("LIVE_CALLS","DRILL_AGENT_CONFIRMED") else os.getenv(key,"").lower() in ("1","true")
        report(key,ok,"Confirm dispatcher and published drill version before enabling",cfg.calls or not live)
    report("Fast2SMS",cfg.sms and cfg.provider=="fast2sms","Configure the SMS provider and approval list",cfg.sms or not live)
    try:
        keys=credentials()
        store=Store(ROOT/"exercise.sqlite")
        with store.transaction(True) as db:
            report("Live DB integrity",db.execute("PRAGMA quick_check").fetchone()[0]=="ok","Check database")
            queued=db.execute("SELECT count(*) FROM outbox WHERE status='queued'").fetchone()[0]+db.execute("SELECT count(*) FROM jobs WHERE status='queued'").fetchone()[0]
            report("No pending live jobs",queued==0,"Review old jobs before starting")
            for kind,enabled in (("CALL",cfg.calls),("SMS",cfg.sms)):
                used=quota_used(db,kind)
                left=max(0,cfg.limits[kind+"_TOTAL"]-used)
                report(f"{kind} remaining {left}",left>0 and cfg.limits[kind+"_PER_CASE"]>0,"No allowance",enabled)
    except (OSError,ValueError,sqlite3.Error):
        report("Database or identities",False,"Check .local permissions and database")
        return False
    def adb(*args):
        return subprocess.run([str(ADB),"-s",serial,*args],capture_output=True,check=True,timeout=15).stdout
    try:
        local_emulator = serial.startswith("emulator-") or (
            serial.startswith("127.0.0.1:") and serial.split(":")[1].isdigit()
            and adb("shell","getprop","ro.kernel.qemu").strip() == b"1"
        )
        connected=local_emulator and b"android.hardware.type.automotive" in adb("shell","pm","list","features")
    except (OSError,subprocess.SubprocessError):connected=False
    report("AAOS emulator",connected,"Boot the AAOS emulator or select the correct serial")
    def probe(name,fn,fix,needed=True):
        try:result=fn() if connected else None
        except Exception:result=None
        report(name,result,fix,needed)
    fix="Build :app:assembleDebug and run simulate to install and pair"
    def private(path):
        user=adb("shell","am","get-current-user").decode().strip()
        return adb("shell","run-as",PACKAGE,"--user",user,"cat",path).strip()
    def latest():
        path=adb("shell","pm","path",PACKAGE).decode().splitlines()[0].split(":",1)[1]
        installed=adb("shell","sha256sum",path).split()[0].decode()
        sources=BASE/"android/app/src/main"
        return APK.is_file() and APK.stat().st_mtime>=max(f.stat().st_mtime for f in sources.rglob("*") if f.is_file()) and installed==hashlib.sha256(APK.read_bytes()).hexdigest()
    probe("APK matches local build",latest,fix)
    probe("Vehicle pairing",lambda:private("files/vehicle.token").decode()==keys["vehicle"],fix)
    try:prefs=ET.fromstring(private("shared_prefs/settings.xml")) if connected else None
    except Exception:prefs=None
    def approved():
        number=prefs.findtext("./string[@name='number']","").strip()
        return bool(prefs.findtext("./string[@name='contact']","").strip()) and contact_digest(number) in cfg.sms_numbers
    probe("Approved saved contact",approved,"Match an approved private contact in car settings",cfg.sms)
    for key,label in (("sms","SMS consent"),("journey","Direction sharing"),("audio","Sound prompts")):
        def enabled():
            el=prefs.find("./boolean[@name='"+key+"']")
            return key=="audio" if el is None else el.get("value")=="true"
        probe(label,enabled,"Check car settings with the contact's permission",key!="sms" or cfg.sms)
    print("NOT CHECKED Agent variables, actual phone connection, balances and SMS approval require provider verification or a separately authorised live test.")
    return not errors


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--serial",default="emulator-5576")
    p.add_argument("--port",type=int,default=8040)
    p.add_argument("--live",action="store_true")
    a=p.parse_args()
    raise SystemExit(0 if check(a.serial,a.port,a.live) else 1)
