"""QueueSense backend: queue, ML prediction, API, and serves web/. Standard library only.
Run from the project folder:  python backend/server.py
"""
import json, re, time, threading, datetime, os, sys, mimetypes, base64
import urllib.request, urllib.parse, urllib.error
from types import SimpleNamespace
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WEB = os.path.join(ROOT, "web")
sys.path.insert(0, ROOT)
from agent.agent import chat as agent_chat, say

def _load_env():
    """Read secrets from a .env file (local use). On Render, set them in the dashboard instead."""
    p = os.path.join(ROOT, ".env")
    if os.path.isfile(p):
        for line in open(p, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
_load_env()
FEATURES = ["hour", "weekday", "queue_length", "counters",
            "priority_share", "recent_service_time"]

# ---------- ML model (optional) ----------
MODEL, MODEL_NAME = None, "simple formula (ml/model.joblib not found: run python ml/train.py)"
def load_model():
    global MODEL, MODEL_NAME
    for p in [os.path.join(ROOT, "ml", "model.joblib")]:
        if os.path.exists(p):
            try:
                import joblib
                MODEL = joblib.load(p)
                MODEL_NAME = "LightGBM model (ml/model.joblib)"
                return
            except Exception as e:
                print("Could not load model, using formula:", e)
load_model()

# ---------- State ----------
LOCK = threading.Lock()
VENUE = {"name": "Sharma Clinic", "counters": 2, "status": "Open", "notice": ""}
TOKENS = []          # dicts
SERVED_TIMES = []    # timestamps of Next taps
COUNTER = [100]

def new_token(_name=None, priority=False, travel=20, walkin=False, phone=None, channel=None, lang="en"):
    """No names are stored. The phone number (optional) lives only in memory while the person waits."""
    COUNTER[0] += 1
    t = {"token": f"A{COUNTER[0]}", "priority": priority, "travel": travel, "status": "waiting",
         "joined": time.time(), "walkin": walkin, "alerted": False,
         "phone": phone, "channel": channel, "lang": lang, "sms_leave": False, "sms_next": False}
    TOKENS.append(t)
    return t

def waiting():
    w = [t for t in TOKENS if t["status"] == "waiting"]
    return sorted(w, key=lambda t: (not t["priority"], t["joined"]))

def recent_service():
    s = SERVED_TIMES[-6:]
    if len(s) >= 2:
        gaps = [b - a for a, b in zip(s, s[1:])]
        # demo clock: treat every real second as 1 minute so numbers are visible
        return min(20.0, max(2.0, sum(gaps) / len(gaps)))
    return 6.0

def predict(ahead):
    now = datetime.datetime.now()
    w = waiting()
    pshare = (sum(1 for t in w if t["priority"]) / len(w)) if w else 0.0
    rst = recent_service()
    c = max(1, VENUE["counters"])
    if MODEL is not None:
        try:
            import pandas as pd
            h = min(17, max(9, now.hour))
            row = pd.DataFrame([[h, now.weekday(), ahead, c, round(pshare, 2), rst]], columns=FEATURES)
            return max(0, round(float(MODEL.predict(row)[0])))
        except Exception as e:
            print("model failed, formula used:", e)
    return max(0, round(ahead * rst / c))

def info(tok):
    w = waiting()
    ids = [t["token"] for t in w]
    if tok["status"] != "waiting":
        return {"token": tok["token"], "status": tok["status"]}
    ahead = ids.index(tok["token"])
    wait = predict(ahead)
    return {"token": tok["token"], "status": "waiting", "ahead": ahead, "wait": wait,
            "leave_now": wait <= tok["travel"] + 5, "travel": tok["travel"]}

def find(token):
    for t in TOKENS:
        if t["token"].upper() == (token or "").upper():
            return t

# ---------- Privacy + alerts (SMS / WhatsApp) ----------
OUTBOX, OLOCK = [], threading.Lock()   # recent messages for the staff screen (numbers masked)

def clean_phone(raw):
    d = re.sub(r"[^\d+]", "", str(raw or ""))
    if d.startswith("+"): digits = d[1:]
    else:
        digits = d.lstrip("0")
        if len(digits) == 10: digits = "91" + digits      # assume India for 10-digit numbers
    if not digits.isdigit() or not 10 <= len(digits) <= 15: return None
    return "+" + digits

def release(t):
    """Forget the phone number as soon as the person is served, cancels, is a no-show or expires."""
    t["phone"] = None; t["channel"] = None; t["ended"] = time.time()

def _send(channel, phone, text):
    sid, auth = os.environ.get("TWILIO_ACCOUNT_SID"), os.environ.get("TWILIO_AUTH_TOKEN")
    frm = os.environ.get("TWILIO_WHATSAPP_FROM" if channel == "whatsapp" else "TWILIO_SMS_FROM")
    if not (sid and auth and frm): return "simulated (Twilio keys not set)"
    to = ("whatsapp:" if channel == "whatsapp" else "") + phone
    if channel == "whatsapp" and not frm.startswith("whatsapp:"): frm = "whatsapp:" + frm
    base = os.environ.get("TWILIO_API_BASE", "https://api.twilio.com")
    req = urllib.request.Request(f"{base}/2010-04-01/Accounts/{sid}/Messages.json",
        data=urllib.parse.urlencode({"To": to, "From": frm, "Body": text}).encode())
    req.add_header("Authorization", "Basic " + base64.b64encode(f"{sid}:{auth}".encode()).decode())
    try:
        with urllib.request.urlopen(req, timeout=15) as r: return f"sent (HTTP {r.status})"
    except urllib.error.HTTPError as e:
        return f"failed (HTTP {e.code}): " + re.sub(r"\+?\d{8,}", "[number]", e.read().decode("utf-8", "ignore"))[:140]
    except Exception as e:
        return "failed: " + re.sub(r"\+?\d{8,}", "[number]", str(e))[:100]

def _deliver(channel, phone, text):
    status = _send(channel, phone, text)
    with OLOCK:
        OUTBOX.append({"time": datetime.datetime.now().strftime("%H:%M:%S"), "channel": channel,
                       "to": "••••" + phone[-2:], "text": text, "status": status})
        del OUTBOX[:-20]

def notify(tok, key, **kw):
    """Queue one message in the person's own language. Never blocks the server."""
    if not tok.get("phone"): return
    threading.Thread(target=_deliver, args=(tok["channel"], tok["phone"], say(key, tok["lang"], **kw)), daemon=True).start()

def alert_loop():
    """Runs in the background: sends 'Leave now' even if the person closed the page."""
    while True:
        time.sleep(float(os.environ.get("QS_LOOP_SECONDS", "10")))
        try:
            with LOCK:
                now = time.time()
                for t in list(TOKENS):
                    if t["status"] != "waiting":
                        t["phone"] = None; t.setdefault("ended", now)
                        if now - t["ended"] > 3600: TOKENS.remove(t)       # forget finished tokens after an hour
                        continue
                    if now - t["joined"] > 12 * 3600:
                        t["status"] = "expired"; release(t); continue
                    if not t.get("phone"): continue
                    i = info(t)
                    if i["leave_now"] and not t["sms_leave"]:
                        t["sms_leave"] = True; notify(t, "leave", w=i["wait"], tr=i["travel"])
                    elif i["ahead"] == 0 and not t["sms_next"] and not t["sms_leave"]:
                        t["sms_next"] = True; notify(t, "next")
        except Exception as e:
            print("alert loop error:", type(e).__name__)

TOOLS = SimpleNamespace(find=find, new_token=new_token, info=info, VENUE=VENUE,
                        clean_phone=clean_phone, release=release, notify=notify)

# ---------- HTTP ----------
def snapshot():
    rows = []
    for t in waiting():
        i = info(t); rows.append({"token": t["token"], "priority": t["priority"], "ahead": i["ahead"], "wait": i["wait"]})
    return {"venue": VENUE, "waiting": rows, "model": MODEL_NAME, "service": round(recent_service(), 1)}

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, obj, code=200, ctype="application/json"):
        data = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_GET(self):
        path, _, q = self.path.partition("?")
        if not path.startswith("/api/"):
            rel = "index.html" if path == "/" else path.lstrip("/")
            full = os.path.abspath(os.path.join(WEB, rel))
            if full.startswith(os.path.abspath(WEB)) and os.path.isfile(full):
                ctype = (mimetypes.guess_type(full)[0] or "application/octet-stream")
                if ctype.startswith("text/") or ctype.endswith("javascript"): ctype += "; charset=utf-8"
                self.send(open(full, "rb").read(), ctype=ctype)
            else: self.send({"error": "not found"}, 404)
            return
        with LOCK:
            if path == "/api/state": self.send(snapshot())
            elif path == "/api/outbox":
                with OLOCK: self.send(list(OUTBOX))
            elif path == "/api/mystatus":
                tok = find(dict(p.split("=") for p in q.split("&") if "=" in p).get("token"))
                if not tok: self.send({"error": "no token"}, 404); return
                i = info(tok); i["notice"] = VENUE["notice"]; i["venue_status"] = VENUE["status"]
                i["alert_to"] = ("••••" + tok["phone"][-4:] + " (" + tok["channel"] + ")") if tok.get("phone") else ""
                if i.get("leave_now") and not tok["alerted"]:
                    tok["alerted"] = True; i["alert_now"] = True
                self.send(i)
            else: self.send({"error": "not found"}, 404)
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        try: body = json.loads(self.rfile.read(n) or b"{}")
        except Exception: body = {}
        with LOCK:
            p = self.path
            if p == "/api/chat": self.send(agent_chat(body, TOOLS))
            elif p == "/api/next":
                w = waiting()
                if w: w[0]["status"] = "served"; release(w[0]); SERVED_TIMES.append(time.time())
                self.send(snapshot())
            elif p == "/api/walkin":
                new_token(body.get("name") or "Walk-in", bool(body.get("priority")), 0, True); self.send(snapshot())
            elif p == "/api/noshow":
                t = find(body.get("token"))
                if t: t["status"] = "no-show"; release(t)
                self.send(snapshot())
            elif p == "/api/venue":
                for k in ("status", "notice"):
                    if k in body: VENUE[k] = body[k]
                if "counters" in body: VENUE["counters"] = max(1, min(8, int(body["counters"])))
                self.send(snapshot())
            elif p == "/api/seed":
                for nm in ["Ramesh", "Sunita", "Arjun", "Meena", "Vikram", "Priya"]: new_token(nm, nm == "Meena", 0, True)
                self.send(snapshot())
            else: self.send({"error": "not found"}, 404)

if __name__ == "__main__":
    with LOCK:
        for nm in ["Ramesh", "Sunita", "Arjun", "Meena", "Vikram", "Priya", "Kavita", "Imran"]:
            new_token(nm, nm == "Meena", 0, True)
    print("Model in use:", MODEL_NAME)
    # On a host (Render etc.) the platform sets PORT and needs 0.0.0.0. Locally we use 127.0.0.1.
    hosted = bool(os.environ.get("PORT"))
    host = "0.0.0.0" if hosted else "127.0.0.1"
    ports = [int(os.environ["PORT"])] if hosted else range(8000, 8011)
    server = None
    for port in ports:                      # use the first free port
        try:
            server = ThreadingHTTPServer((host, port), H)
            break
        except OSError:
            print(f"Port {port} is busy, trying the next one...")
    if server is None:
        raise SystemExit("No free port available. Close other servers and retry.")
    url = f"http://127.0.0.1:{server.server_address[1]}"
    print("\nQueueSense is running." + ("" if hosted else " Open this link in your browser:\n   " + url))
    print("(Keep this window open. Press Ctrl+C to stop.)")
    if not hosted:
        try:
            import webbrowser; webbrowser.open(url)
        except Exception:
            pass
    threading.Thread(target=alert_loop, daemon=True).start()
    server.serve_forever()
