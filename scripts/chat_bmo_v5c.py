#!/usr/bin/env python3
"""BMO chat v5 -- talks ONLY to a local llama-server (127.0.0.1).

Runs on Windows (PC test) and Linux (Raspberry Pi 4).

Speed simulation: SIM_TOKENS_PER_SEC only limits how fast text is DISPLAYED.
It does not make the CPU slower and does not simulate the Pi's RAM/CPU.
Default: 3 tok/s on Windows, off (0) on Linux. Override with env BMO_SIM_TPS.
"""
import argparse
import csv
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

import router

# ---------------------------------------------------------------- settings
BASE_DIR = Path(__file__).resolve().parent.parent
LOG_DIR = Path(os.environ.get("BMO_LOG_DIR", str(BASE_DIR / "logs")))
CACHE_PATH = LOG_DIR / "reply_cache.json"
LOG_PATH = LOG_DIR / "chat_log_v5c.csv"

BASE_URL = os.environ.get("BMO_URL", "http://127.0.0.1:8080").rstrip("/")
if urlparse(BASE_URL).hostname not in ("127.0.0.1", "localhost", "::1"):
    sys.exit("Refusing to use a non-local server: %s" % BASE_URL)
CHAT_URL = BASE_URL + "/v1/chat/completions"
HEALTH_URL = BASE_URL + "/health"
MODEL_NAME = "qwen2.5-0.5b-instruct"

MAX_PROMPT_TOKENS = 600
MAX_REPLY_TOKENS = 80
TEMPERATURE = 0.5
MAX_CACHE_ITEMS = 50
MEM_WARN_MB = 1100.0
FEW_SHOT = True  # ~55 extra prompt tokens per request (llama-server reuses the prefix when unchanged)


def _default_sim_tps():
    env = os.environ.get("BMO_SIM_TPS")
    if env is not None:
        try:
            return max(0.0, float(env))
        except ValueError:
            pass
    return 3.0 if os.name == "nt" else 0.0


SIM_TOKENS_PER_SEC = _default_sim_tps()
SLOW_TPS = SIM_TOKENS_PER_SEC or 3.0  # value /slow switches back to
SIM_TTFT = max(0.0, float(os.environ.get("BMO_SIM_TTFT", "0") or 0))
SHOW_SPEAK = bool(os.environ.get("BMO_SHOW_SPEAK"))

BASE_SYSTEM_PROMPT = (
    "You are BMO, a small cheerful living game console from Adventure Time. "
    'Your name is BMO. Never use any other name. Always refer to yourself as "BMO". '
    "Reply in 1-2 short sentences."
)
FEW_SHOT_MESSAGES = [
    {"role": "user", "content": "what is your name"},
    {"role": "assistant", "content": "I am BMO! Do you want to play a game?"},
    {"role": "user", "content": "hello"},
    {"role": "assistant", "content": "Hello friend! BMO is happy to see you!"},
    {"role": "user", "content": "who are you"},
    {"role": "assistant", "content": "I am BMO, your little game console buddy!"},
]

# Never cache creative / memory dependent requests (a cached joke repeats forever).
_NO_CACHE = re.compile(
    r"\b(joke|song|sing|story|poem|riddle|fact|random|another|again|my|remember|i told|i am|im)\b"
    r"|نكتة|اغنية|أغنية|قصة|لغز|اسمي",
    re.IGNORECASE,
)


def speak_hook(sentence):
    """Called once per finished sentence while streaming. Plug Piper TTS in here later."""
    if SHOW_SPEAK:
        print("\n[SPEAK] %s" % sentence)


# ---------------------------------------------------------------- helpers
def normalize_key(text):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", text.lower())).strip()


def estimate_tokens(messages):
    return sum(len(m.get("content", "")) for m in messages) // 4


def update_likes(text, likes):
    m = re.search(r"\bi (?:like|love)\s+([^.!?\n]{2,40})", text, re.IGNORECASE)
    if m:
        item = m.group(1).strip()
        if item.lower() not in [x.lower() for x in likes]:
            likes.append(item)
            del likes[:-5]  # keep the 5 newest
    return likes


def build_messages(user_text, history, state, likes):
    sys_txt = BASE_SYSTEM_PROMPT
    name = state.get("user_name")
    if name:
        sys_txt += "\nThe human you are talking to is named %s. You are BMO, not %s." % (name, name)
    if likes:
        sys_txt += "\nThe human likes: %s." % "; ".join(likes)[:120]
    fixed = [{"role": "system", "content": sys_txt}] + (FEW_SHOT_MESSAGES if FEW_SHOT else [])
    hist = list(history[-4:])  # last 2 exchanges
    msgs = fixed + hist + [{"role": "user", "content": user_text}]
    while estimate_tokens(msgs) > MAX_PROMPT_TOKENS and hist:
        hist.pop(0)
        msgs = fixed + hist + [{"role": "user", "content": user_text}]
    return msgs


_stats_cache = [0.0, (None, None)]


def llama_stats(max_age=5.0):
    """(memory_MB, cpu_seconds) of llama-server, or (None, None). Cached a few seconds."""
    now = time.time()
    if now - _stats_cache[0] < max_age:
        return _stats_cache[1]
    result = (None, None)
    try:
        if os.name == "nt":
            ps = (
                "$p = Get-Process -Name 'llama-server' -ErrorAction SilentlyContinue | Select-Object -First 1; "
                "if ($p) { '{0},{1}' -f [math]::Round($p.WorkingSet64/1MB,1), [math]::Round($p.CPU,1) }"
            )
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command", ps], text=True, timeout=8
            ).strip()
            if out:
                a, b = out.split(",")
                result = (float(a), float(b))
        else:
            pid = subprocess.check_output(["pgrep", "-o", "-x", "llama-server"], text=True, timeout=3).split()[0]
            rss_kb = 0
            with open("/proc/%s/status" % pid) as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        rss_kb = int(line.split()[1])
            with open("/proc/%s/stat" % pid) as f:
                parts = f.read().rsplit(")", 1)[1].split()
            cpu_s = (int(parts[11]) + int(parts[12])) / os.sysconf("SC_CLK_TCK")
            result = (round(rss_kb / 1024.0, 1), round(cpu_s, 1))
    except Exception:
        result = (None, None)
    _stats_cache[0] = now
    _stats_cache[1] = result
    return result


def load_cache():
    try:
        with open(CACHE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_cache(cache):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    if len(cache) > MAX_CACHE_ITEMS:
        cache = dict(list(cache.items())[-MAX_CACHE_ITEMS:])
    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)


LOG_FIELDS = [
    "question", "source", "response", "first_token_s", "first_sentence_s", "tokens",
    "server_tps", "displayed_tps", "total_s", "mem_mb", "prompt_n", "prompt_ms", "prompt_tps", "cache_n", "notes",
]


def log_row(**row):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    new = not LOG_PATH.exists() or LOG_PATH.stat().st_size == 0
    row["response"] = str(row.get("response", "")).replace("\r", " ").replace("\n", " ")
    with open(LOG_PATH, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        if new:
            w.writeheader()
        w.writerow({k: row.get(k, "N/A") for k in LOG_FIELDS})


def server_ok():
    try:
        return requests.get(HEALTH_URL, timeout=3).status_code == 200
    except requests.RequestException:
        return False


# ---------------------------------------------------------------- LLM call
def call_llm(messages, sim_tps):
    """Stream a reply, printing it live. Returns a dict. Ctrl+C stops only this reply."""
    payload = {
        "model": MODEL_NAME,
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": MAX_REPLY_TOKENS,
        "temperature": TEMPERATURE,
        "top_p": 0.9,
        "repeat_penalty": 1.1,
    }
    t0 = time.perf_counter()
    t_first = t_last = t_sentence = None
    shown = 0
    chunks, buf = [], ""
    tokens = server_tps = prompt_n = prompt_ms = prompt_tps = cache_n = None
    interrupted = False
    resp = None
    try:
        resp = requests.post(CHAT_URL, json=payload, stream=True, timeout=(5, 60))
        resp.raise_for_status()
        resp.encoding = "utf-8"  # SSE has no charset -> requests would guess latin-1 and garble Arabic
        for raw in resp.iter_lines(decode_unicode=True):
            if not raw or not raw.startswith("data: "):
                continue
            body = raw[6:].strip()
            if body == "[DONE]":
                break
            try:
                data = json.loads(body)
            except json.JSONDecodeError:
                continue
            choices = data.get("choices") or []
            content = (choices[0].get("delta") or {}).get("content") if choices else None
            if content:
                if t_first is None:
                    if SIM_TTFT > 0:
                        rem = (t0 + SIM_TTFT) - time.perf_counter()
                        if rem > 0:
                            time.sleep(rem)
                    t_first = time.perf_counter()
                if sim_tps > 0:  # pace by absolute schedule so errors don't accumulate
                    wait = (t_first + shown / sim_tps) - time.perf_counter()
                    if wait > 0:
                        time.sleep(wait)
                shown += 1
                t_last = time.perf_counter()
                chunks.append(content)
                print(content, end="", flush=True)
                buf += content
                while True:
                    m = re.search(r"(.+?[\.!\?؟])\s+", buf, re.S)
                    if not m:
                        break
                    if t_sentence is None:
                        t_sentence = time.perf_counter()
                    speak_hook(m.group(1).strip())
                    buf = buf[m.end():]
            usage = data.get("usage")
            if usage and "completion_tokens" in usage:
                tokens = usage["completion_tokens"]
            timings = data.get("timings") or {}
            if "predicted_per_second" in timings:
                server_tps = timings["predicted_per_second"]
            if tokens is None and "predicted_n" in timings:
                tokens = timings["predicted_n"]
            if "prompt_n" in timings:
                prompt_n = timings["prompt_n"]
            if "prompt_ms" in timings:
                prompt_ms = timings["prompt_ms"]
            if "prompt_per_second" in timings:
                prompt_tps = timings["prompt_per_second"]
            if "cache_n" in timings:
                cache_n = timings["cache_n"]
    except KeyboardInterrupt:
        interrupted = True
        print("\n[stopped]", end="")
    finally:
        if resp is not None:
            resp.close()

    if buf.strip() and not interrupted:
        if t_sentence is None:
            t_sentence = time.perf_counter()
        speak_hook(buf.strip())
    print()
    t_end = time.perf_counter()
    reply = "".join(chunks).strip()
    disp_tps = (shown - 1) / (t_last - t_first) if shown > 1 and t_last > t_first else None
    return {
        "reply": reply,
        "interrupted": interrupted,
        "tokens": tokens if tokens is not None else shown,
        "ttft": (t_first - t0) if t_first else None,
        "first_sentence": (t_sentence - t0) if t_sentence else None,
        "server_tps": server_tps,
        "displayed_tps": disp_tps,
        "total": t_end - t0,
        "prompt_n": prompt_n,
        "prompt_ms": prompt_ms,
        "prompt_tps": prompt_tps,
        "cache_n": cache_n,
    }


def fmt(v, nd=2):
    return "N/A" if v is None else ("%.*f" % (nd, v))


# ---------------------------------------------------------------- main loop
def main():
    global SIM_TOKENS_PER_SEC
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", nargs="*", help="run these questions and exit")
    ap.add_argument("--fast", action="store_true", help="disable the tokens/s display limit")
    args = ap.parse_args()
    if args.fast:
        SIM_TOKENS_PER_SEC = 0.0

    if not server_ok():
        print("[ERROR] No llama-server answering at %s. Start it first." % HEALTH_URL)
        return 2

    cache = load_cache()
    history, likes, state = [], [], {}
    counts = {"code": 0, "cache": 0, "llm": 0}
    last = {"server_tps": None, "displayed_tps": None, "ttft": None}

    def mem_note():
        mb, _ = llama_stats()
        if mb is not None and mb > MEM_WARN_MB:
            print("[WARNING] llama-server uses %.0f MB (> %.0f MB budget)" % (mb, MEM_WARN_MB))
        return "N/A" if mb is None else mb

    def remember(user_text, reply):
        history.extend([{"role": "user", "content": user_text}, {"role": "assistant", "content": reply}])
        history[:] = history[-4:]

    def handle(user_text):
        global SIM_TOKENS_PER_SEC
        low = user_text.lower().strip()

        # ---- commands
        if low == "/help":
            print("/stats /memory /budget /clear /fast /slow /speak /face happy|sad|sleep /quit")
            return
        if low == "/clear":
            history.clear(); likes.clear(); state.clear()
            print("[memory cleared]")
            return
        if low == "/memory":
            print("[memory] name=%s | likes=%s | exchanges=%d" % (state.get("user_name"), likes or "-", len(history) // 2))
            return
        if low == "/budget":
            est = estimate_tokens(build_messages("", history, state, likes))
            print("[budget] prompt ~%d/%d tokens | max reply %d" % (est, MAX_PROMPT_TOKENS, MAX_REPLY_TOKENS))
            return
        if low == "/fast":
            SIM_TOKENS_PER_SEC = 0.0
            print("[display limit OFF]")
            return
        if low == "/slow":
            SIM_TOKENS_PER_SEC = SLOW_TPS
            print("[display limit ON: %.1f tokens/s]" % SIM_TOKENS_PER_SEC)
            return
        if low == "/speak":
            global SHOW_SPEAK
            SHOW_SPEAK = not SHOW_SPEAK
            print("[SPEAK markers %s]" % ("ON" if SHOW_SPEAK else "OFF"))
            return
        if low == "/stats":
            mb, cpu = llama_stats(max_age=0)
            total = sum(counts.values()) or 1
            print("[stats] mem=%s MB cpu=%s s | code %d, cache %d, llm %d (of %d)"
                  % (fmt(mb, 1), fmt(cpu, 1), counts["code"], counts["cache"], counts["llm"], total))
            print("[stats] last reply: server %s tok/s | displayed %s tok/s | first token %s s | display limit %s"
                  % (fmt(last["server_tps"], 1), fmt(last["displayed_tps"], 1), fmt(last["ttft"], 2),
                     "%.1f tok/s" % SIM_TOKENS_PER_SEC if SIM_TOKENS_PER_SEC > 0 else "off"))
            print("[stats] prompt: n=%s | cache_n=%s | speed=%s tok/s | ms=%s"
                  % (last.get("prompt_n", "N/A"), last.get("cache_n", "N/A"),
                     fmt(last.get("prompt_tps"), 1), fmt(last.get("prompt_ms"), 1)))
            if mb is not None and mb > MEM_WARN_MB:
                print("[WARNING] memory above %.0f MB budget" % MEM_WARN_MB)
            return

        update_likes(user_text, likes)
        t0 = time.perf_counter()

        # ---- 1) code
        code_reply = router.route_message(user_text, state)
        if code_reply is not None:
            counts["code"] += 1
            print("[code] %s" % code_reply)
            log_row(question=user_text, source="code", response=code_reply,
                    total_s="%.4f" % (time.perf_counter() - t0), mem_mb=mem_note(), notes="ok")
            remember(user_text, code_reply)
            return

        # ---- 2) cache
        key = normalize_key(user_text)
        cacheable = not _NO_CACHE.search(user_text)
        if cacheable and key in cache:
            counts["cache"] += 1
            print("[cache] %s" % cache[key])
            log_row(question=user_text, source="cache", response=cache[key],
                    total_s="%.4f" % (time.perf_counter() - t0), mem_mb=mem_note(), notes="ok")
            remember(user_text, cache[key])
            return

        # ---- 3) LLM
        msgs = build_messages(user_text, history, state, likes)
        print("[llm] ", end="", flush=True)
        try:
            r = call_llm(msgs, SIM_TOKENS_PER_SEC)
        except requests.RequestException as exc:
            print("\n[llm] ERROR: %s" % exc)
            log_row(question=user_text, source="llm", response="", total_s="%.3f" % (time.perf_counter() - t0),
                    mem_mb=mem_note(), notes="error: %s" % exc)
            return
        counts["llm"] += 1
        last.update(server_tps=r["server_tps"], displayed_tps=r["displayed_tps"], ttft=r["ttft"],
                    prompt_n=r.get("prompt_n"), prompt_ms=r.get("prompt_ms"),
                    prompt_tps=r.get("prompt_tps"), cache_n=r.get("cache_n"))
        log_row(question=user_text, source="llm", response=r["reply"], first_token_s=fmt(r["ttft"], 3),
                first_sentence_s=fmt(r["first_sentence"], 3), tokens=r["tokens"],
                server_tps=fmt(r["server_tps"]), displayed_tps=fmt(r["displayed_tps"]),
                total_s=fmt(r["total"], 3), mem_mb=mem_note(),
                prompt_n=r.get("prompt_n", "N/A"), prompt_ms=fmt(r.get("prompt_ms"), 1),
                prompt_tps=fmt(r.get("prompt_tps"), 1), cache_n=r.get("cache_n", "N/A"),
                notes="interrupted" if r["interrupted"] else "ok")
        if r["reply"] and not r["interrupted"]:
            remember(user_text, r["reply"])
            if cacheable:
                cache[key] = r["reply"]
                save_cache(cache)

    if args.batch is not None:
        for q in args.batch:
            print("\n> %s" % q)
            handle(q)
        handle("/stats")
        return 0

    print("BMO v5 ready. /help for commands, /quit to exit. (Ctrl+C stops a reply.)")
    if SIM_TOKENS_PER_SEC > 0:
        print("[display limited to %.1f tokens/s -- /fast to disable]" % SIM_TOKENS_PER_SEC)
    while True:
        try:
            user_text = input("\nYou: ").strip()
        except EOFError:
            break
        except KeyboardInterrupt:
            print("\n(use /quit to exit)")
            continue
        if not user_text:
            continue
        if user_text.lower() in ("/quit", "/exit", "exit", "quit"):
            break
        handle(user_text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
