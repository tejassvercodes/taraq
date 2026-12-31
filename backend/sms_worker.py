"""Reserve one SMS in SQLite before crossing the provider boundary."""
from .engine import iso,emit,require
from .store import fetch,save
from .delivery import available
from .fast2sms import render,submit


def update(db,s,row,now,status,reason,mask="unknown",text=None):
    job=row["id"]
    db.execute("UPDATE jobs SET status=?,live=CASE WHEN ?='sending' THEN 1 ELSE live END WHERE id=?",
               (status,status,job))
    entries=s.setdefault("messages",[])
    msg=next((m for m in entries if m["id"]==job),None)
    if msg is None:
        msg=dict(id=job,seq=row["seq"],text=text or "Withheld")
        entries.append(msg)
    if mask=="unknown":mask=msg.get("masked",mask)
    detail=dict(status=status,at=iso(now),masked=mask,reason=reason)
    msg.update(detail)
    if row["seq"]==s["dispatch_sequence"]:
        s["contact_notifications"]["sms"]=status
        s["sms_detail"]=detail
    emit(db,s,now,"sms_"+status,"fast2sms")
    save(db,s)


def recover(store):
    with store.transaction(True) as db:
        for row in db.execute("SELECT * FROM jobs WHERE channel='SMS' AND status='sending'").fetchall():
            if row["incident"].startswith("tool-") and not db.execute(
                    "SELECT 1 FROM cases WHERE id=?",(row["incident"],)).fetchone():
                db.execute("UPDATE jobs SET status='unknown' WHERE id=?",(row["id"],))
                continue
            update(db,fetch(db,row["incident"]),row,store.clock(),"unknown","Interrupted during send. Do not retry")


def reason_for_skip(db,s,row,now,cfg,target,meta):
    if s.get("sms_provider")!="fast2sms" or cfg.provider!="fast2sms" or not cfg.sms or not s["channels"][1]:
        return "LIVE_SMS disabled or SMS_PROVIDER changed"
    if not s.get("sms_consent"):return "No consent or consent withdrawn"
    if not target:return "Recipient not approved"
    if s["activation_state"]!="active" or "late_cancellation_review" in s["flags"]:
        return "Incident inactive or under review"
    if now-row["created"]>60 or "stale_upload_review" in s["flags"]:return "Expired update"
    if s.get("location_disputed") or s["dispatch_sequence"]!=row["seq"] or not meta:
        return "Outdated or disputed update"
    if {"alert":"unconfirmed","assigned":"verified","cancelled":"cancelled"}[meta["kind"]]!=s["assignment"]:
        return "Assignment changed"
    if meta["kind"]=="assigned" and meta["event"]!=s["assignment_event"]:return "Unit replaced"
    if not available(db,cfg,"SMS",row["incident"]):return "SMS limit reached"


def reserve(store):
    cfg=store.settings
    with store.transaction(True) as db:
        row=db.execute("SELECT * FROM jobs WHERE channel='SMS' AND status='queued' ORDER BY rowid LIMIT 1").fetchone()
        if not row:return
        s=fetch(db,row["incident"])
        now=store.clock()
        meta=s.get("sms_jobs",{}).get(row["id"])
        target=cfg.sms_numbers.get(s.get("contact_digest"))
        mask="**"+target[-2:] if target else "unknown"
        reason=reason_for_skip(db,s,row,now,cfg,target,meta)
        if reason:
            update(db,s,row,now,"skipped",reason,mask)
            return
        text=render(s,meta["kind"],meta["unit"])
        update(db,s,row,now,"sending","",mask,text)
        return row,target,text


def work(store,transport=None):
    job=reserve(store)
    if not job:return
    row,target,text=job
    status,reason=submit(store.settings,target,text,transport)
    with store.transaction(True) as db:
        update(db,fetch(db,row["incident"]),row,store.clock(),status,reason)


def revoke(store,iid):
    with store.transaction(True) as db:
        s=fetch(db,iid)
        if s.get("sms_consent"):
            s["sms_consent"]=False
            emit(db,s,store.clock(),"sms_consent_removed","vehicle")
            save(db,s)
        return {"withdrawn":True}
