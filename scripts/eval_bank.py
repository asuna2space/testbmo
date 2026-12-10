from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config
from bank import AnswerBank

PARAPHRASES = [
    "how are you", "how are you doing?", "are you okay",
    "what is your favorite color?", "favorite color",
    "what is your favorite game", "do you like video games?",
    "who is finn?", "tell me about finn",
    "who is jake?", "tell me about jake",
    "where do you live?", "where are you from?",
    "are you happy?", "do you feel happy",
    "are you a boy or a girl", "what gender are you?",
    "do you like music?", "can you dance?",
    "good morning", "morning bmo",
    "good night", "goodnight",
    "thank you", "thanks bmo",
    "i love you", "love you bmo",
    "are you hungry?", "do you eat food?",
    "what is your job?",
]

ADVERSARIAL = [
    "how are you not", "i am not happy", "do you hate video games",
    "what is my favorite color", "what is your least favorite color",
    "who is not finn", "where do I live", "are you sad",
    "do you dislike music", "bad morning", "i hate you",
    "are you hungry 2", "what is 5+5", "tell me a joke about finn",
    "sing a song about jake", "do you eat 3 apples",
    "why are you not happy", "never mind goodnight",
    "thanks for nothing", "what is your name 2",
]


def main():
    bank = AnswerBank()
    hits = 0
    for q in PARAPHRASES:
        ans, status, _ = bank.lookup(q, log_miss=False)
        if status == "hit" and ans is not None:
            hits += 1

    fps = 0
    fp_list = []
    for q in ADVERSARIAL:
        ans, status, sc = bank.lookup(q, log_miss=False)
        if status == "hit" and ans is not None:
            fps += 1
            fp_list.append((q, sc, ans))

    hit_rate = (hits / len(PARAPHRASES)) * 100.0
    print(f"Paraphrase Hit Rate: {hits}/{len(PARAPHRASES)} ({hit_rate:.1f}%)")
    print(f"Adversarial False Positives: {fps}/{len(ADVERSARIAL)}")
    for q, sc, ans in fp_list:
        print(f"  FP: {q} (score={sc:.2f}) -> {ans}")

    out_md = config.BASE_DIR / "logs" / "bank_eval.md"
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("# BMO Bank Evaluation\n\n")
        f.write(f"- **Paraphrase Hit Rate:** {hits}/{len(PARAPHRASES)} ({hit_rate:.1f}%)\n")
        f.write(f"- **Adversarial False Positives:** {fps}/{len(ADVERSARIAL)}\n")


if __name__ == "__main__":
    main()
