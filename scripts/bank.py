from difflib import SequenceMatcher
import json
from pathlib import Path
import re

from config import BASE_DIR

NEGATIONS = {"no", "not", "never", "dont", "don't", "cant", "can't", "wont", "won't", "isnt", "isn't", "arent", "aren't"}
OPPOSITE_PAIRS = [
    ({"like", "love", "enjoy"}, {"hate", "dislike"}),
    ({"happy", "good", "great"}, {"sad", "bad", "angry"}),
    ({"yes", "true", "can"}, {"no", "false", "cannot"}),
    ({"open", "start", "on"}, {"close", "stop", "off"}),
]


def normalize(text: str) -> str:
    low = text.lower().strip()
    low = re.sub(r"[^\w\s']", " ", low)
    return re.sub(r"\s+", " ", low).strip()


def _tokens(text: str) -> set[str]:
    return set(normalize(text).split())


def _numbers(text: str) -> list[str]:
    return re.findall(r"\d+", text)


def _passes_guards(q_in: str, q_ref: str) -> bool:
    t_in, t_ref = _tokens(q_in), _tokens(q_ref)

    # 1. Number guard
    if _numbers(q_in) != _numbers(q_ref):
        return False

    # 2. Negation guard
    if bool(t_in & NEGATIONS) != bool(t_ref & NEGATIONS):
        return False

    # 3. Pronoun guard (my vs your)
    if ("my" in t_in and "your" in t_ref and "your" not in t_in) or (
        "your" in t_in and "my" in t_ref and "my" not in t_in
    ):
        return False

    # 4. Opposite-verb/adjective guard
    for pos, neg in OPPOSITE_PAIRS:
        if (t_in & pos and t_ref & neg) or (t_in & neg and t_ref & pos):
            return False

    return True


def _similarity(a: str, b: str) -> float:
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    seq = SequenceMatcher(None, na, nb).ratio()
    ta, tb = set(na.split()), set(nb.split())
    jacc = len(ta & tb) / len(ta | tb) if (ta | tb) else 0.0
    return 0.5 * seq + 0.5 * jacc


class AnswerBank:
    def __init__(self, bank_path: Path | None = None, hit_thresh: float = 0.88, near_thresh: float = 0.70):
        self.bank_path = bank_path or (BASE_DIR / "data" / "bmo_bank.json")
        self.hit_thresh = hit_thresh
        self.near_thresh = near_thresh
        self.entries: list[dict] = []
        self.misses_log = BASE_DIR / "logs" / "bank_misses.jsonl"
        if self.bank_path.exists():
            with open(self.bank_path, "r", encoding="utf-8") as f:
                self.entries = json.load(f)

    def lookup(self, query: str, log_miss: bool = True) -> tuple[str | None, str, float]:
        """Returns (answer_or_None, status 'hit'|'near'|'miss', best_score)."""
        best_score = 0.0
        best_answer = None

        for entry in self.entries:
            for q_ref in entry.get("questions", []):
                if not _passes_guards(query, q_ref):
                    continue
                sc = _similarity(query, q_ref)
                if sc > best_score:
                    best_score = sc
                    best_answer = entry["answer"]

        if best_score >= self.hit_thresh and best_answer is not None:
            return best_answer, "hit", best_score

        status = "near" if best_score >= self.near_thresh else "miss"
        if log_miss:
            self.misses_log.parent.mkdir(parents=True, exist_ok=True)
            with open(self.misses_log, "a", encoding="utf-8") as f:
                f.write(json.dumps({"query": query, "status": status, "score": round(best_score, 3)}, ensure_ascii=False) + "\n")
        return None, status, best_score
