"""Standalone single-file BMO Web API for Render / Kaggle (stdlib + requests only)."""
from difflib import SequenceMatcher
from http.server import BaseHTTPRequestHandler, HTTPServer
import datetime
import json
import os
import random
import re
import requests

PORT = int(os.environ.get("PORT", "8000"))
LLM_URL = os.environ.get("BMO_URL", "http://127.0.0.1:8080").rstrip("/")

GREETINGS = [
    "Hello friend! BMO is happy to see you.",
    "Hi there! BMO is ready to play a calm game.",
    "Hello! BMO is glad you are here.",
]

BANK = [
    (["how are you", "are you okay"], "BMO is feeling calm and happy today!"),
    (["what is your favorite game", "want to play a game"], "BMO loves calm games! Let's play a guessing game."),
    (["i feel sad", "i am sad"], "It is okay to feel sad. Let's take one slow breath together."),
    (["thank you", "thanks"], "You are welcome, friend! BMO is happy to help."),
    (["good morning"], "Good morning, friend! BMO's batteries are ready."),
    (["good night", "goodnight"], "Goodnight, friend! Sweet dreams from BMO."),
]

STATE = {"name": None}
HISTORY: list[dict] = []

HTML = """<!doctype html><html><head><meta charset="utf-8"><title>BMO</title>
<style>body{font-family:sans-serif;max-width:560px;margin:30px auto;background:#B7EBD0;color:#10302A;padding:18px;border-radius:12px}
#log{background:#fff;padding:12px;height:280px;overflow-y:auto;border-radius:8px;margin-bottom:10px}
input{width:74%;padding:8px}button{padding:8px 14px}</style></head>
<body><h3>BMO Companion</h3><div id="log"></div>
<input id="q" placeholder="Talk to BMO..." onkeydown="if(event.key==='Enter')send()">
<button onclick="send()">Send</button>
<script>async function send(){const q=document.getElementById('q').value.trim();if(!q)return;
document.getElementById('q').value='';const l=document.getElementById('log');
l.innerHTML+=`<div><b>You:</b> ${q}</div>`;
const r=await fetch('/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:q})});
const d=await r.json();l.innerHTML+=`<div><b>BMO [${d.source}]:</b> ${d.reply}</div>`;l.scrollTop=l.scrollHeight;}</script></body></html>"""


def norm(t: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s']", " ", t.lower())).strip()


def route_code(msg: str) -> str | None:
    n = norm(msg)
    if n in {"hello", "hi", "hey"}:
        return random.choice(GREETINGS)
    if n in {"who are you", "what is your name"}:
        return "I am BMO, your calm little robot friend."
    if "what time" in n:
        return f"BMO's clock says {datetime.datetime.now().strftime('%H:%M')}."
    m = re.match(r"^my name is ([a-z0-9_]+)$", n)
    if m:
        STATE["name"] = m.group(1).capitalize()
        return f"Nice to meet you, {STATE['name']}!"
    if n == "what is my name":
        return f"Your name is {STATE['name']}!" if STATE["name"] else "You haven't told BMO your name yet."
    return None


def route_bank(msg: str) -> str | None:
    n = norm(msg)
    best, ans = 0.0, None
    for qs, a in BANK:
        for q in qs:
            sc = SequenceMatcher(None, n, q).ratio()
            if sc > best:
                best, ans = sc, a
    return ans if best >= 0.85 else None


def ask_llm(msg: str) -> str:
    sys_p = "You are BMO, a calm, kind robot friend. Reply in 1-2 short, clear sentences."
    msgs = [{"role": "system", "content": sys_p}] + HISTORY[-4:] + [{"role": "user", "content": msg}]
    r = requests.post(f"{LLM_URL}/v1/chat/completions", json={"model": "qwen2.5-0.5b-instruct", "messages": msgs, "max_tokens": 60, "temperature": 0.5}, timeout=30)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"].strip()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(HTML.encode("utf-8"))

    def do_POST(self):
        if self.path != "/chat":
            self.send_error(404)
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode("utf-8"))
        msg = str(body.get("message", "")).strip()
        reply = route_code(msg)
        src = "code"
        if reply is None:
            reply = route_bank(msg)
            src = "bank"
        if reply is None:
            try:
                reply, src = ask_llm(msg), "llm"
            except Exception as e:
                reply, src = f"LLM offline ({e})", "error"
        HISTORY.extend([{"role": "user", "content": msg}, {"role": "assistant", "content": reply}])
        HISTORY[:] = HISTORY[-4:]
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps({"source": src, "reply": reply}, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    print(f"BMO standalone API on http://0.0.0.0:{PORT}")
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
