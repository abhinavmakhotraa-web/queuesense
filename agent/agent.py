"""QueueSense agent: understands Hindi, Tamil, English and Hinglish and calls tools.
Rule-based for now. To use an LLM later, replace chat() and keep the same input/output.
T gives the agent its tools: T.find, T.new_token, T.info, T.VENUE (provided by the backend).
"""
import re, json

# ---------- Multilingual agent (rule based) ----------
def detect_lang(msg):
    if re.search(r"[\u0B80-\u0BFF]", msg): return "ta"
    if re.search(r"[\u0900-\u097F]", msg): return "hi"
    if re.search(r"\b(mera|meri|kab|kitna|kitne|aayega|nahi|haan|karo|batao|lena|hai|mujhe|abhi|jaldi|raddh)\b", msg.lower()): return "hinglish"
    return "en"

def intent(msg):
    m = msg.lower()
    if re.search(r"cancel|raddh|रद्द|ரத்து|hatao|hata do|nahi aa", m): return "cancel"
    if re.search(r"join|line mein|line me|number lena|token lena|book|जुड़|लाइन|சேர|டோக்கன்|register", m): return "join"
    if re.search(r"kab|kitna|kitne|status|how long|wait|when|turn|number|कब|कितना|नंबर|எப்போது|எவ்வளவு|நேரம்|எண்", m): return "status"
    if re.search(r"doctor|dawai|medicine|fever|bukhar|pain|dard|दवा|बुखार|மருந்து|காய்ச்சல்|dose", m): return "medical"
    if re.search(r"^(yes|y|haan|han|ha|ok|हाँ|हां|ஆம்)\b", m): return "yes"
    if re.search(r"^(no|nahi|nahin|नहीं|இல்லை)\b", m): return "no"
    if re.search(r"hi\b|hello|namaste|नमस्ते|வணக்கம்", m): return "hello"
    return "unknown"

R = {
 "hello": {"en": "Hello! I can help you join the queue, check your wait, or cancel. Try: 'join queue' or 'mera number kab aayega?'",
           "hinglish": "Namaste! Main queue mein join karne, wait dekhne ya cancel karne mein madad kar sakta hoon.",
           "hi": "नमस्ते! मैं कतार में जुड़ने, इंतज़ार का समय देखने या रद्द करने में मदद कर सकता हूँ।",
           "ta": "வணக்கம்! வரிசையில் சேர, காத்திருப்பு நேரம் பார்க்க அல்லது ரத்து செய்ய உதவுவேன்."},
 "joined": {"en": "You're in! Token {t}. {a} people ahead, about {w} minutes. I'll alert you when it's time to leave.",
            "hinglish": "Aap queue mein hain! Token {t}. Aapke aage {a} log hain, lagbhag {w} minute. Nikalne ka time aane par main bataunga.",
            "hi": "आप कतार में हैं! टोकन {t}। आपके आगे {a} लोग हैं, लगभग {w} मिनट। निकलने का समय होने पर मैं बताऊँगा।",
            "ta": "நீங்கள் வரிசையில் உள்ளீர்கள்! டோக்கன் {t}. உங்களுக்கு முன் {a} பேர், சுமார் {w} நிமிடம். புறப்பட வேண்டிய நேரத்தில் தெரிவிப்பேன்."},
 "status": {"en": "Token {t}: {a} people ahead, about {w} minutes.",
            "hinglish": "Token {t}: aapke aage {a} log hain, lagbhag {w} minute.",
            "hi": "टोकन {t}: आपके आगे {a} लोग हैं, लगभग {w} मिनट।",
            "ta": "டோக்கன் {t}: உங்களுக்கு முன் {a} பேர், சுமார் {w} நிமிடம்."},
 "next": {"en": "You're next! Please be at the desk.", "hinglish": "Aapka number agla hai! Kripya desk par rahiye.",
          "hi": "आपका नंबर अगला है! कृपया डेस्क पर रहिए।", "ta": "அடுத்தது நீங்கள்தான்! தயவுசெய்து மேசைக்கு வாருங்கள்."},
 "leave": {"en": "🔔 Leave now! About {w} minutes left and you need {tr} minutes to travel.",
           "hinglish": "🔔 Abhi nikliye! Lagbhag {w} minute bache hain aur aapko {tr} minute lagenge.",
           "hi": "🔔 अभी निकलिए! लगभग {w} मिनट बचे हैं और आपको {tr} मिनट लगेंगे।",
           "ta": "🔔 இப்போதே புறப்படுங்கள்! சுமார் {w} நிமிடம் உள்ளது, பயணம் {tr} நிமிடம்."},
 "no_token": {"en": "You don't have a token yet. Say 'join queue' first.", "hinglish": "Aapka abhi koi token nahi hai. Pehle 'join queue' likhiye.",
              "hi": "आपका अभी कोई टोकन नहीं है। पहले 'join queue' लिखिए।", "ta": "உங்களிடம் டோக்கன் இல்லை. முதலில் 'join queue' என்று எழுதுங்கள்."},
 "confirm": {"en": "Do you want to cancel token {t}? Reply yes or no.", "hinglish": "Kya aap token {t} cancel karna chahte hain? Haan ya nahi likhiye.",
             "hi": "क्या आप टोकन {t} रद्द करना चाहते हैं? हाँ या नहीं लिखिए।", "ta": "டோக்கன் {t} ரத்து செய்யவா? ஆம் அல்லது இல்லை என்று எழுதுங்கள்."},
 "cancelled": {"en": "Token {t} cancelled.", "hinglish": "Token {t} cancel ho gaya.", "hi": "टोकन {t} रद्द हो गया।", "ta": "டோக்கன் {t} ரத்து செய்யப்பட்டது."},
 "kept": {"en": "OK, your token is kept.", "hinglish": "Theek hai, aapka token rakha hai.", "hi": "ठीक है, आपका टोकन रखा है।", "ta": "சரி, உங்கள் டோக்கன் அப்படியே உள்ளது."},
 "medical": {"en": "I can't give medical advice. Please ask the clinic staff.", "hinglish": "Main medical salah nahi de sakta. Kripya clinic staff se poochiye.",
             "hi": "मैं चिकित्सा सलाह नहीं दे सकता। कृपया क्लिनिक स्टाफ से पूछें।", "ta": "என்னால் மருத்துவ ஆலோசனை தர இயலாது. தயவுசெய்து ஊழியர்களிடம் கேளுங்கள்."},
 "closed": {"en": "The venue is {s} right now, so joining is not possible.", "hinglish": "Venue abhi {s} hai, isliye join nahi ho sakta.",
            "hi": "वेन्यू अभी {s} है, इसलिए जुड़ना संभव नहीं।", "ta": "இடம் இப்போது {s}. சேர முடியாது."},
 "badphone": {"en": "Please enter a valid mobile number (10 digits, or with country code).", "hinglish": "Kripya sahi mobile number likhiye (10 digit).",
              "hi": "कृपया सही मोबाइल नंबर लिखिए (10 अंक)।", "ta": "சரியான மொபைல் எண்ணை எழுதுங்கள் (10 இலக்கம்)."},
 "unknown": {"en": "Sorry, I didn't get that. Try 'join queue', 'how long is my wait?' or 'cancel'.",
             "hinglish": "Maaf kijiye, samajh nahi aaya. 'join queue', 'mera number kab aayega' ya 'cancel' likhiye.",
             "hi": "क्षमा करें, समझ नहीं आया। 'join queue', 'मेरा नंबर कब आएगा' या 'cancel' लिखिए।",
             "ta": "மன்னிக்கவும், புரியவில்லை. 'join queue', 'எவ்வளவு நேரம்' அல்லது 'cancel' என்று எழுதுங்கள்."},
}
def say(key, lang, **kw): return R[key][lang].format(**kw)

def chat(body, T):
    msg = (body.get("message") or "").strip()
    token = body.get("token")
    lang = detect_lang(msg)
    if lang == "en" and body.get("lang") in ("hi", "ta", "hinglish") and intent(msg) in ("yes", "no"):
        lang = body["lang"]
    it = intent(msg)
    if it == "join" and body.get("alert_lang") in ("en", "hi", "ta", "hinglish"):
        lang = body["alert_lang"]          # person's chosen language for replies and alerts
    steps = [f"Language detected: {lang}", f"Intent found: {it}"]
    tok = T.find(token) if token else None
    out = {"lang": lang, "steps": steps, "token": token}
    if it == "hello":
        out["reply"] = say("hello", lang)
    elif it == "medical":
        out["reply"] = say("medical", lang)
    elif it == "join":
        if T.VENUE["status"] != "Open":
            out["reply"] = say("closed", lang, s=T.VENUE["status"])
        elif tok and tok["status"] == "waiting":
            i = T.info(tok); out["reply"] = say("status", lang, t=i["token"], a=i["ahead"], w=i["wait"])
        else:
            channel = body.get("channel") if body.get("channel") in ("sms", "whatsapp") else None
            phone = T.clean_phone(body.get("phone")) if channel and body.get("consent") else None
            if channel and body.get("consent") and not phone:
                out["reply"] = say("badphone", lang); return out
            tok = T.new_token(None, bool(body.get("priority")), int(body.get("travel") or 20), False, phone, channel if phone else None, lang)
            steps.append(f"Tool called: join_queue -> {tok['token']}")
            i = T.info(tok); steps.append(f"Tool called: predict_wait(queue_length={i['ahead']}) -> {i['wait']} min")
            if phone:
                T.notify(tok, "joined", t=i["token"], a=i["ahead"], w=i["wait"])
                steps.append(f"Tool called: send_alert -> {channel} confirmation queued")
            out["token"] = tok["token"]
            out["reply"] = say("joined", lang, t=i["token"], a=i["ahead"], w=i["wait"])
    elif it == "status":
        if not tok: out["reply"] = say("no_token", lang)
        else:
            i = T.info(tok); steps.append("Tool called: get_status -> " + json.dumps(i))
            if i["status"] != "waiting": out["reply"] = f"Token {tok['token']}: {i['status']}."
            elif i["ahead"] == 0: out["reply"] = say("next", lang)
            else: out["reply"] = say("status", lang, t=i["token"], a=i["ahead"], w=i["wait"])
    elif it == "cancel":
        if not tok or tok["status"] != "waiting": out["reply"] = say("no_token", lang)
        else: out["reply"] = say("confirm", lang, t=tok["token"]); out["awaiting"] = "cancel"
    elif it in ("yes", "no") and body.get("awaiting") == "cancel" and tok:
        if it == "yes":
            tok["status"] = "cancelled"; T.release(tok); steps.append("Tool called: cancel_token")
            out["reply"] = say("cancelled", lang, t=tok["token"])
        else: out["reply"] = say("kept", lang)
    else:
        out["reply"] = say("unknown", lang)
    return out

