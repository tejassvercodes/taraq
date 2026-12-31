"""Atomic reservations. No provider request inside a database transaction."""
import re
from uuid import uuid4
from urllib.parse import quote
import httpx
from .communications import submit_call,desk_request
from .store import fetch,save
from .engine import emit,iso,check_read_back


def variables(s):
    from datetime import datetime, timedelta, timezone
    journey=s.get("journey") or {}
    loc=s.get("location") or {}
    def field(name):
        value=(journey.get(name) or {}).get("value") or loc.get(name)
        return value if value and re.fullmatch(r"[\w .,'/-]{1,96}",value) else None
    place,road=field("landmark"),field("road")
    point=" near ".join(x for x in (road,place) if x)
    if not point and loc.get("status")=="fix":
        point=f'{loc["latitude"]:.5f}, {loc["longitude"]:.5f}'
    try:
        stamp=datetime.fromisoformat(s["crash_time"]).astimezone(
            timezone(timedelta(hours=5,minutes=30))).strftime("%d %b %Y %I:%M %p IST")
    except (ValueError,KeyError,TypeError):
        stamp="unknown"
    return dict(crash_time=stamp,location=point or "unknown",
                travel_direction=field("travel_direction") or "unknown",
                driver_response=(s.get("vehicle") or {}).get("driver_response") or "unknown")


def quota_used(db,channel):
    return db.execute("""SELECT count(*) FROM jobs WHERE channel=? AND live=1
        AND (channel!='SMS' OR NOT EXISTS
            (SELECT 1 FROM prior_sms_allowance WHERE job_id=jobs.id))
        AND (channel!='CALL' OR NOT EXISTS
            (SELECT 1 FROM prior_call_allowance WHERE job_id=jobs.id))""",(channel,)).fetchone()[0]


def available(db,cfg,channel,iid):
    count=quota_used(db,channel)
    total=db.execute("SELECT count(*) FROM jobs WHERE incident=? AND channel=? AND live=1",
                     (iid,channel)).fetchone()[0]
    return count<cfg.limits[channel+"_TOTAL"] and total<cfg.limits[channel+"_PER_CASE"]


def reserve(store):
    cfg=store.settings
    with store.transaction(True) as db:
        row=db.execute("SELECT incident FROM outbox WHERE status='queued' ORDER BY rowid LIMIT 1").fetchone()
        if not row:return
        iid=row[0]
        s=fetch(db,iid)
        now=store.clock()
        status="result_unknown" if cfg.calls else "simulated"
        if (s["activation_state"]!="active" or s.get("location_disputed") or
            "late_cancellation_review" in s["flags"] or now-s.get("activation_time",0)>60 or
            s.get("channels",[None])[0]!=cfg.calls):
            status="suppressed"
        elif cfg.calls and not available(db,cfg,"CALL",iid):
            status="limit_reached"
        db.execute("UPDATE outbox SET status=? WHERE incident=?",(status,iid))
        job=uuid4().hex
        if not db.execute("INSERT OR IGNORE INTO jobs VALUES(?,?, 'CALL',0,?,?,?)",
                          (job,iid,now,status,status=="result_unknown")).rowcount:return
        s["provider"]=dict(status=status,at=iso(now),variables=variables(s),revision=s["location"]["revision"])
        record(db,s,now,status)
        if status=="result_unknown":return iid,s["provider"]["variables"]


def record(db,s,now,status):
    s["provider"].update(status=status,updated=iso(now))
    s["contact_notifications"]["call"]=status
    s["call"]["status"]=status
    db.execute("UPDATE jobs SET status=? WHERE incident=? AND channel='CALL'",(status,s["incident_id"]))
    db.execute("UPDATE outbox SET status=? WHERE incident=?",(status,s["incident_id"]))
    emit(db,s,now,"dispatcher_call_"+status,actor="sarvam" if s["channels"][0] else "simulation")
    save(db,s)


def dial(store):
    target=reserve(store)
    if not target:return
    iid,context=target
    errors=[]
    result,attempt=submit_call(desk_request(store.settings.request,context),report_error=errors.append)
    with store.transaction(True) as db:
        s=fetch(db,iid)
        if attempt:s["provider"]["attempt_id"]=attempt
        if errors:s["provider"]["error_detail"]=errors[0]
        record(db,s,store.clock(),{"submitted":"accepted","rejected":"failed"}.get(result,"result_unknown"))


def interactions(request,started,now,attempt):
    url,options,_=request
    scope=url.split("/orgs/")[1].removesuffix("/outbounds").replace("/workspaces/","/")
    agent=quote(options["json"]["app_config"]["app_id"],safe="")
    with httpx.Client(timeout=5,trust_env=False) as client:
        response=client.get(f"https://apps.sarvam.ai/api/analytics/v1/{scope}/{agent}/interactions",
            headers=options["headers"],params={"start_datetime":iso(started-60),"end_datetime":iso(now),"limit":100})
        response.raise_for_status()
        for item in response.json()["items"]:
            if item.get("job_id")==attempt:return item


def reconcile(store,iid,item):
    with store.transaction(True) as db:
        s=fetch(db,iid)
        p=s["provider"]
        if not p.get("attempt_id") or p["attempt_id"]!=item.get("job_id"):return
        now=store.clock()
        failure=str(item.get("failure_reason") or "").strip().lower().replace("_"," ")
        if failure=="no failure reason":
            failure=""
        data=item.get("agent_variables") or {}
        if not isinstance(data,dict):data={}
        def clean(key):
            value=data.get(key)
            if not isinstance(value,str) or value.lower() in ("","unknown"):return None
            return re.sub(r"(?:\+?\d[\s-]*){8,}","[redacted]",value[:240])
        # Only the final answer for this call can change the reported status.
        # Never generate a verified assignment from a voice reply.
        if item.get("end_datetime") and not failure and s["activation_state"]=="active":
            # Extraction can be revised after the first completed interaction.
            p.setdefault("review_until",now+90)
            reply=data.get("dispatch_reply")
            if isinstance(reply,str):
                reply=reply.strip().lower()
            if reply in ("accepted","declined","dispatched","unknown") and reply!=s.get("voice_reply"):
                s["voice_reply"]=reply
                emit(db,s,now,"voice_reply_received","voice")
        words,heard=clean("dispatcher_words"),clean("direction_readback")
        if (words or heard) and not s.get("reports"):
            s["reports"]=[dict(words=words,direction=heard,at=iso(now),source="Sarvam · reported")]
            links={}
            if heard and p["revision"]==s["location"]["revision"] and s["activation_state"]=="active":
                s["read_back"]={"direction":heard}
                check_read_back(db,s,now,links)
            emit(db,s,now,"reported_not_confirmed","voice",links=links)
        # A matching final provider record can repair a prior false failure.
        repair=(p["status"]=="failed" and item.get("end_datetime") and
                str(item.get("failure_reason")).upper()=="NO_FAILURE_REASON")
        if (p["status"]=="accepted" or repair) and not failure and (item.get("connectivity_status")=="answered" or
                (isinstance(item.get("duration_in_seconds"),(float,int)) and item["duration_in_seconds"]>0 and
                 item.get("num_messages",0)>0 and not failure)):
            p["answer_source"]="provider" if item.get("connectivity_status")=="answered" else "inferred from interaction duration and messages"
            record(db,s,now,"answered")
        if failure and p["status"] not in ("failed","unanswered"):
            record(db,s,now,"unanswered" if failure in ("unanswered","no answer","not answered") else "failed")
        elif item.get("end_datetime") and p["status"]=="answered":
            record(db,s,now,"completed")
        save(db,s)


def poll(store):
    with store.transaction(True) as db:
        now=store.clock()
        row=db.execute("""SELECT j.incident,j.created FROM jobs j JOIN cases c ON c.id=j.incident
            WHERE channel='CALL' AND live=1 AND status IN ('accepted','answered','completed')
            AND j.created>? AND coalesce(json_extract(c.state,'$.provider.next'),0)<=?
            AND json_extract(c.state,'$.activation_state')='active'
            AND (status!='completed' OR coalesce(json_extract(c.state,'$.provider.review_until'),j.created+600)>?)
            ORDER BY coalesce(json_extract(c.state,'$.provider.next'),0) LIMIT 1""",(now-600,now,now)).fetchone()
        if not row:return
        s=fetch(db,row[0])
        # Poll rapidly during a typical call, then taper off. Never redial.
        age=now-row[1]
        interval=1 if age<150 else 6
        if s["provider"]["status"]=="completed" and s.get("voice_reply") in ("accepted","declined","dispatched"):
            interval=5
        s["provider"]["next"]=now+interval
        save(db,s)
    try:
        item=interactions(store.settings.request,row[1],now,s["provider"]["attempt_id"])
        if item:reconcile(store,row[0],item)
    except httpx.HTTPError as exc:
        response=getattr(exc,"response",None)
        retry=response.headers.get("Retry-After","") if response is not None else ""
        wait=max(10,int(retry)) if retry.isdecimal() and len(retry)<9 else 30 if response is not None and response.status_code==429 else 10
        with store.transaction(True) as db:
            current=fetch(db,row[0])
            if current["provider"].get("attempt_id")==s["provider"]["attempt_id"]:
                current["provider"]["next"]=store.clock()+wait
                save(db,current)
    except (ValueError,TypeError,KeyError,AttributeError):
        return


def work(store):
    if store.settings.provider=="simulated" and not store.settings.sms: take_sms(store,False)
    dial(store)
    if store.settings.calls:poll(store)

def sms_text(s,unit=None):
    v=variables(s)
    status={"cancelled":"Cancelled. Replacement unconfirmed","verified":"Assigned","unconfirmed":"Unconfirmed"}.get(s["assignment"],"unknown")
    if unit and s["assignment"] in ("verified","cancelled"):
        status+=" "+str(unit)[:24]
    return (f"TRAINING DRILL {s['incident_id'][:8]} {v['crash_time'][:19]} UTC "
            f"{v['location']} {v['travel_direction']} Ambulance: {status}")


def take_sms(store,live):
    cfg=store.settings
    if not cfg or live!=cfg.sms:return {}
    with store.transaction(True) as db:
        row=db.execute("SELECT * FROM jobs WHERE channel='SMS' AND status='queued' ORDER BY rowid LIMIT 1").fetchone()
        if not row:return {}
        s=fetch(db,row["incident"])
        now=store.clock()
        target=cfg.approved.get(s.get("contact_digest"))
        status="result_unknown" if live else "simulated"
        if (s.get("sms_provider","simulated")!="simulated" or not s.get("sms_consent") or s["activation_state"]!="active" or
            now-row["created"]>60 or live!=s["channels"][1] or
            s["dispatch_sequence"]!=row["seq"] or s.get("location_disputed") or
            s["assignment"]=="disputed" or "late_cancellation_review" in s["flags"]):
            status="suppressed"
        elif live and not target:status="not_approved"
        elif live and not available(db,cfg,"SMS",row["incident"]):status="limit_reached"
        send=status=="result_unknown"
        db.execute("UPDATE jobs SET status=?,live=? WHERE id=?",(status,send,row["id"]))
        text=sms_text(s,s.get("sms_jobs",{}).get(row["id"],{}).get("unit"))
        if row["seq"]==s["dispatch_sequence"]:
            s["contact_notifications"]["sms"]=status
            s["sms_detail"]=dict(status=status,at=iso(now),masked="unknown",reason="")
        s.setdefault("messages",[]).append(dict(id=row["id"],seq=row["seq"],status=status,
             text=text if status in ("simulated","result_unknown") else "Withheld",at=iso(now)))
        emit(db,s,now,"sms_"+status,"gateway" if live else "simulation")
        save(db,s)
        return dict(id=row["id"],to=target,text=text) if send else {}


def receipt(store,job,status):
    from .engine import require
    with store.transaction(True) as db:
        row=db.execute("SELECT * FROM jobs WHERE id=? AND channel='SMS' AND live=1",(job,)).fetchone()
        require(row is not None,"Unknown SMS job")
        if row["status"]==status:return
        require(row["status"] in ("result_unknown","sent") and status in ("sent","delivered","failed"),"Invalid receipt")
        s=fetch(db,row["incident"])
        db.execute("UPDATE jobs SET status=? WHERE id=?",(status,job))
        now=store.clock()
        for msg in s["messages"]:
            if msg["id"]==job:msg.update(status=status,at=iso(now))
        if row["seq"]==s["dispatch_sequence"]:
            s["contact_notifications"]["sms"]=status
            s["sms_detail"]=dict(status=status,at=iso(now),masked="unknown",reason="")
        emit(db,s,now,"sms_"+status,"gateway")
        save(db,s)

