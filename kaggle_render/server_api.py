"""Lightweight BMO Web API for Kaggle / Render (zero extra dependencies beyond requests)."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import sys

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import router_v6
from bank import AnswerBank
from llm_client import build_messages, stream_llm

LLM_URL = os.environ.get("BMO_URL", "http://127.0.0.1:8080")
PORT = int(os.environ.get("PORT", "8000"))

BANK = AnswerBank()
STATE = {"user_name": None}
HISTORY: list[dict] = []

HTML_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>BMO Chat</title>
<style>body{font-family:sans-serif;max-width:600px;margin:40px auto;background:#B7EBD0;color:#10302A;padding:20px;border-radius:12px}
#log{background:#fff;padding:12px;height:300px;overflow-y:auto;border-radius:8px;margin-bottom:10px}
input{width:75%;padding:8px}button{padding:8px 16px}</style></head>
<body><h2>BMO Online</h2><div id="log"></div>
<input id="q" placeholder="Say something to BMO..." onkeydown="if(event.key==='Enter')send()">
<button onclick="send()">Send</button>
<script>
async function send(){
  const q=document.getElementById('q').value.trim(); if(!q)return;
  document.getElementById('q').value='';
  const log=document.getElementById('log');
  log.innerHTML+=`<div><b>You:</b> ${q}</div>`;
  const r=await fetch('/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({message:q})});
  const d=await r.json();
  log.innerHTML+=`<div><b>BMO [${d.source}]:</b> ${d.reply}</div>`;
  log.scrollTop=log.scrollHeight;
}
</script></body></html>"""


class BMOHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(HTML_PAGE.encode("utf-8"))

    def do_POST(self):
        if self.path != "/chat":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        msg = str(body.get("message", "")).strip()

        reply, _ = router_v6.route_message(msg, STATE)
        source = "code"
        if reply is None:
            reply, _, _ = BANK.lookup(msg, log_miss=False)
            source = "bank"
        if reply is None:
            try:
                msgs = build_messages(msg, HISTORY, STATE)
                res = stream_llm(LLM_URL, msgs, max_tokens=60, temperature=0.5)
                reply = res["reply"]
                source = "llm"
            except Exception as exc:
                reply = f"BMO cannot reach LLM ({exc})"
                source = "error"

        HISTORY.extend([{"role": "user", "content": msg}, {"role": "assistant", "content": reply}])
        HISTORY[:] = HISTORY[-4:]

        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        self.wfile.write(json.dumps({"source": source, "reply": reply}, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    print(f"BMO Web API running on http://0.0.0.0:{PORT}")
    HTTPServer(("0.0.0.0", PORT), BMOHandler).serve_forever()
