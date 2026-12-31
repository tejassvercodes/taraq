"""Fast2SMS Quick. Never persist provider bodies, credentials or destinations."""
import re
from datetime import datetime, timedelta, timezone
import httpx

URL="https://www.fast2sms.com/dev/bulkV2"
REASONS={
    "411":"Invalid mobile number",
    "412":"API key or IP access problem",
    "413":"API key or IP access problem",
    "414":"API key or IP access problem",
    "416":"Low balance",
    "427":"Number blocked",
    "428":"Quick API Access is off",
    "998":"Account limited to DLT",
    "999":"Rs 100 recharge required",
}


def mobile(value):
    if not isinstance(value,str) or not re.fullmatch(r"\+91[6-9][0-9]{9}",value):
        raise ValueError("Invalid SMS_APPROVED_RECIPIENTS")
    return value


def clean(value,size):
    text=re.sub(r"[^a-zA-Z0-9.,: _-]"," ",str(value or ""))
    text=re.sub(r"(?:\d[ -]*){8,}","unknown",text)
    return " ".join(text.split())[:size].strip() or "unknown"


def render(s,kind,unit):
    ref=clean(s["incident_id"][:8],8)
    if kind!="alert":
        end={"assigned":"assigned. Arrival time unknown.",
             "cancelled":"cancelled. Replacement not confirmed."}[kind]
        return f"TARAQ TRAINING DRILL. Ref {ref}: unit {clean(unit,48)} {end}"
    loc=s.get("location") or {}
    journey=s.get("journey") or {}
    def value(field):
        return (journey.get(field) or {}).get("value")
    place=loc.get("landmark") or value("landmark")
    if not place and loc.get("status")=="fix":
        place=f'{loc["latitude"]:.4f},{loc["longitude"]:.4f}'
    road=clean(loc.get("road") or value("road"),12)
    direction=clean(loc.get("direction") or value("travel_direction"),24)
    try:
        stamp=datetime.fromisoformat(s["crash_time"]).astimezone(
            timezone(timedelta(hours=5,minutes=30))).strftime("%H:%M IST")
    except (KeyError,ValueError,TypeError):
        stamp="unknown"
    start=f"TARAQ TRAINING DRILL, not a real emergency. Possible crash {stamp} near "
    end=f", {road}, {direction}. Ambulance not confirmed. Ref {ref}"
    if len(start+end)>153:
        end=f", {road[:8]}, {direction.replace('towards ','')[:16]}. Ambulance not confirmed. Ref {ref}"
    return start+clean(place,160-len(start+end))+end


def submit(cfg,target,text,transport=None):
    if not cfg.sms or cfg.provider!="fast2sms" or not cfg.fast_key:
        return "skipped","Check LIVE_SMS, SMS_PROVIDER and FAST2SMS_API_KEY"
    if target not in cfg.sms_numbers.values():
        return "skipped","Recipient not approved"
    if not text.startswith("TARAQ TRAINING DRILL") or len(text)>160:
        return "skipped","Invalid drill text"
    try:
        digits=mobile(target)[3:]
        with httpx.Client(timeout=15,verify=True,follow_redirects=False,
                          trust_env=False,transport=transport) as client:
            res=client.post(URL,headers={"authorization":cfg.fast_key,"Content-Type":"application/json"},
                            json={"route":"q","message":text,"numbers":digits})
        if res.is_redirect:return "failed","Redirect refused"
        data=res.json()
    except (httpx.HTTPError,ValueError,UnicodeError):
        return "unknown","No reliable reply. Do not resend"
    if not isinstance(data,dict):return "unknown","Malformed reply"
    code=str(data.get("status_code",data.get("code",res.status_code)))
    if code in REASONS:return "failed",code+" "+REASONS[code]
    message=str(data.get("message","")).lower()
    if data.get("return") is False and ("pending" in message or "approval" in message):
        return "failed","Provider blocked new SMS. Check pending approvals"
    if data.get("return") is False or 400<=res.status_code<500:
        return "failed","Provider rejected request"
    if not res.is_success or data.get("return") is not True:
        return "unknown","Unexpected reply"
    request_id=data.get("request_id")
    if not isinstance(request_id,str) or not request_id.strip():return "unknown","Missing request ID"
    message=str(data.get("message","")).lower()
    if "approv" in message or "manual review" in message:
        return "awaiting_approval","Manual review pending"
    return "submitted","Accepted, delivery unknown"
