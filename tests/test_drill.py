import secrets
import pytest
from backend.main import create_app
from backend.settings import Settings
from backend.models import Incident, Dispatch, Decision
from backend.communications import contact_digest
from backend import delivery as d
from test_stage1 import START, ASSIGN, KEYS, BASE


def setup(tmp_path, live=False):
    cfg=Settings({})
    cfg.calls=cfg.sms=live
    cfg.request=("local",{"json":{"app_config":{}}},"attempt_id")
    now=[BASE]
    def factory():
        return create_app(tmp_path/"drill.sqlite",KEYS,lambda:now[0],cfg).state.store
    store=factory()
    s=dict(START,contact_digest=contact_digest(secrets.token_hex()),sms_consent=True)
    store.write("vehicle","D1","create",Incident(**s))
    now[0]+=35
    store.tick()
    return store,factory,s


def test_approval_and_flags():
    assert not Settings({}).calls and not Settings({}).sms
    with pytest.raises(ValueError,match="APPROVED_RECIPIENTS"):Settings({"LIVE_SMS":"true"})
    with pytest.raises(ValueError,match="CALL_TOTAL"):Settings({"CALL_TOTAL":"100"})
    with pytest.raises(ValueError):Settings({"LIVE_CALLS":"true"})


def test_once_and_corrections(tmp_path):
    store,_,_=setup(tmp_path)
    for event in [None,ASSIGN,dict(ASSIGN,event_id="b",kind="unit_cancelled",dispatch_sequence=2,supersedes="a")]:
        if event:
            for _ in range(2):store.write("dispatcher","D1","dispatch",Dispatch(**event))
        for _ in range(2):d.work(store)
    state=store.snapshot("coordinator","D1")
    assert state["assignment"]=="cancelled"
    assert [m["seq"] for m in state["messages"]]==[0,1,2]
    assert all(m["text"].startswith("TRAINING DRILL") for m in state["messages"])
    assert state["provider"]["status"]=="simulated"


def test_restart_mid_call(tmp_path):
    store,restart,_=setup(tmp_path,True)
    assert d.reserve(store)
    assert not d.reserve(restart())
    assert restart().snapshot("vehicle","D1")["contact_notifications"]["call"]=="result_unknown"


def test_provider_timeout(tmp_path,monkeypatch):
    store,restart,_=setup(tmp_path,True)
    attempts=[]
    def timeout(*args,**kwargs):
        attempts.append(True)
        raise d.httpx.ReadTimeout("timeout")
    monkeypatch.setattr(d.httpx.Client,"post",timeout)
    d.dial(store);d.dial(restart())
    assert len(attempts)==1


def test_reports_are_not_dispatch(tmp_path,monkeypatch):
    store,_,_=setup(tmp_path,True)
    monkeypatch.setattr(d,"submit_call",lambda r,**kwargs:("submitted","attempt"))
    d.dial(store);d.dial(store)
    item={"job_id":"wrong","agent_variables":{"dispatcher_words":"ambulance bhej di hai"}}
    d.reconcile(store,"D1",item)
    assert "reports" not in store.snapshot("coordinator","D1")
    d.reconcile(store,"D1",dict(item,job_id="attempt",connectivity_status="answered",end_datetime="finished"))
    state=store.snapshot("coordinator","D1")
    assert state["assignment"]=="unconfirmed" and state["reports"][0]["words"]=="ambulance bhej di hai"
    assert state["provider"]["status"]=="completed"


def test_unapproved_sms(tmp_path):
    store,_,_=setup(tmp_path,True)
    assert not d.take_sms(store,True)
    assert store.snapshot("vehicle","D1")["contact_notifications"]["sms"]=="not_approved"


def test_gateway_no_duplicate(tmp_path):
    store,restart,s=setup(tmp_path,True)
    store.settings.approved[s["contact_digest"]]="fixture"
    job=d.take_sms(store,True)
    assert job["to"]=="fixture" and not d.take_sms(restart(),True)
    d.receipt(store,job["id"],"sent")
    d.receipt(store,job["id"],"delivered")
    assert store.snapshot("vehicle","D1")["contact_notifications"]["sms"]=="delivered"


def test_offline_replay(tmp_path):
    cfg=Settings({})
    store=create_app(tmp_path/"delay.sqlite",KEYS,lambda:BASE+36,cfg).state.store
    e=Incident(**START)
    for _ in range(2):
        assert store.write("vehicle","D1","create",e)["activation_state"]=="active"
        d.work(store)
    assert sum(x["kind"]=="dispatcher_call_simulated" for x in store.history("D1",0))==1


def test_old_assignment_suppressed_and_cancel_sent_once(tmp_path):
    store,_,s=setup(tmp_path,True)
    store.settings.approved[s["contact_digest"]]="fixture"
    store.write("dispatcher","D1","dispatch",Dispatch(**ASSIGN))
    store.write("dispatcher","D1","dispatch",Dispatch(**dict(ASSIGN,event_id="b",kind="unit_cancelled",
                                                           dispatch_sequence=2,supersedes="a")))
    assert not d.take_sms(store,True)
    assert not d.take_sms(store,True)
    assert "Cancelled" in d.take_sms(store,True)["text"]
    assert not d.take_sms(store,True)


def test_direction_conflict(tmp_path,monkeypatch):
    from backend.models import JourneyContext
    from test_stage3_ready import JOURNEY
    store,_,_=setup(tmp_path,True)
    store.write("vehicle","D1","observations",JourneyContext(**JOURNEY))
    monkeypatch.setattr(d,"submit_call",lambda request,**kwargs:("submitted","one"))
    d.dial(store)
    d.reconcile(store,"D1",{"job_id":"one","agent_variables":{"direction_readback":"Bhadrak"}})
    state=store.snapshot("coordinator","D1")
    assert state["location_disputed"] and state["read_back_check"]=="conflict"


def test_signal_access_and_expiry(tmp_path):
    from fastapi.testclient import TestClient
    from test_stage1 import auth
    clock=[BASE]
    with TestClient(create_app(tmp_path/"qa.sqlite",KEYS,lambda:clock[0],Settings({}))) as c:
        cfg=c.get("/signals/config",headers=auth("simulator")).json()
        lat,lon=next(iter(cfg["routes"].values()))[0]
        data=dict(lat=lat,lon=lon,accuracy=4,g=1.2,direction="Front",engine=True,belt=True,
                  airbag=False,rollover=False,response="unknown",speed=28,network=True,impact=True)
        assert c.post("/signals",json=data,headers=auth()).status_code==403
        assert c.post("/signals",json=data,headers=auth("simulator")).is_success
        assert c.get("/signals",headers=auth()).json()["impact"]
        clock[0]+=5
        assert c.get("/signals",headers=auth()).json()=={}
        assert c.get("/console/queue",headers=auth("coordinator")).json()==[]

def test_new_call_allowance_keeps_sms_history_and_per_case_guard(tmp_path):
    store,restart,_=setup(tmp_path,True)
    with store.transaction(True) as db:
        for i in range(3):
            db.execute("insert into jobs values(?,?, 'CALL',0,1,'failed',1)",(str(i),'old'+str(i)))
        db.execute("insert into jobs values('sms-old','old0','SMS',51,1,'submitted',1)")
        assert not d.available(db,store.settings,'CALL','new')
        db.execute("insert into prior_call_allowance select id,2 from jobs where channel='CALL'")
    with restart().transaction() as db:
        assert d.quota_used(db,'CALL')==0 and d.quota_used(db,'SMS')==1
        assert d.available(db,store.settings,'CALL','new')
        assert not d.available(db,store.settings,'CALL','old0')
        assert db.execute("select count(*) from jobs where channel='CALL'").fetchone()[0]==3

def test_drill_voice_reply(tmp_path,monkeypatch):
    store,_,_=setup(tmp_path,True)
    monkeypatch.setattr(d,"submit_call",lambda r,**kwargs:("submitted","attempt"))
    d.dial(store)
    for answer in ("accepted","declined","dispatched","unknown"):
        item=dict(job_id="attempt",connectivity_status="answered",end_datetime="finished",
                  agent_variables={"dispatch_reply":answer})
        d.reconcile(store,"D1",item)
        view=store.snapshot("vehicle","D1")
        assert view["voice_reply"]==answer and view["assignment"]=="unconfirmed"


def test_sarvam_no_failure_reason(tmp_path,monkeypatch):
    store,_,_=setup(tmp_path,True)
    monkeypatch.setattr(d,"submit_call",lambda r,**kwargs:("submitted","attempt"))
    d.dial(store)
    item=dict(job_id="attempt",duration_in_seconds=40.37,num_messages=7,end_datetime="finished",
              agent_variables={"dispatch_reply":"dispatched"})
    d.reconcile(store,"D1",dict(item,failure_reason="NETWORK_ERROR"))
    assert "voice_reply" not in store.snapshot("vehicle","D1")
    item["failure_reason"]="NO_FAILURE_REASON"
    d.reconcile(store,"D1",item)
    v=store.snapshot("vehicle","D1")
    assert v["call"]["status"]=="completed"
    assert v["voice_reply"]=="dispatched" and v["assignment"]=="unconfirmed"
    d.reconcile(store,"D1",item)
    assert v==store.snapshot("vehicle","D1")

def test_fast_reply_and_late_correction(tmp_path,monkeypatch):
    store,_,_=setup(tmp_path,True)
    monkeypatch.setattr(d,"submit_call",lambda *a,**kw:("submitted","attempt"))
    d.dial(store)
    start=store.clock()
    replies=iter([None,"accepted"," Dispatched ","unknown"])
    def interaction(*args):
        value=next(replies)
        if value:
            return dict(job_id="attempt",connectivity_status="answered",end_datetime="finished",
                        agent_variables={"dispatch_reply":value})
    monkeypatch.setattr(d,"interactions",interaction)
    for elapsed,expected in [(0,None),(.5,None),(1,"accepted"),(2,"dispatched"),(7,"unknown"),(92,"unknown")]:
        store.clock=lambda:start+elapsed
        d.poll(store)
        v=store.snapshot("vehicle","D1")
        assert v.get("voice_reply")==expected
        assert v["assignment"]=="unconfirmed"


def test_analytics_retry_after(tmp_path,monkeypatch):
    store,_,_=setup(tmp_path,True)
    monkeypatch.setattr(d,"submit_call",lambda *a,**kw:("submitted","attempt"))
    d.dial(store)
    def limited(*args):
        d.httpx.Response(429,headers={"Retry-After":"45"},request=d.httpx.Request("GET","https://example.invalid")).raise_for_status()
    monkeypatch.setattr(d,"interactions",limited)
    d.poll(store)
    assert store.snapshot("coordinator","D1")["provider"]["next"]==store.clock()+45

def test_one_extra_sms_preserves_history(tmp_path):
    store,restart,_=setup(tmp_path,True)
    with store.transaction(True) as db:
        for i in range(10):
            db.execute("insert into jobs values(?,?, 'SMS',0,1,'submitted',1)",(str(i),'old'+str(i)))
        assert not d.available(db,store.settings,'SMS','new')
        db.execute("insert into prior_sms_allowance values('0',2)")
    with restart().transaction(True) as db:
        assert d.available(db,store.settings,'SMS','new')
        db.execute("insert into jobs values('extra','new','SMS',0,3,'submitted',1)")
        assert not d.available(db,store.settings,'SMS','another')
        assert db.execute("select count(*) from jobs where channel='SMS' and live=1").fetchone()[0]==11


def test_five_more_drills(tmp_path):
    store,_,_=setup(tmp_path,True)
    cfg=Settings(dict(CALL_TOTAL="8",SMS_MAX_TOTAL="15",SMS_MAX_PER_INCIDENT="1"))
    with store.transaction(True) as db:
        for channel,used in [("CALL",3),("SMS",10)]:
            for i in range(used+5):
                iid="case"+str(i)
                assert d.available(db,cfg,channel,iid)
                db.execute("insert into jobs values(?,?,?,0,1,'submitted',1)",(channel+iid,iid,channel))
                assert not d.available(db,cfg,channel,iid)
            assert not d.available(db,cfg,channel,"next")
    for key,value in [("CALL_TOTAL","9"),("SMS_MAX_TOTAL","16"),("CALL_PER_CASE","2")]:
        with pytest.raises(ValueError): Settings({key:value})
