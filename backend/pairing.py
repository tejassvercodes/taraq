"""One use per code, limited guesses and no permanent role keys in responses."""
import secrets
from threading import Lock
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from .models import Record
from typing import Literal

PAGES={"simulator":"simulator","dispatcher":"dispatcher","console":"coordinator"}

class Exchange(Record):
    page:Literal["simulator","dispatcher","console"]
    code:str


class Pairing:
    def __init__(self,clock):
        self.clock=clock
        self.lock=Lock()
        self.codes={}
        self.sessions={}

    def identify(self,token):
        with self.lock:
            role,end=self.sessions.get(token,(None,0))
            return role if self.clock()<end else None

    def mount(self,app,allow):
        def private(data):
            return JSONResponse(data,headers={"Cache-Control":"no-store"})

        @app.post("/pair/new")
        def issue(role=allow(*PAGES.values())):
            with self.lock:
                code=str(secrets.randbelow(90000000)+10000000)
                self.codes[role]=(code,self.clock()+120,5)
                return private({"code":code})

        @app.post("/pair/exchange")
        def exchange(body:Exchange):
            role=PAGES[body.page]
            with self.lock:
                expected,expiry,left=self.codes.pop(role,("",0,0))
                now=self.clock()
                if expiry>now and left>0:
                    if secrets.compare_digest(expected.encode(),body.code.encode()):
                        session=secrets.token_urlsafe(32)
                        self.sessions={k:v for k,v in self.sessions.items() if v[1]>now}
                        self.sessions[session]=(role,now+3600)
                        return private({"session":session})
                    self.codes[role]=(expected,expiry,left-1)
                raise HTTPException(401,"Pairing code invalid or expired")
