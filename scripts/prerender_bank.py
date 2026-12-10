import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config
import tts
import router

STATIC_ROUTER_PHRASES = [
    "Okay, BMO will be quiet!",
    "Turning volume up!",
    "Turning volume down!",
    "Goodnight! BMO is going to sleep...",
    "I am BMO! I can chat, tell time, set timers, do math, and play games!",
    "I am BMO, your little living game console buddy from Adventure Time!",
]


def main():
    cfg = config.load_config()
    t_engine = tts.PiperTTS(cfg)
    bank_path = config.BASE_DIR / "data" / "bmo_bank.json"

    phrases = list(router.GREETINGS) + STATIC_ROUTER_PHRASES
    if bank_path.exists():
        with open(bank_path, "r", encoding="utf-8") as f:
            for entry in json.load(f):
                phrases.append(entry["answer"])

    rendered = 0
    for p in phrases:
        w, rtf = t_engine.synth(p)
        if w and w.exists():
            rendered += 1
    print(f"Pre-rendered {rendered}/{len(phrases)} phrases into {t_engine.cache_dir}")


if __name__ == "__main__":
    main()
