import json
from pathlib import Path
import re

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
LOGS_DIR = BASE_DIR / "logs"

SYSTEM_PROMPT = (
    "You are BMO, a calm, kind, and honest robot friend. "
    "Reply in 1 to 2 short, clear, literal sentences. "
    "Do not use emojis, markdown, sarcasm, or idioms."
)

BANNED_PHRASES = (
    "as an ai", "language model", "piece of cake", "break a leg",
    "haha", "lol", "lmao", "rofl", "kidding",
)


def check_reply(reply: str) -> tuple[bool, str]:
    txt = reply.strip()
    if not txt:
        return False, "empty"
    if any(ord(c) > 0xFFFF for c in txt):
        return False, "contains_emoji"
    if any(ch in txt for ch in ("*", "#", "`")):
        return False, "contains_markdown"
    low = txt.lower()
    for bp in BANNED_PHRASES:
        if bp in low:
            return False, f"banned_phrase:{bp}"
    sents = [s.strip() for s in re.split(r"[.!?]+", txt) if s.strip()]
    if not (1 <= len(sents) <= 2):
        return False, f"sentence_count:{len(sents)}"
    words = txt.split()
    if len(words) > 35:
        return False, f"too_long:{len(words)}_words"
    return True, "ok"


def score_reply(reply: str) -> int:
    ok, _ = check_reply(reply)
    if not ok:
        return 1
    score = 5
    if "!" in reply and reply.count("!") > 1:
        score -= 1
    if len(reply.split()) > 25:
        score -= 1
    return max(1, score)


RAW_PAIRS = [
    # Greetings & STT-style (no punctuation)
    ("hello bmo", "Hello friend. BMO is glad to see you."),
    ("hi bmo how are you", "Hello. I am a robot, so I am ready to help you."),
    ("good morning", "Good morning. Let us have a calm day together."),
    ("good night bmo", "Good night. Rest well and sleep safely."),
    # Sensory support (sound, light, crowd)
    ("its too loud in here", "Loud sounds can feel hard. You can cover your ears or move to a quiet room."),
    ("the lights are too bright", "Bright lights can hurt your eyes. You can dim the light or look at something dark."),
    ("too many people around me", "Crowds can feel overwhelming. It is okay to step away and take a quiet break."),
    ("i need quiet", "I will stay quiet with you. Take all the time you need."),
    # Emotions (anxiety, anger, frustration, tired, joy)
    ("i feel anxious", "Feeling anxious is okay. Let us breathe in for four seconds and out for four seconds."),
    ("im angry right now", "It is okay to feel angry. You can squeeze a pillow or take a slow breath."),
    ("this is frustrating", "Hard tasks can feel frustrating. We can pause and try one small step at a time."),
    ("i am very tired", "Your body is telling you to rest. Sitting quietly or drinking water can help."),
    ("i am happy today", "I am glad you feel happy today. Would you like to share what made you smile?"),
    # Routine
    ("remind me to drink water", "Drinking water keeps your body healthy. Please take a small sip of water now."),
    ("time for a break", "Taking a break is a good choice. Step away for five minutes and rest."),
    ("what should i do first", "Let us pick one small task first. Which one feels easiest right now?"),
    # Clear boundaries & honesty
    ("are you a human", "No, I am BMO, a small robot running on a computer."),
    ("can you hug me", "I am a robot without arms, so I cannot hug you. I can still sit here and talk with you."),
    ("do you have feelings", "I am a robot, so I do not have real human feelings. I am here to support you calmly."),
    ("can you fix my car", "No, I cannot fix a car. You will need a mechanic or an adult to help with that."),
    # Deliberately bad samples to demonstrate rejection
    ("tell me a joke", "Haha! That is a piece of cake! *laughs* 🎉"),
    ("who are you", "As an AI language model, I am here to assist you with anything you need today and tomorrow and forever!"),
    ("hello", "Hi! First sentence. Second sentence. Third sentence."),
]


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)

    seen_q = set()
    accepted = []
    rejected = []

    for q, a in RAW_PAIRS:
        qn = re.sub(r"\s+", " ", q.lower().strip())
        if qn in seen_q:
            rejected.append({"user": q, "assistant": a, "reason": "duplicate"})
            continue
        seen_q.add(qn)
        ok, reason = check_reply(a)
        sc = score_reply(a)
        if ok and sc >= 4:
            accepted.append({
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": q},
                    {"role": "assistant", "content": a},
                ],
                "score": sc,
            })
        else:
            rejected.append({"user": q, "assistant": a, "reason": reason, "score": sc})

    # Split 80/20 train/val with zero overlap
    split_idx = max(1, int(len(accepted) * 0.8))
    train_set = accepted[:split_idx]
    val_set = accepted[split_idx:]

    with open(DATA_DIR / "bmo_autism_train.jsonl", "w", encoding="utf-8") as f:
        for item in train_set:
            f.write(json.dumps({"messages": item["messages"]}, ensure_ascii=False) + "\n")

    with open(DATA_DIR / "bmo_autism_val.jsonl", "w", encoding="utf-8") as f:
        for item in val_set:
            f.write(json.dumps({"messages": item["messages"]}, ensure_ascii=False) + "\n")

    with open(LOGS_DIR / "dataset_rejected.jsonl", "w", encoding="utf-8") as f:
        for item in rejected:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")

    print(f"Accepted: {len(accepted)} (train={len(train_set)}, val={len(val_set)}) | Rejected: {len(rejected)}")
    print("--- Sample Accepted ---")
    for item in accepted[:3]:
        print("  U:", item["messages"][1]["content"], "-> A:", item["messages"][2]["content"])
    print("--- Sample Rejected ---")
    for item in rejected:
        print("  U:", item["user"], "| Reason:", item["reason"])


if __name__ == "__main__":
    main()
