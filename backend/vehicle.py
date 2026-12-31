import json
from pathlib import Path
from typing import Literal
from threading import Lock
from uuid import uuid4
from pydantic import Field
from fastapi.responses import FileResponse
from .models import Record
from .engine import require

class Result(Record):
    result: Literal["below threshold","possible crash","rejected"]
    reason: str=Field(min_length=1,max_length=120)


class Signal(Record):
    speed: float = Field(ge=0,le=240)
    g: float = Field(ge=0,le=100)
    direction: Literal["Front","Rear","Left","Right"]
    belt: bool
    airbag: bool
    rollover: bool
    engine: bool
    response: Literal["unknown","no reply","responsive"]
    accuracy: float = Field(gt=0,le=1000)
    lat: float = Field(ge=-90,le=90)
    lon: float = Field(ge=-180,le=180)
    network: bool
    impact: bool

def mount(app, allow, web, clock):
    config=json.loads((web.parents[1]/"data/vehicle.json").read_text())
    if not 1.2 < config["threshold"] <= 8 or not 0 < config["accuracy"] <= 1000:
        raise ValueError("vehicle.json")
    lines=(web.parents[1]/"android/app/src/main/res/raw/roads.txt").read_text().splitlines()
    routes={}
    for side in config["routes"]:
        way=max((l for l in lines if l.startswith("W|NH-16|"+side+"|")),key=len)
        routes[side]=[list(map(float,p.split(","))) for p in way.split("|")[-1].split(";")]
    config["routes"]=routes
    lock=Lock()
    state={}
    @app.get("/simulator")
    def simulator():
        return FileResponse(web/"simulator.html")
    @app.get("/signals/config")
    def setup(role=allow("simulator")):
        return config
    @app.post("/signals")
    def publish(body:Signal,role=allow("simulator")):
        with lock:
            now=clock()
            require(not (state.get("impact") and now-state["at"]<2),"Impact still pending")
            state.update(body.model_dump(),at=now,id=uuid4().hex,threshold=config["threshold"])
            if body.impact:
                with app.state.store.transaction(True) as db:
                    db.execute("INSERT INTO impacts(id,created) VALUES(?,?)",(state["id"],now))
            return {"id":state["id"]}

    @app.post("/signals/{sample}/result")
    def report(sample:str,body:Result,role=allow("vehicle")):
        with app.state.store.transaction(True) as db:
            row=db.execute("SELECT result,reason FROM impacts WHERE id=?",(sample,)).fetchone()
            require(row is not None,"Unknown impact")
            if row[0]:
                require(tuple(row)==(body.result,body.reason),"Decision already recorded")
            else:
                db.execute("UPDATE impacts SET result=?,reason=?,reported=? WHERE id=?",
                           (body.result,body.reason,clock(),sample))
        return {"recorded":True}

    @app.get("/signals/{sample}/result")
    def result(sample:str,role=allow("simulator")):
        with app.state.store.transaction() as db:
            row=db.execute("SELECT result,reason,reported FROM impacts WHERE id=?",(sample,)).fetchone()
            require(row is not None,"Unknown impact")
            return dict(row)
    @app.get("/signals")
    def latest(role=allow("vehicle")):
        with lock:
            return dict(state) if state and clock()-state["at"]<4 else {}
