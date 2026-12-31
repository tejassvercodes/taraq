import os
from .communications import phone, contact_digest, sarvam_request


class Settings:
    def __init__(self, env=None):
        env = os.environ if env is None else env
        env = {k:v.strip().strip(chr(34)+chr(39)).strip() for k,v in env.items() if isinstance(v,str)}
        def flag(key):
            value = env.get(key, "").lower()
            if value not in ("", "false", "true", "1", "0"):
                raise ValueError(key)
            return value in ("1", "true")
        self.calls, self.sms = flag("LIVE_CALLS"), flag("LIVE_SMS")
        required = []
        if self.calls:
            required += ["SARVAM_"+x for x in "ORG_ID WORKSPACE_ID API_KEY AGENT_VERSION AGENT_ID CONNECTION_ID FROM_NUMBER".split()]
            required += ["DISPATCHER_NUMBER","APPROVED_RECIPIENTS","DRILL_AGENT_CONFIRMED"]
        self.provider=(env.get("SMS_PROVIDER") or "simulated").lower()
        if self.provider not in ("simulated","phone","fast2sms"):
            raise ValueError("Invalid SMS_PROVIDER")
        if self.sms and self.provider!="fast2sms":
            raise ValueError("LIVE_SMS requires SMS_PROVIDER=fast2sms and SMS_APPROVED_RECIPIENTS")
        self.fast_key=env.get("FAST2SMS_API_KEY","")
        self.sms_numbers={}
        if self.provider=="fast2sms":
            required += ["FAST2SMS_API_KEY","SMS_APPROVED_RECIPIENTS"]
            if self.fast_key and (not self.fast_key.isascii() or not self.fast_key.isprintable() or " " in self.fast_key):
                raise ValueError("Invalid FAST2SMS_API_KEY")
            from .fast2sms import mobile
            if env.get("SMS_APPROVED_RECIPIENTS"):
                for value in env["SMS_APPROVED_RECIPIENTS"].split(","):
                    n=mobile(value.strip())
                    self.sms_numbers[contact_digest(n)]=n
        missing = [key for key in required if not env.get(key)]
        if missing:
            raise ValueError("Missing " + ", ".join(missing))
        self.approved = {}
        for raw in env.get("APPROVED_RECIPIENTS","").split(","):
            if raw.strip():
                n = phone(raw.strip())
                self.approved[contact_digest(n)] = n
        self.request = None
        if self.calls:
            target = env["DISPATCHER_NUMBER"]
            if target not in self.approved.values() or not flag("DRILL_AGENT_CONFIRMED"):
                raise ValueError("Check DISPATCHER_NUMBER approval and DRILL_AGENT_CONFIRMED")
            try:
                self.request = sarvam_request(target)
            except ValueError:
                raise ValueError("Check SARVAM_AGENT_VERSION and SARVAM_FROM_NUMBER") from None
        self.limits = {}
        # Higher cumulative budgets require explicit opt-in. Keep the original defaults.
        for key,limit,default,maximum in (
            ("CALL_PER_CASE","CALL_PER_CASE",1,1),
            ("CALL_TOTAL","CALL_TOTAL",3,8),
            ("SMS_MAX_PER_INCIDENT","SMS_PER_CASE",3,3),
            ("SMS_MAX_TOTAL","SMS_TOTAL",10,15),
        ):
            value=env.get(key) or str(default)
            if not value.isascii() or not value.isdigit() or len(value)>3 or int(value)>maximum:
                raise ValueError("Invalid "+key)
            self.limits[limit]=int(value)
