"""QueueSense server: venues with login, one queue per venue, SMS/WhatsApp alerts.
Citizen phone numbers live only in memory while the person waits."""
import os, re, json, math, time, hmac, hashlib, secrets, threading
import urllib.request, urllib.parse, urllib.error, base64
from datetime import datetime
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
DB = os.path.join(ROOT, "venues.json")
LOCK = threading.RLock()
VENUES, QUEUES, SESSIONS, FAILS, OUTBOX = {}, {}, {}, {}, []
TYPES = ["clinic", "hospital", "lab", "aadhaar centre", "government office"]
STATUS = ["open", "paused", "closed"]
TWILIO = os.environ.get("TWILIO_BASE", "https://api.twilio.com")

MSG = {
 "en": {"join": "{v}: your token is #{n}. About {m} min wait. We will message you when it is time to leave.",
        "go": "{v}: token #{n} - please leave now, your turn is almost here."},
 "hi": {"join": "{v}: आपका टोकन #{n} है। लगभग {m} मिनट का इंतज़ार। निकलने का समय होने पर हम संदेश भेजेंगे।",
        "go": "{v}: टोकन #{n} - अभी निकलिए, आपकी बारी आने वाली है।"},
 "ta": {"join": "{v}: உங்கள் டோக்கன் #{n}. சுமார் {m} நிமிடம் காத்திருக்க வேண்டும். புறப்பட வேண்டிய நேரத்தில் தகவல் அனுப்புவோம்.",
        "go": "{v}: டோக்கன் #{n} - இப்போது புறப்படுங்கள், உங்கள் முறை வரப்போகிறது."}}

# ---------- passwords and venue storage (venues hold no citizen data) ----------
def hash_pw(pw, salt=None):
    salt = salt or secrets.token_hex(8)
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 100000).hex()

def check_pw(pw, stored):
    return hmac.compare_digest(hash_pw(pw, stored.split("$")[0]), stored)

def new_venue(name, typ, counters, minutes, pw):
    return {"name": name, "type": typ, "counters": counters, "minutes": minutes,
            "status": "open", "notice": "", "pw": hash_pw(pw)}

def save():
    with open(DB + ".tmp", "w") as f:
        json.dump(VENUES, f)
    os.replace(DB + ".tmp", DB)

def load():
    if os.path.exists(DB):
        with open(DB) as f:
            VENUES.update(json.load(f))
    if not VENUES:  # demo venues so the app is never empty
        pw = os.environ.get("DEMO_PASSWORD", "demo1234")
        VENUES["demo-clinic"] = new_venue("Demo Clinic", "clinic", 1, 8, pw)
        VENUES["demo-aadhaar"] = new_venue("Demo Aadhaar Centre", "aadhaar centre", 2, 12, pw)

# ---------- queues ----------
def queue(slug):
    return QUEUES.setdefault(slug, {"next": 1, "tickets": []})

def waiting(slug):
    return [t for t in queue(slug)["tickets"] if t["state"] == "waiting"]

def finish(t, state):
    t["state"], t["ended"], t["phone"] = state, time.time(), None  # number deleted here

def estimate(slug, ahead):
    v = VENUES[slug]
    wait = math.ceil(ahead / max(1, v["counters"])) * v["minutes"]
    if os.environ.get("USE_MODEL") == "1":  # optional LightGBM hook
        try:
            import joblib
            now = datetime.now()
            m = getattr(estimate, "m", None) or joblib.load(os.path.join(ROOT, "ml", "model.joblib"))
            estimate.m = m
            r = float(m.predict([[now.hour, now.weekday(), ahead, v["counters"], 0.1, v["minutes"]]])[0])
            if 0 <= r <= 300:
                return round(r)
        except Exception:
            pass
    return wait

def public(slug):
    v, w = VENUES[slug], len(waiting(slug))
    return {"slug": slug, "name": v["name"], "type": v["type"], "status": v["status"],
            "notice": v["notice"], "waiting": w, "wait_min": estimate(slug, w), "counters": v["counters"]}

# ---------- alerts ----------
def clean_phone(p):
    d = re.sub(r"\D", "", p or "")
    if len(d) == 10:
        d = "91" + d
    return "+" + d if 11 <= len(d) <= 15 else None

def send(slug, t, kind, text):
    entry = {"time": datetime.now().strftime("%H:%M:%S"), "venue": slug, "token": t["n"],
             "kind": kind, "channel": t["channel"], "status": "simulated"}
    sid, tok = os.environ.get("TWILIO_ACCOUNT_SID"), os.environ.get("TWILIO_AUTH_TOKEN")
    wa = t["channel"] == "whatsapp"
    frm = os.environ.get("TWILIO_WHATSAPP_FROM" if wa else "TWILIO_SMS_FROM")
    phone = t.get("phone")
    if sid and tok and frm and phone:
        to = ("whatsapp:" if wa else "") + phone
        data = urllib.parse.urlencode({"To": to, "From": frm, "Body": text}).encode()
        req = urllib.request.Request(f"{TWILIO}/2010-04-01/Accounts/{sid}/Messages.json", data=data)
        req.add_header("Authorization", "Basic " + base64.b64encode(f"{sid}:{tok}".encode()).decode())
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                entry["status"] = f"sent (HTTP {r.status})"
        except urllib.error.HTTPError as e:
            body = re.sub(r"\+?\d{8,}", "[number]", e.read().decode("utf8", "ignore"))[:140]
            entry["status"] = f"failed (HTTP {e.code}) {body}"
        except Exception as e:
            entry["status"] = "failed: " + str(e)[:80]
    with LOCK:
        OUTBOX.append(entry)
        del OUTBOX[:-200]

def alert_loop():
    while True:
        time.sleep(10)
        try:
            work, now = [], time.time()
            with LOCK:
                for slug, qq in QUEUES.items():
                    for t in qq["tickets"]:
                        if t["state"] == "waiting" and now - t["joined"] > 12 * 3600:
                            finish(t, "expired")
                    qq["tickets"] = [t for t in qq["tickets"] if t["state"] in ("waiting", "serving")
                                     or now - t.get("ended", now) < 3600]
                    for i, t in enumerate([t for t in qq["tickets"] if t["state"] == "waiting"]):
                        if t["phone"] and i <= 1 and "go" not in t["sent"]:
                            t["sent"].add("go")
                            work.append((slug, t, MSG[t["lang"]]["go"].format(v=VENUES[slug]["name"], n=t["n"])))
            for slug, t, text in work:
                send(slug, t, "leave now", text)
        except Exception as e:
            print("alert loop error:", e)

# ---------- HTTP ----------
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, obj, ctype="application/json"):
        body = obj.encode() if isinstance(obj, str) else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def who(self):  # venue slug of a logged-in staff member, or None
        tok = self.headers.get("Authorization", "")[7:]
        s = SESSIONS.get(tok)
        if s and s[1] > time.time() and s[0] in VENUES:
            return s[0]

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 10000:
            return {}
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        qs = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        pages = {"/": "index.html", "/venue": "venue.html"}
        if u.path in pages:
            with open(os.path.join(WEB, pages[u.path]), encoding="utf8") as f:
                return self.reply(200, f.read(), "text/html")
        with LOCK:
            if u.path == "/api/venues":
                return self.reply(200, [public(s) for s in VENUES])
            if u.path == "/api/venue" and qs.get("v") in VENUES:
                return self.reply(200, public(qs["v"]))
            if u.path == "/api/ticket" and qs.get("v") in VENUES:
                slug = qs["v"]
                t = next((t for t in queue(slug)["tickets"] if str(t["n"]) == qs.get("n")), None)
                if not t or not hmac.compare_digest(t["key"], qs.get("key", "")):
                    return self.reply(404, {"error": "Ticket not found"})
                w = waiting(slug)
                ahead = w.index(t) if t in w else 0
                srv = [x["n"] for x in queue(slug)["tickets"] if x["state"] == "serving"]
                return self.reply(200, {"state": t["state"], "ahead": ahead, "wait_min": estimate(slug, ahead),
                                        "serving": srv[-1] if srv else None, "venue": VENUES[slug]["name"]})
            if u.path == "/api/me":
                slug = self.who()
                if not slug:
                    return self.reply(401, {"error": "Please log in"})
                tk = [{"n": t["n"], "state": t["state"], "walkin": t["walkin"], "alerts": bool(t["phone"])}
                      for t in queue(slug)["tickets"]]
                log = [o for o in OUTBOX if o["venue"] == slug][-15:][::-1]
                return self.reply(200, {**public(slug), "minutes": VENUES[slug]["minutes"], "tickets": tk, "outbox": log})
        self.reply(404, {"error": "Not found"})

    def do_POST(self):
        p, b = urllib.parse.urlparse(self.path).path, self.body()
        if p == "/api/signup":
            name, pw = str(b.get("name", "")).strip()[:60], str(b.get("password", ""))
            typ = b.get("type") if b.get("type") in TYPES else None
            try:
                c, m = int(b.get("counters")), int(b.get("minutes"))
            except (TypeError, ValueError):
                c = m = 0
            if len(name) < 3 or len(pw) < 8 or not typ or not (1 <= c <= 50) or not (1 <= m <= 120):
                return self.reply(400, {"error": "Enter a name (3+ letters), a type, counters 1-50, minutes 1-120 and a password of 8+ characters"})
            with LOCK:
                slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "venue"
                if slug in VENUES:
                    slug += "-" + secrets.token_hex(2)
                VENUES[slug] = new_venue(name, typ, c, m, pw)
                save()
                tok = secrets.token_urlsafe(24)
                SESSIONS[tok] = (slug, time.time() + 12 * 3600)
            return self.reply(200, {"slug": slug, "token": tok})
        if p == "/api/login":
            slug, pw = str(b.get("slug", "")).strip().lower(), str(b.get("password", ""))
            with LOCK:
                n, until = FAILS.get(slug, (0, 0))
                if n >= 5 and until > time.time():
                    return self.reply(429, {"error": "Too many wrong attempts. Try again in 5 minutes."})
                if slug in VENUES and check_pw(pw, VENUES[slug]["pw"]):
                    FAILS.pop(slug, None)
                    tok = secrets.token_urlsafe(24)
                    SESSIONS[tok] = (slug, time.time() + 12 * 3600)
                    return self.reply(200, {"slug": slug, "token": tok})
                FAILS[slug] = (n + 1, time.time() + 300)
            return self.reply(401, {"error": "Wrong venue id or password"})
        if p == "/api/join":
            slug = b.get("v")
            with LOCK:
                if slug not in VENUES:
                    return self.reply(404, {"error": "Venue not found"})
                v, qq = VENUES[slug], queue(slug)
                if v["status"] != "open":
                    return self.reply(400, {"error": f"This queue is {v['status']} right now."})
                if len(waiting(slug)) >= 500:
                    return self.reply(400, {"error": "Queue is full"})
                phone = clean_phone(b.get("phone")) if b.get("phone") else None
                if b.get("phone") and not phone:
                    return self.reply(400, {"error": "That phone number does not look right"})
                if phone and not b.get("consent"):
                    return self.reply(400, {"error": "Please tick the consent box to get alerts"})
                lang = b.get("lang") if b.get("lang") in MSG else "en"
                t = {"n": qq["next"], "key": secrets.token_urlsafe(8), "state": "waiting", "walkin": False,
                     "joined": time.time(), "phone": phone, "lang": lang, "sent": set(),
                     "channel": "whatsapp" if b.get("channel") == "whatsapp" else "sms"}
                qq["next"] += 1
                qq["tickets"].append(t)
                ahead = len(waiting(slug)) - 1
                wait = estimate(slug, ahead)
                text = MSG[lang]["join"].format(v=v["name"], n=t["n"], m=wait)
            if phone:
                send(slug, t, "joined", text)
            return self.reply(200, {"n": t["n"], "key": t["key"], "alerts": bool(phone), "wait_min": wait})
        if p == "/api/cancel":
            with LOCK:
                slug = b.get("v")
                t = next((t for t in queue(slug)["tickets"] if t["n"] == b.get("n")), None) if slug in VENUES else None
                if t and hmac.compare_digest(t["key"], str(b.get("key", ""))) and t["state"] == "waiting":
                    finish(t, "cancelled")
            return self.reply(200, {"ok": True})
        # ---- everything below needs a venue login ----
        slug = self.who()
        if not p.startswith("/api/me/") and p != "/api/logout":
            return self.reply(404, {"error": "Not found"})
        if not slug:
            return self.reply(401, {"error": "Please log in"})
        with LOCK:
            qq, v = queue(slug), VENUES[slug]
            if p == "/api/logout":
                SESSIONS.pop(self.headers.get("Authorization", "")[7:], None)
            elif p == "/api/me/next":
                for t in qq["tickets"]:
                    if t["state"] == "serving":
                        finish(t, "done")
                w = waiting(slug)
                if w:
                    w[0]["state"] = "serving"
                    w[0]["phone"] = None
            elif p == "/api/me/walkin":
                qq["tickets"].append({"n": qq["next"], "key": secrets.token_urlsafe(8), "state": "waiting",
                                      "walkin": True, "joined": time.time(), "phone": None, "lang": "en",
                                      "sent": set(), "channel": "sms"})
                qq["next"] += 1
            elif p == "/api/me/skip":
                for t in qq["tickets"]:
                    if t["n"] == b.get("n") and t["state"] in ("waiting", "serving"):
                        finish(t, "no-show")
            elif p == "/api/me/settings":
                try:
                    c, m = int(b.get("counters", v["counters"])), int(b.get("minutes", v["minutes"]))
                    if 1 <= c <= 50 and 1 <= m <= 120:
                        v["counters"], v["minutes"] = c, m
                except (TypeError, ValueError):
                    pass
                if b.get("status") in STATUS:
                    v["status"] = b["status"]
                v["notice"] = str(b.get("notice", v["notice"]))[:140]
                save()
            else:
                return self.reply(404, {"error": "Not found"})
        self.reply(200, {"ok": True})

if __name__ == "__main__":
    load()
    threading.Thread(target=alert_loop, daemon=True).start()
    port = int(os.environ.get("PORT", 8000))
    host = "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1"
    print(f"QueueSense is running on http://{host}:{port}")
    ThreadingHTTPServer((host, port), H).serve_forever()
