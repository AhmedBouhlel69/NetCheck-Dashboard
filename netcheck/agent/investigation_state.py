"""Keep conversational references and phrase fingerprints, never raw transcripts."""
import hashlib
import re


def preference(question, default="balanced"):
    if re.search(r"\b(short|briefly|brief|concise|quick answer)\b", question, re.I):
        return "concise"
    if re.search(r"\b(detail\w*|in depth|thorough\w*|elaborate)\b", question, re.I):
        return "detailed"
    return default


def fingerprint(text):
    normalized = " ".join(re.findall(r"[a-z0-9]+", text.lower()))
    return hashlib.blake2s(normalized.encode(), digest_size=8).hexdigest()


def memory(text):
    if not text:
        return ""
    fragments = re.split(r"(?<=[.!?])\s+", text)
    return " ".join(fingerprint(f) for f in [text, *fragments[:20]])


def topics(question):
    from .chart_dialog import topics_in
    return " ".join(sorted(topics_in(question)))


def describe(state, question=""):
    ctx = state.analyst_ctx or {}
    window = ctx.get("window") or {}
    topic = str(ctx.get("intent") or "")
    block = {"topic": topic if re.fullmatch("[a-z_]{1,24}", topic) else "", "preference": preference(question, state.preference),
             "metrics": state.focus[:3], "explained": state.explained[-6:]}
    if isinstance(window, dict) and isinstance(window.get("end"), (int, float)) and 0 <= window["end"] < 1e11:
        block["timestamp"] = int(window["end"])
    if state.devices:
        from .masking import guarded
        block["devices"] = [label for mac in state.devices[:3]
                            if re.fullmatch(r"Device [A-Z]{1,2}", label := guarded(str(mac)))]
    return block


def snapshot(req):
    return {"metrics": [i for t in req.history[-2:] for i in t.sources][:3],
            "topic": req.history[-1].intent if req.history else "",
            "preference": preference(req.question)}
