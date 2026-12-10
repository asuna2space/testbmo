"""BMO router: answers easy requests in plain code so the 0.5B model is only
used for free chat. Works on Windows and Linux (no OS-specific calls).

route_message(text, state) -> str | None
  * returns a ready reply when code can handle the message
  * returns None when the message should go to the LLM
  * `state` is a dict that persists across messages (holds "user_name")
"""
import ast
import datetime
import operator
import random
import re
import threading

GREETINGS = [
    "Hello friend! BMO is happy to see you!",
    "Hi there! Ready to play a game with BMO?",
    "Yay, hello! BMO's batteries are full and ready!",
    "Greetings, human! BMO missed you!",
    "Hey! BMO is online and feeling super cheerful!",
]
THANKS = [
    "You're welcome! BMO loves to help!",
    "Anytime, friend! Beep boop!",
]
BYES = [
    "Bye bye! BMO will be here when you come back!",
    "See you soon, friend! BMO will take a nap now.",
]
FACES = {
    "happy": "  [ ^ ◡ ^ ]  BMO is happy!",
    "sad": "  [ ; ︵ ; ]  BMO is sad...",
    "sleep": "  [ - _ - ] zzz  BMO is sleeping...",
}

# ---- limits (protect a 2GB Pi from silly input) ---------------------------
MAX_EXPR_CHARS = 60
MAX_POW_EXPONENT = 64       # 9**9**9 would otherwise freeze the device
MAX_ABS_VALUE = 10 ** 15    # reject absurdly large intermediate results
MAX_TIMERS = 5
MAX_TIMER_SECONDS = 24 * 3600

_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _check_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("not a plain number")
    if abs(value) > MAX_ABS_VALUE:
        raise ValueError("number too big")
    return value


def _safe_eval_node(node):
    if isinstance(node, ast.Expression):
        return _safe_eval_node(node.body)
    if isinstance(node, ast.Constant):
        return _check_number(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left = _safe_eval_node(node.left)
        right = _safe_eval_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_POW_EXPONENT:
            raise ValueError("exponent too big")
        return _check_number(_OPS[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _check_number(_UNARY_OPS[type(node.op)](_safe_eval_node(node.operand)))
    raise ValueError("unsupported expression")


def safe_math_eval(expr):
    expr = expr.strip()
    if len(expr) > MAX_EXPR_CHARS:
        raise ValueError("expression too long")
    return _safe_eval_node(ast.parse(expr, mode="eval"))


# ---- timers -----------------------------------------------------------------
def _default_timer_done(seconds, label):
    print("\n[TIMER] BMO: Beep boop! Your %s timer is up!" % label)


# Replace this later (e.g. with a TTS call) without touching the router.
timer_callback = _default_timer_done
_active_timers = []

_UNIT = r"(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours)"
_TIMER_A = re.compile(r"\btimer\s+(?:for\s+)?(\d+)\s*" + _UNIT + r"?\b")
_TIMER_B = re.compile(r"\b(\d+)\s*" + _UNIT + r"\s+timer\b")


def _start_timer(low):
    m = _TIMER_A.search(low) or _TIMER_B.search(low)
    if not m:
        return None
    value = int(m.group(1))
    unit = (m.group(2) or "m")[0]
    mult, word = {"s": (1, "second"), "m": (60, "minute"), "h": (3600, "hour")}[unit]
    seconds = value * mult
    if value <= 0 or seconds > MAX_TIMER_SECONDS:
        return "BMO can only do timers from 1 second up to 24 hours!"
    _active_timers[:] = [t for t in _active_timers if t.is_alive()]
    if len(_active_timers) >= MAX_TIMERS:
        return "BMO is already watching %d timers. Please wait for one to finish!" % MAX_TIMERS
    label = "%d-%s" % (value, word)
    t = threading.Timer(seconds, lambda: timer_callback(seconds, label))
    t.daemon = True
    t.start()
    _active_timers.append(t)
    return "BMO started a %s timer!" % label


# ---- name memory --------------------------------------------------------------
_NAME_WORD = r"([A-Za-z\u0600-\u06FF][A-Za-z\u0600-\u06FF'\-]{0,19})"
_NAME_SET = re.compile(
    r"(?:\bmy name is|\bcall me|\bi am called|\bi'?m called|اسمي)\s+" + _NAME_WORD, re.IGNORECASE
)
_NAME_STOP = {"not", "a", "the", "what", "unknown", "nothing", "none", "bmo"}
_NAME_ASK = {
    "whats my name", "what is my name", "do you know my name",
    "do you remember my name", "who am i",
    "شنو اسمي", "ما اسمي", "ما هو اسمي", "واش اسمي", "اسمي ايه",
}

# ---- simple phrase sets ---------------------------------------------------------
_GREET = {"hello", "hi", "hey", "مرحبا", "سلام", "اهلا", "أهلا", "السلام عليكم", "اهلين"}
_THANKS = {"thanks", "thank you", "thx", "شكرا", "شكرا لك", "بارك الله فيك"}
_BYE = {"bye", "goodbye", "see you", "good night", "مع السلامة", "بسلامة", "تصبح على خير"}
_IDENTITY = {
    "who are you", "what is your name", "whats your name", "what are you",
    "من انت", "من أنت", "ما اسمك", "شكون نتا", "شكون انت",
}
_TIME_EN = re.compile(
    r"\b(?:what time is it|current time|time now|whats the time|what is the time|"
    r"date today|what is the date|whats the date|what day is it|todays date)\b"
)
_TIME_AR = ("كم الساعة", "شحال الساعة", "قداش الساعة", "الساعة كام", "التاريخ اليوم")

_MATH = re.compile(r"^(?:what\s+is\s+|what'?s\s+|calculate\s+)?([0-9\.\s\+\-\*\/\%\(\)]+)\??$")


def _norm(text):
    """lowercase, drop punctuation (keeps Arabic letters), collapse spaces."""
    low = re.sub(r"[^\w\s]", "", text.lower())
    return re.sub(r"\s+", " ", low).strip()


def route_message(text, state=None):
    if state is None:
        state = {}
    cleaned = text.strip()
    low = cleaned.lower()
    norm = _norm(cleaned)

    # 1. /face
    if low.startswith("/face"):
        m = re.match(r"^/face\s+(happy|sad|sleep)\b", low)
        return FACES[m.group(1)] if m else "Use: /face happy | sad | sleep"

    # 2. timers
    if "timer" in low:
        reply = _start_timer(low)
        if reply:
            return reply

    # 3. user's name (set / ask) -- done in code because a 0.5B model confuses it with its own
    m = _NAME_SET.search(cleaned)
    if m and m.group(1).lower() not in _NAME_STOP:
        name = m.group(1)
        name = name[:1].upper() + name[1:] if name.isascii() else name
        state["user_name"] = name
        return "Nice to meet you, %s! BMO is happy!" % name
    if norm in _NAME_ASK:
        name = state.get("user_name")
        if name:
            return "Your name is %s!" % name
        return "BMO does not know your name yet! What is it?"

    # 4. time / date
    if _TIME_EN.search(norm) or any(k in cleaned for k in _TIME_AR):
        now = datetime.datetime.now()
        return "BMO's clock says it is %s on %s!" % (now.strftime("%H:%M"), now.strftime("%Y-%m-%d"))

    # 5. math
    mm = _MATH.match(low)
    if mm and re.search(r"\d", mm.group(1)) and re.search(r"[\+\-\*\/\%]", mm.group(1)):
        expr = mm.group(1).strip()
        try:
            res = safe_math_eval(expr)
            if isinstance(res, float):
                res = int(res) if res.is_integer() else round(res, 6)
            return "BMO calculated: %s = %s!" % (expr, res)
        except ZeroDivisionError:
            return "BMO cannot divide by zero! That would break the universe!"
        except (ValueError, SyntaxError, RecursionError, OverflowError):
            return None  # let the LLM say something friendly

    # 6. greetings / thanks / bye / identity
    if norm in _GREET:
        return random.choice(GREETINGS)
    if norm in _THANKS:
        return random.choice(THANKS)
    if norm in _BYE:
        return random.choice(BYES)
    if norm in _IDENTITY:
        return "I am BMO, your little living game console buddy from Adventure Time!"

    return None
