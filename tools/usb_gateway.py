"""Local USB transport. Only a paired debuggable gateway can read private app files."""
import json, time, subprocess, sys, re, os
from pathlib import Path
import httpx

root=Path(__file__).resolve().parents[1]
adb=Path(os.environ.get("ANDROID_HOME",Path.home()/"AppData/Local/Android/Sdk"))/"platform-tools/adb.exe"
serial=sys.argv[1]
if serial.startswith("emulator") or ":" in serial:raise SystemExit("Select the USB SIM phone")
def shell(cmd,data=None):
    return subprocess.run([str(adb),"-s",serial,"shell","run-as dev.taraq.gateway sh -c '"+cmd+"'"],
           input=data,capture_output=True,timeout=3,check=True).stdout.decode().strip()

port=int(sys.argv[2]) if len(sys.argv)>2 else 8040
with httpx.Client(base_url=f"http://127.0.0.1:{port}",trust_env=False,
        headers={"Authorization":"Bearer "+json.loads((root/".local/tokens.json").read_text())["gateway"]}) as client:
    if not client.get("/health").json().get("live_sms"):raise SystemExit("Live SMS is off")
    while True:
        time.sleep(.5)
        try:
            names=shell("ls files").splitlines()
            for name in sorted(names,key=lambda n:n.endswith("delivered")):
                match=re.fullmatch(r"receipt\.([a-f0-9]{32})\.(sent|delivered|failed)",name)
                if match:
                    res=client.post("/gateway/"+"/".join(match.groups()))
                    if res.is_success:shell("rm files/"+name)
            if "ready" not in names or "job" in names:continue
            if abs(time.time()*1000-int(shell("cat files/ready")))>1800:continue
            at=int(time.time()*1000)
            job=client.post("/gateway/next").raise_for_status().json()
            if job:
                shell("cat > files/input && mv files/input files/job",json.dumps(dict(job,at=at)).encode())
        except (ValueError,subprocess.SubprocessError,httpx.HTTPError):
            print("USB or service unavailable. No automatic resend.")
