import pytest
from backend.delivery import variables,dial,reconcile
from backend.selection import side
from test_stage1 import env,auth,STAMP,BASE
from test_drill import setup


def test_local_summary():
    v=variables({"crash_time":STAMP,"journey":{"road":{"value":"NH-55"},"landmark":{"value":"West Gate"},
                   "travel_direction":{"value":"heading north-east"}}})
    assert v["location"]=="NH-55 near West Gate" and v["travel_direction"]=="heading north-east"
    assert v["crash_time"].endswith("IST")
    assert set(variables({}).values())=={"unknown"}
    assert side("Cuttack")==side("Bhubaneswar")!=side("Bhadrak")==side("Chandikhol")
    assert variables({"location":{"status":"fix","latitude":1,"longitude":2}})["location"]=="1.00000, 2.00000"


def test_one_time(env):
    c,now,_=env
    def issue():return c.post("/pair/new",headers=auth("dispatcher")).json()["code"]
    def redeem(code,page="dispatcher"):return c.post("/pair/exchange",json=dict(page=page,code=code))
    first=issue()
    assert redeem(first,"simulator").status_code==401
    session=redeem(first).json()["session"]
    assert redeem(first).status_code==401
    headers={"Authorization":"Bearer "+session}
    assert c.get("/console/session",headers=headers).json()["role"]=="dispatcher"
    assert c.get("/signals",headers=headers).status_code==403
    second=issue()
    now[0]+=121
    assert redeem(second).status_code==401
    now[0]+=3600
    assert c.get("/console/session",headers=headers).status_code==401


def test_only_car_reports(env):
    c,now,_=env
    sim=auth("simulator")
    signal=dict(speed=60,g=8,airbag=True,direction="Front",response="unknown",lat=1,lon=1,
                accuracy=10,impact=True,network=True,engine=True,belt=True,rollover=False)
    sid=c.post("/signals",headers=sim,json=signal).json()["id"]
    url="/signals/"+sid+"/result"
    result=dict(result="rejected",reason="Existing incident")
    assert c.get(url,headers=sim).json()["result"] is None
    assert c.post(url,headers=sim,json=result).status_code==403
    assert c.post(url,json=result).is_success
    assert c.post(url,json=dict(result,reason="different")).status_code==409
    assert c.get(url,headers=sim).json()["result"]=="rejected"


@pytest.mark.parametrize("outcome",["unanswered","failed","result_unknown"])
def test_call_failures(tmp_path,monkeypatch,outcome):
    store,restart,_=setup(tmp_path,True)
    reply={"unanswered":("submitted","id"),"failed":("rejected",None),"result_unknown":("result_unknown",None)}
    calls=[]
    def submit(request, **kwargs):
        calls.append(1)
        return reply[outcome]
    monkeypatch.setattr("backend.delivery.submit_call",submit)
    dial(store)
    if outcome=="unanswered":reconcile(store,"D1",{"job_id":"id","failure_reason":"NO_ANSWER"})
    dial(restart())
    state=store.snapshot("dispatcher","D1")
    assert state["provider"]["status"]==outcome and len(calls)==1
    assert state["assignment"]=="unconfirmed"

def test_sarvam_rejection_shows_only_safe_fields(tmp_path, monkeypatch):
    import httpx
    store, restart, _ = setup(tmp_path,True)
    requests = []
    def reject(client, url, **kwargs):
        requests.append(1)
        return httpx.Response(422,json={"message":"Agent variables not found: crash_time, location, travel_direction, driver_response, PRIVATE_VALUE"})
    monkeypatch.setattr(httpx.Client,"post",reject)
    dial(store)
    dial(restart())
    provider=store.snapshot("dispatcher","D1")["provider"]
    assert provider["status"]=="failed" and len(requests)==1
    assert provider["error_detail"]=="HTTP 422 · Check published agent variables: crash_time, location, travel_direction, driver_response"

