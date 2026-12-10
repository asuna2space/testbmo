import re
import router as base_router


def route_message(text: str, state: dict) -> tuple[str | None, str | None]:
    """
    Route message through code rules before LLM.
    Returns (reply_text, action) where action is one of:
    None, 'stop', 'vol_up', 'vol_down', 'sleep'.
    """
    low = re.sub(r"[^\w\s\u0600-\u06FF]", "", text.strip().lower()).strip()

    if low in {"stop", "be quiet", "shut up", "quiet", "اسكت", "توقف", "قف"}:
        return "Okay, BMO will be quiet!", "stop"

    if low in {"louder", "volume up", "ارفع الصوت", "اعلى"}:
        return "Turning volume up!", "vol_up"

    if low in {"quieter", "volume down", "softer", "اخفض الصوت", "اقل"}:
        return "Turning volume down!", "vol_down"

    if low in {"go to sleep", "sleep", "نام", "تصبح على خير"}:
        return "Goodnight! BMO is going to sleep...", "sleep"

    if low in {"what can you do", "help", "ماذا تستطيع ان تفعل"}:
        return "I am BMO! I can chat, tell time, set timers, do math, and play games!", None

    reply = base_router.route_message(text, state)
    return reply, None
