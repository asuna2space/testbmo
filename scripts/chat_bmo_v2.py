import argparse
import csv
import json
import os
import time
import requests

URL = "http://127.0.0.1:8080/v1/chat/completions"
SYSTEM_PROMPT = (
    'You are BMO, a small cheerful living game console from Adventure Time. '
    'Your name is BMO. Never use any other name. Always refer to yourself as "BMO". '
    'Reply in 1-2 short sentences.'
)
FEW_SHOT = [
    {"role": "user", "content": "what is your name"},
    {"role": "assistant", "content": "I am BMO! Do you want to play a game?"},
    {"role": "user", "content": "hello"},
    {"role": "assistant", "content": "Hello friend! BMO is happy to see you!"},
    {"role": "user", "content": "who are you"},
    {"role": "assistant", "content": "I am BMO, your little game console buddy!"},
]
QUESTIONS = [
    "hello",
    "what is your name",
    "tell me a joke",
    "what is 2+2",
    "sing a short song",
    "who are you",
    "are you a robot",
]


def ask_question(question: str):
    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + FEW_SHOT + [
        {"role": "user", "content": question}
    ]
    payload = {
        "model": "qwen2.5-0.5b-instruct",
        "messages": messages,
        "stream": True,
        "stream_options": {"include_usage": True},
        "max_tokens": 80,
        "temperature": 0.5,
    }

    t_start = time.perf_counter()
    t_first_token = None
    chunks = []
    tokens = None
    tps = None
    notes = []

    try:
        with requests.post(URL, json=payload, stream=True, timeout=120) as resp:
            resp.raise_for_status()
            for raw_line in resp.iter_lines(decode_unicode=True):
                if not raw_line:
                    continue
                if raw_line.startswith("data: "):
                    data_str = raw_line[6:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        data = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue

                    choices = data.get("choices") or []
                    if choices:
                        delta = choices[0].get("delta") or {}
                        content = delta.get("content")
                        if content:
                            if t_first_token is None:
                                t_first_token = time.perf_counter()
                            chunks.append(content)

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
        total_seconds = t_end - t_start
        first_token_seconds = (t_first_token - t_start) if t_first_token is not None else None
        response_text = "".join(chunks).strip().replace("\r\n", " ").replace("\n", " ")

        if tokens is None:
            tokens = max(1, len(response_text.split()))
            notes.append("approx_tokens")
        if tps is None:
            gen_time = (t_end - t_first_token) if t_first_token is not None and t_end > t_first_token else total_seconds
            tps = tokens / gen_time if gen_time > 0 else 0.0

        return {
            "question": question,
            "response": response_text,
            "first_token_seconds": f"{first_token_seconds:.3f}" if first_token_seconds is not None else "N/A",
            "tokens": str(tokens),
            "tokens_per_second": f"{tps:.2f}",
            "total_seconds": f"{total_seconds:.3f}",
            "notes": ";".join(notes) if notes else "ok",
        }
    except Exception as exc:
        t_end = time.perf_counter()
        return {
            "question": question,
            "response": "",
            "first_token_seconds": "N/A",
            "tokens": "0",
            "tokens_per_second": "0.00",
            "total_seconds": f"{(t_end - t_start):.3f}",
            "notes": f"error: {exc}",
        }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--round", default="affinity_4_cores", help="Test round label")
    parser.add_argument("--csv", default=r"D:\BMO_TEST\logs\bench_v2.csv", help="Output CSV path")
    parser.add_argument("--working-set-mb", default="N/A", help="WorkingSet MB")
    args = parser.parse_args()

    fieldnames = [
        "round",
        "question",
        "response",
        "first_token_seconds",
        "tokens",
        "tokens_per_second",
        "total_seconds",
        "working_set_mb",
        "name_bmo_correct",
        "notes",
    ]

    with open(args.csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

        for q in QUESTIONS:
            res = ask_question(q)
            row = {
                "round": args.round,
                "question": res["question"],
                "response": res["response"],
                "first_token_seconds": res["first_token_seconds"],
                "tokens": res["tokens"],
                "tokens_per_second": res["tokens_per_second"],
                "total_seconds": res["total_seconds"],
                "working_set_mb": args.working_set_mb,
                "name_bmo_correct": "PENDING",
                "notes": res["notes"],
            }
            writer.writerow(row)
            print(f"Q: {q}")
            print(f"A: {res['response']}")
            print(f"  TTFT: {res['first_token_seconds']}s | Tokens: {res['tokens']} | Speed: {res['tokens_per_second']} tok/s | Total: {res['total_seconds']}s | {res['notes']}")


if __name__ == "__main__":
    main()
