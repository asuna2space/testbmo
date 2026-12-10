import argparse
import csv
import json
import os
import re
import subprocess
import time
import requests

from router import route_message

URL = "http://127.0.0.1:8080/v1/chat/completions"
CACHE_PATH = r"D:\BMO_TEST\logs\reply_cache.json"
LOG_PATH = r"D:\BMO_TEST\logs\chat_log.csv"

MAX_PROMPT_TOKENS = 600
MAX_REPLY_TOKENS = 80
TEMPERATURE = 0.5
MAX_CACHE_ITEMS = 50
WORKING_SET_WARN_MB = 1100.0

BASE_SYSTEM_PROMPT = (
    'You are BMO, a small cheerful living game console from Adventure Time. '
    'Your name is BMO. Never use any other name. Always refer to yourself as "BMO". '
    'Reply in 1-2 short sentences.'
)


def normalize_key(text: str) -> str:
    low = text.lower().strip()
    return re.sub(r"[^\w\s\u0600-\u06FF]", "", low).strip()


def is_memory_dependent(text: str) -> bool:
    low = text.lower()
    return bool(re.search(r"\b(my|i told|remember|i am|i'm|name is)\b", low))


def extract_memory_facts(text: str, current_summary: str) -> str:
    facts = [f.strip() for f in current_summary.split(";") if f.strip()] if current_summary else []
    m_name = re.search(r"\bmy name is\s+([A-Za-z0-9_\u0600-\u06FF]+)", text, re.IGNORECASE)
    if m_name:
        fact = f"User's name is {m_name.group(1)}"
        facts = [f for f in facts if not f.startswith("User's name is")]
        facts.append(fact)
    m_like = re.search(r"\bi (?:like|love)\s+([^.!?\n]{2,40})", text, re.IGNORECASE)
    if m_like:
        facts.append(f"Likes {m_like.group(1).strip()}")
    summary = "; ".join(facts)
    return summary[:200]


def estimate_tokens(messages) -> int:
    total_chars = sum(len(m.get("content", "")) for m in messages)
    return total_chars // 4


def build_messages(user_text: str, history: list, memory_summary: str):
    summary_line = f"Known about user: {memory_summary}" if memory_summary else "Known about user: (none)"
    sys_content = f"{BASE_SYSTEM_PROMPT}\n{summary_line}"
    trimmed_history = list(history[-4:])  # last 2 exchanges (4 msgs)

    def _assemble(hist, sys_txt):
        return [{"role": "system", "content": sys_txt}] + hist + [{"role": "user", "content": user_text}]

    msgs = _assemble(trimmed_history, sys_content)
    while estimate_tokens(msgs) > MAX_PROMPT_TOKENS and trimmed_history:
        trimmed_history.pop(0)
        msgs = _assemble(trimmed_history, sys_content)

    if estimate_tokens(msgs) > MAX_PROMPT_TOKENS and memory_summary:
        # Trim summary to fit
        allowed_chars = max(0, (MAX_PROMPT_TOKENS - estimate_tokens(_assemble([], BASE_SYSTEM_PROMPT))) * 4 - 30)
        short_sum = memory_summary[:allowed_chars]
        sys_content = f"{BASE_SYSTEM_PROMPT}\nKnown about user: {short_sum}"
        msgs = _assemble(trimmed_history, sys_content)

    return msgs


def get_llama_stats():
    """Query llama-server WorkingSet (MB) and CPU (%) via PowerShell."""
    ps_cmd = (
        "$p = Get-Process -Name 'llama-server' -ErrorAction SilentlyContinue | Select-Object -First 1; "
        "if ($p) { "
        "$ws = [math]::Round($p.WorkingSet64 / 1MB, 2); "
        "$cpu = [math]::Round($p.CPU, 2); "
        "Write-Output \"$ws,$cpu\" "
        "} else { Write-Output '0,0' }"
    )
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            text=True,
            timeout=5,
        ).strip()
        ws_str, cpu_str = out.split(",")
        return float(ws_str), float(cpu_str)
    except Exception:
        return 0.0, 0.0


def load_cache() -> dict:
    if os.path.exists(CACHE_PATH):
        try:
            with open(CACHE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_cache(cache: dict):
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
    # Keep at most MAX_CACHE_ITEMS
    if len(cache) > MAX_CACHE_ITEMS:
        keys = list(cache.keys())[-MAX_CACHE_ITEMS:]
        cache = {k: cache[k] for k in keys}
    with open(CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)


def log_interaction(question, source, reply, ttft, first_sent, tokens, tps, total_sec, ws_mb, notes):
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    exists = os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 0
    fieldnames = [
        "question",
        "source",
        "response",
        "first_token_seconds",
        "first_sentence_seconds",
        "tokens",
        "tokens_per_second",
        "total_seconds",
        "working_set_mb",
        "notes",
    ]
    with open(LOG_PATH, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        if not exists:
            w.writeheader()
        w.writerow(
            {
                "question": question,
                "source": source,
                "response": reply.replace("\r\n", " ").replace("\n", " "),
                "first_token_seconds": ttft,
                "first_sentence_seconds": first_sent,
                "tokens": tokens,
                "tokens_per_second": tps,
                "total_seconds": total_sec,
                "working_set_mb": ws_mb,
                "notes": notes,
            }
        )


def call_llm(messages):
    payload = {
        "model": "qwen2.5-0.5b-instruct",
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": MAX_REPLY_TOKENS,
        "temperature": TEMPERATURE,
    }
    t_start = time.perf_counter()
    t_first_token = None
    t_first_sentence = None
    speak_emitted = False
    chunks = []
    tokens = None
    tps = None

    with requests.post(URL, json=payload, stream=True, timeout=120) as resp:
        resp.raise_for_status()
        for raw_line in resp.iter_lines(decode_unicode=True):
            if not raw_line or not raw_line.startswith("data: "):
                continue
            data_str = raw_line[6:].strip()
            if data_str == "[DONE]":
                break
            try:
                data = json.loads(data_str)
            except json.JSONDecodeError:
                continue

            choices = data.get("choices") or []
            if choices:
                content = (choices[0].get("delta") or {}).get("content")
                if content:
                    if t_first_token is None:
                        t_first_token = time.perf_counter()
                    chunks.append(content)
                    if not speak_emitted:
                        joined = "".join(chunks)
                        m_sent = re.search(r"^(.+?[\.!\?؟])(?:\s|$)", joined)
                        if m_sent:
                            t_first_sentence = time.perf_counter()
                            speak_emitted = True
                            print(f"[SPEAK: {m_sent.group(1).strip()}]")

            usage = data.get("usage")
            if usage and "completion_tokens" in usage:
                tokens = usage["completion_tokens"]

            timings = data.get("timings")
            if timings:
                if "predicted_n" in timings and tokens is None:
                    tokens = timings["predicted_n"]
                if "predicted_per_second" in timings:
                    tps = timings["predicted_per_second"]

    t_end = time.perf_counter()
    total_sec = t_end - t_start
    reply = "".join(chunks).strip()
    if tokens is None:
        tokens = max(1, len(reply.split()))
    if tps is None:
        gen_time = (t_end - t_first_token) if t_first_token and t_end > t_first_token else total_sec
        tps = tokens / gen_time if gen_time > 0 else 0.0

    ttft_str = f"{(t_first_token - t_start):.3f}" if t_first_token else "N/A"
    fs_str = f"{(t_first_sentence - t_start):.3f}" if t_first_sentence else "N/A"
    return reply, ttft_str, fs_str, str(tokens), f"{tps:.2f}", f"{total_sec:.3f}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch", nargs="*", help="Run a batch of questions and exit")
    args = parser.parse_args()

    cache = load_cache()
    history = []
    memory_summary = ""
    exchange_count = 0
    counts = {"code": 0, "cache": 0, "llm": 0}

    def process_input(user_text: str):
        nonlocal memory_summary, exchange_count, cache

        low = user_text.strip().lower()
        if low == "/memory":
            print(f"[memory] Summary: {memory_summary or '(empty)'} | Recent exchanges: {len(history)//2}")
            return
        if low == "/budget":
            msgs = build_messages("", history, memory_summary)
            est = estimate_tokens(msgs)
            print(f"[budget] Estimated prompt tokens: {est}/{MAX_PROMPT_TOKENS}, Max reply: {MAX_REPLY_TOKENS}")
            return
        if low == "/stats":
            ws_mb, cpu_s = get_llama_stats()
            total_req = sum(counts.values()) or 1
            print(
                f"[stats] WorkingSet: {ws_mb} MB | CPU_time: {cpu_s}s | "
                f"code: {counts['code']}/{total_req} ({counts['code']*100/total_req:.1f}%), "
                f"cache: {counts['cache']}/{total_req} ({counts['cache']*100/total_req:.1f}%), "
                f"llm: {counts['llm']}/{total_req} ({counts['llm']*100/total_req:.1f}%)"
            )
            if ws_mb > WORKING_SET_WARN_MB:
                print(f"[WARNING] WorkingSet {ws_mb} MB exceeded {WORKING_SET_WARN_MB} MB Pi 2GB budget!")
            return

        # Update memory summary on facts (and every 4 exchanges)
        new_sum = extract_memory_facts(user_text, memory_summary)
        if new_sum != memory_summary:
            memory_summary = new_sum

        t0 = time.perf_counter()
        code_reply = route_message(user_text)
        if code_reply is not None:
            dt = time.perf_counter() - t0
            counts["code"] += 1
            ws_mb, _ = get_llama_stats()
            print(f"[code] {code_reply}")
            if ws_mb > WORKING_SET_WARN_MB:
                print(f"[WARNING] WorkingSet {ws_mb} MB exceeded {WORKING_SET_WARN_MB} MB!")
            log_interaction(user_text, "code", code_reply, "N/A", "N/A", "0", "0.00", f"{dt:.4f}", ws_mb, "ok")
            history.extend([{"role": "user", "content": user_text}, {"role": "assistant", "content": code_reply}])
            history[:] = history[-4:]
            exchange_count += 1
            return

        # Check cache
        key = normalize_key(user_text)
        mem_dep = is_memory_dependent(user_text)
        if TEMPERATURE <= 0.5 and not mem_dep and key in cache:
            dt = time.perf_counter() - t0
            counts["cache"] += 1
            cached_reply = cache[key]
            ws_mb, _ = get_llama_stats()
            print(f"[cache] {cached_reply}")
            log_interaction(user_text, "cache", cached_reply, "N/A", "N/A", "0", "0.00", f"{dt:.4f}", ws_mb, "ok")
            history.extend([{"role": "user", "content": user_text}, {"role": "assistant", "content": cached_reply}])
            history[:] = history[-4:]
            exchange_count += 1
            return

        # Call LLM
        msgs = build_messages(user_text, history, memory_summary)
        try:
            reply, ttft, fs, tokens, tps, total_sec = call_llm(msgs)
            counts["llm"] += 1
            ws_mb, _ = get_llama_stats()
            print(f"[llm] {reply}")
            if ws_mb > WORKING_SET_WARN_MB:
                print(f"[WARNING] WorkingSet {ws_mb} MB exceeded {WORKING_SET_WARN_MB} MB!")
            log_interaction(user_text, "llm", reply, ttft, fs, tokens, tps, total_sec, ws_mb, "ok")
            if TEMPERATURE <= 0.5 and not mem_dep:
                cache[key] = reply
                save_cache(cache)
            history.extend([{"role": "user", "content": user_text}, {"role": "assistant", "content": reply}])
            history[:] = history[-4:]
            exchange_count += 1
        except Exception as exc:
            dt = time.perf_counter() - t0
            counts["llm"] += 1
            ws_mb, _ = get_llama_stats()
            print(f"[llm] ERROR: {exc}")
            log_interaction(user_text, "llm", "", "N/A", "N/A", "0", "0.00", f"{dt:.4f}", ws_mb, f"error: {exc}")

    if args.batch is not None:
        for q in args.batch:
            print(f"\n> {q}")
            process_input(q)
        print("\n--- Final Session Stats ---")
        process_input("/stats")
    else:
        print("BMO v4 ready! Type /memory, /budget, /stats, /face happy|sad|sleep, or 'exit'.")
        while True:
            try:
                user_text = input("\nYou: ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not user_text:
                continue
            if user_text.lower() in {"exit", "quit"}:
                break
            process_input(user_text)


if __name__ == "__main__":
    main()
