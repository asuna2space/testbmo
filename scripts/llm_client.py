import json
import re
import threading
import time
from urllib.parse import urlparse
import requests

SYSTEM_PROMPT = (
    "You are BMO, a small cheerful living game console from Adventure Time. "
    'Your name is BMO. Never use any other name. Always refer to yourself as "BMO". '
    "Reply in 1-2 short sentences."
)

FEW_SHOT = [
    {"role": "user", "content": "what is your name"},
    {"role": "assistant", "content": "I am BMO! Do you want to play a game?"},
    {"role": "user", "content": "hello"},
    {"role": "assistant", "content": "Hello friend! BMO is happy to see you!"},
    {"role": "user", "content": "who are you"},
    {"role": "assistant", "content": "I am BMO, your little game console buddy!"},
]


def validate_local_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.hostname not in ("127.0.0.1", "localhost"):
        raise ValueError(f"Refusing non-local server URL: {url}")
    return url.rstrip("/")


def build_messages(user_text: str, history: list, state: dict, max_prompt_tokens: int = 600) -> list[dict]:
    known = f"User's name is {state['name']}." if state.get("name") else "(none)"
    sys_msg = {"role": "system", "content": f"{SYSTEM_PROMPT}\nKnown about user: {known}"}
    trimmed = list(history[-4:])  # last 2 exchanges

    def _est(msgs):
        return sum(len(m.get("content", "")) for m in msgs) // 4

    msgs = [sys_msg] + FEW_SHOT + trimmed + [{"role": "user", "content": user_text}]
    while _est(msgs) > max_prompt_tokens and trimmed:
        trimmed.pop(0)
        msgs = [sys_msg] + FEW_SHOT + trimmed + [{"role": "user", "content": user_text}]
    return msgs


def split_sentences_incremental(buf: str) -> tuple[list[str], str]:
    sentences = []
    while True:
        m = re.search(r"(.+?[\.!\?؟])(?:\s+|$)", buf, re.S)
        if not m:
            break
        sentences.append(m.group(1).strip())
        buf = buf[m.end():]
    return sentences, buf


def stream_llm(
    server_url: str,
    messages: list[dict],
    max_tokens: int = 60,
    temperature: float = 0.5,
    on_first_token=None,
    on_token=None,
    on_sentence=None,
    cancel_event: threading.Event | None = None,
) -> dict:
    base_url = validate_local_url(server_url)
    url = f"{base_url}/v1/chat/completions"
    payload = {
        "model": "qwen2.5-0.5b-instruct",
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": max_tokens,
        "temperature": temperature,
    }

    t_start = time.perf_counter()
    t_first = None
    chunks = []
    buf = ""
    tokens = None
    server_tps = None
    interrupted = False
    resp = None

    try:
        resp = requests.post(url, json=payload, stream=True, timeout=60)
        resp.raise_for_status()
        resp.encoding = "utf-8"

        for raw_line in resp.iter_lines(decode_unicode=True):
            if cancel_event and cancel_event.is_set():
                interrupted = True
                break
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
            content = (choices[0].get("delta") or {}).get("content") if choices else None
            if content:
                if t_first is None:
                    t_first = time.perf_counter()
                    if on_first_token:
                        on_first_token()
                chunks.append(content)
                if on_token:
                    on_token(content)
                buf += content
                sents, buf = split_sentences_incremental(buf)
                for s in sents:
                    if on_sentence:
                        on_sentence(s)

            usage = data.get("usage")
            if usage and "completion_tokens" in usage:
                tokens = usage["completion_tokens"]
            timings = data.get("timings") or {}
            if "predicted_per_second" in timings:
                server_tps = timings["predicted_per_second"]
            if tokens is None and "predicted_n" in timings:
                tokens = timings["predicted_n"]
    except KeyboardInterrupt:
        interrupted = True
    finally:
        if resp is not None:
            resp.close()

    if buf.strip() and not interrupted and on_sentence:
        on_sentence(buf.strip())

    t_end = time.perf_counter()
    reply = "".join(chunks).strip()
    if tokens is None:
        tokens = max(1, len(reply.split())) if reply else 0

    return {
        "reply": reply,
        "ttft": (t_first - t_start) if t_first else None,
        "total": t_end - t_start,
        "tokens": tokens,
        "server_tps": server_tps,
        "interrupted": interrupted,
    }
