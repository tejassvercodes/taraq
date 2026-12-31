import argparse
from pathlib import Path
import uvicorn
from dotenv import load_dotenv
from backend.config import ROOT, credentials
from backend.settings import Settings
from backend.main import create_app

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port",type=int,default=8040)
    parser.add_argument("--simulate",action="store_true")
    parser.add_argument("--live",action="store_true")
    parser.add_argument("--serial",default="emulator-5576")
    parser.add_argument("--open-pages",action="store_true")
    args = parser.parse_args()
    if args.live and args.simulate:parser.error("Select one mode")
    if args.live:
        load_dotenv(Path(__file__).with_name(".env"), override=True, interpolate=False)
    if args.live:
        from preflight import check
        if not check(args.serial,args.port,True):raise SystemExit("Live preflight failed")
        if input("Billable TRAINING DRILL. Type START LIVE to enable configured channels: ")!="START LIVE":
            raise SystemExit("Cancelled")
    settings = Settings(None if args.live else {})
    keys = credentials()
    database = "exercise.sqlite" if settings.calls or settings.sms else "demo-simulation.sqlite"
    app = create_app(ROOT / database, keys, settings=settings)
    for page in ("simulator",):
        print(f"http://127.0.0.1:{args.port}/{page}")
    if args.open_pages:
        import threading,webbrowser,time
        server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=args.port,access_log=False))
        def open_pages():
            while not server.started:time.sleep(.2)
            if args.live:
                import subprocess,os
                sdk=Path(os.environ.get("ANDROID_HOME") or Path.home()/"AppData/Local/Android/Sdk")
                subprocess.run([str(sdk/"platform-tools/adb.exe"),"-s",args.serial,"shell","am","start","-n","dev.taraq.guardian/.MainActivity"],check=True)
            for page in ("simulator",):
                webbrowser.open_new_tab(f"http://127.0.0.1:{args.port}/{page}")
        threading.Thread(target=open_pages,daemon=True).start()
        server.run()
        raise SystemExit()
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
