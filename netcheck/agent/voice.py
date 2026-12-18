"""Code's own voice: the openers, links and small-talk replies shown when Qwen isn't (or its wording was rejected).

People with Ollama off only ever see this text, and everyone sees it when Qwen's wording fails a check, so it sets the
floor for every answer. It never states anything: an opener or a link carries no number, time, rating, reading, cause,
advice or verdict. The facts stay in the planner's own sentences, so every variant makes exactly the claims the plan
makes (`chart_dialog.voiced` checks that by reading the variant back with the claim reader and falls back to the plain
points if it differs even slightly).

A variant is picked by a hash of the question and the previous answer: the same turn always gets the same wording
(tests and replays are repeatable), and two turns in a row never get the same one.
"""
from __future__ import annotations

import re
import zlib

from .investigation_state import fingerprint

# One list of openers per answer shape. {act} is the activity the question named, when it named one.
OPENERS = {
    "overview": ["Here's the big picture.", "Looking across everything you picked.", "Here's what the charts say overall.",
                 "Here's a short summary."],
    "problems": ["Here's what I found.", "I went through the readings.", "Let me walk you through it.",
                 "Here's what caught my eye."],
    "use": ["For {act}, here's how it looks.", "On {act}, here's how this connection looks.",
            "Here's how this connection holds up for {act}.", "Looking at {act} specifically."],
    "use_any": ["Here's how it looks for that.", "Let me weigh that up.", "Here's what matters for that.",
                "Looking at that specifically."],
    "status": ["Here's that reading.", "Here's what the chart shows.", "Sure, here it is.", "Taking a look at it."],
    "why": ["Here's what the readings say.", "Let me see what the readings show.", "Here's what I can tell.",
            "Looking at what was recorded."],
    "when": ["Here's what was recorded.", "Looking at the timing.", "Here's when, as far as the charts show.",
             "Let me find that."],
    "compare": ["Here's how they line up.", "Putting them side by side.", "Here's the comparison.",
                "Comparing the two."],
    "more": ["Taking a closer look.", "Sure, going a little deeper.", "Here's the rest of it.", "Happy to add detail."],
    "other": ["Here's the other one.", "Moving to the next reading.", "Sure, the other reading.", "Here's another one."],
    "simplify": ["In plain words.", "Let me put that simply.", "Simply put.", "Here's the simple version."],
    "advice": ["Here's where I'd begin.", "Here's what I'd start with.", "Let me point you somewhere useful.",
               "Here's where to begin."],
}
LINKS = ["Also,", "And", "On top of that,", "Plus,"]

THANKS = ["You're welcome! Ask me anything else about these readings.", "Any time. I'm here if you want to look at anything else.",
          "Glad to help. Ask about any reading in this snapshot.", "No problem! Want to look at anything else here?"]
HELLO = ["Hi! Ask me how your connection looks, or about any reading in this snapshot.",
         "Hello! I can walk you through these charts. What would you like to know?",
         "Hey there! Ask me whether your connection looks right, or about any reading here.",
         "Hi, nice to see you. Ask about anything in these charts."]
BYE = ["Bye! I'll be here whenever you want to check on your connection.", "See you! Come back any time to look at your network.",
       "Take care. Ask me again whenever something feels slow.", "Bye for now. Your readings will be here when you are back."]
CHATTER = ["Anything else you'd like to know about these readings?", "What else would you like to look at in these charts?",
           "Ask me about any reading here and I'll explain it.", "Happy to keep going. What would you like to know?"]

# Off-topic questions: a short, friendly reply about what Theta can help with, and three questions to tap.
OFF_TOPIC = ["That one's outside what I can help with: I only know your network. I can tell you how your connection is doing, "
             "who used the most data, or whether it's good enough for gaming.",
             "I can't help with that, I only know about your network. Ask me how it's doing, who is using the data, "
             "or whether it suits video calls.",
             "That's not something I can look up. What I do know is your connection: how it's doing, your devices and your data."]
OFF_TOPIC_BUTTONS = [("How's my connection?", "Is my connection ok?"), ("Who used the most data?", "Which device used the most data yesterday?"),
                     ("Good for gaming?", "Is it good enough for online gaming?")]

# A link goes in front of a sentence only when its first word can be lower-cased safely.
LOWERABLE = {"your", "the", "some", "packet", "this", "there", "these", "it", "a", "no", "nothing", "that", "most"}

# What to offer after an answer, by what was just answered. Each question is one the patterns understand (tested).
FOLLOW_UPS = {
    "overview": [("What should I do?", "What should I do?"), ("Good for gaming?", "Is it good enough for online gaming?"),
                 ("Explain it simply", "Explain it simply")],
    "problems": [("What should I do?", "What should I do?"), ("Is it serious?", "Should I be worried?"),
                 ("Explain it simply", "Explain it simply")],
    "status": [("Is that good?", "Is that good?"), ("Tell me more", "Tell me more"), ("The other one", "What about the other one?")],
    "why": [("What should I do?", "What should I do?"), ("Tell me more", "Tell me more")],
    "when": [("What should I do?", "What should I do?"), ("Is it serious?", "Should I be worried?")],
    "compare": [("What should I do?", "What should I do?"), ("Explain it simply", "Explain it simply")],
    "more": [("Explain it simply", "Explain it simply"), ("The other one", "What about the other one?")],
    "other": [("Tell me more", "Tell me more"), ("Is my connection OK?", "Is my connection ok?")],
    "simplify": [("Is my connection OK?", "Is my connection ok?"), ("What should I do?", "What should I do?")],
    "advice": [("Good for gaming?", "Is it good enough for online gaming?"), ("Is my connection OK?", "Is my connection ok?")],
    "period": [("Anything unusual?", "Anything weird?"), ("Is my connection OK?", "Is my connection ok?")],
    "smalltalk": [("Is my connection OK?", "Is my connection ok?"), ("Anything unusual?", "Anything weird?")],
    "help": [("Is my connection OK?", "Is my connection ok?"), ("Good for gaming?", "Is it good enough for online gaming?")],
}
USE_FOLLOW_UPS = {"gaming": ("Good for gaming?", "Is it good enough for online gaming?"),
                  "calls": ("Good for video calls?", "Can I do video calls on this?"),
                  "streaming": ("Good for streaming?", "Will netflix buffer tonight?"),
                  "work": ("Good for working from home?", "Is it good enough for working from home?")}


def _key(*parts):
    return zlib.crc32("|".join(str(p) for p in parts).encode("utf-8"))


def _norm(text):
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").lower()))


def rotation(options, *key):
    """The options in the order to try them: a hash of the turn picks the first, the rest follow in a ring."""
    start = _key(*key) % len(options)
    return options[start:] + options[:start]


def said(text, previous):
    """Whether the previous answer said this sentence. The conversation keeps only fingerprints of what it said (never the
    text), so a sentence counts as said when its own fingerprint is among them; plain text is compared too."""
    previous = previous or ""
    return bool(_norm(text)) and (_norm(text) in _norm(previous) or fingerprint(text) in previous.split())


def pick(options, previous, *key):
    """One option for this turn: the hash's choice, or the next one when it was what the previous answer said."""
    ring = rotation(options, *key)
    return next((o for o in ring if not said(o, previous)), ring[0])


def shape(intent, act=""):
    if intent == "use":
        return "use" if act else "use_any"
    return intent if intent in OPENERS else ""


def candidates(intent, question, previous, points, act=""):
    """Every (opener, links) this turn may use, the preferred one first. Links are for the 2nd, 3rd... point."""
    name = shape(intent, act)
    if not name or not points:
        return []
    openers = [o.format(act=act) for o in rotation(OPENERS[name], intent, question, previous)]
    openers.sort(key=lambda o: said(o, previous))    # a different opener from the last answer's, when there is one
    out = []
    for n, opener in enumerate(openers):
        links = rotation(LINKS, "links", intent, question, previous, n)
        out.append((opener, links[:max(0, len(points) - 1)]))
    return out


def assemble(opener, links, points):
    """The opener, then each point, with a link in front of the second, third... where its first word can take one."""
    parts = [opener] if opener else []
    for i, point in enumerate(points):
        link = " ".join(links[i - 1].split()) if 0 < i <= len(links) else ""
        first, _, rest = point.partition(" ")
        if link and rest and first.lower() in LOWERABLE:
            point = f"{link} {first.lower()} {rest}"
        parts.append(point)
    return " ".join(parts)
