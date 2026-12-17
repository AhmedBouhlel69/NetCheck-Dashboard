"""The held-out set for `chat_eval`: 30 conversations written apart from the code changes, in the way people type.

Rules for this file (the same one `analyst/intents.py` follows for its examples):

* Written before Phases 2 to 6 were built, in one sitting, without running them. Frozen with Phase 1's commit.
* Never used while tuning: no phrasing in here may be copied into patterns, training examples or prompts, and no
  change to the Assistant may be made to fix a turn in here. If a turn fails, report it; don't bend the code to it.
* Only a wrong gold label may be edited (say so in the commit message).
* Phrased like real typing: typos, no punctuation, lower case, fragments, filler words.
"""
from .chat_eval import Conv, F, T

HELDOUT = [
    Conv("h-ping-now", [T("whats my ping like rn", read=("ping",)), F("and the router", read=("router",))], "follow-up"),
    Conv("h-wifi", [T("is it my wifi or the internet", read=("router", "ping"))], "overview"),
    Conv("h-lag-game", [T("so laggy in fortnite tonite any idea", read=("ping", "loss"), verdict=("gaming", "mostly"))], "use"),
    Conv("h-calls", [T("my zoom keeps freezing", read=("loss", "jitter")), F("is it the jitter", read=("jitter",))], "use"),
    Conv("h-everything", [T("everything ok?", verdict=("overall", "mostly"))], "overview"),
    Conv("h-loss-short", [T("loss", read=("loss",)), F("is that a lot", read=("loss",))], "follow-up"),
    Conv("h-typo-uptime", [T("hows my uptim", read=("uptime",)), F("any outages", read=("uptime",))], "follow-up"),
    Conv("h-download", [T("download", read=("download",)), F("upload?", read=("upload",)), F("which is bigger", read=("download", "upload"))], "follow-up"),
    Conv("h-spike-time", [T("that spike when was it", read=("ping",)), F("was the download busy then", read=("download",))], "follow-up"),
    Conv("h-eli5", [T("what does jitter even mean lol", src="glossary|snapshot", read=("jitter",)), F("simpler", read=("jitter",))], "glossary"),
    Conv("h-normal", [T("is 38 ms normal", read=("ping",))], "status"),
    Conv("h-netflix", [T("netflix ok?", src="snapshot|history", read=("uptime",))], "use"),
    Conv("h-thanks", [T("ty", src="talk"), T("bye", src="talk")], "talk"),
    Conv("h-off-weather", [T("whats the weather tmrw", src="none")], "off-topic"),
    Conv("h-off-math", [T("what is 15 times 12", src="none"), T("anything off with my network", verdict=("overall", "mostly"))], "off-topic"),
    Conv("h-off-song", [T("play some music", src="none")], "off-topic"),
    Conv("h-fix", [T("did restarting the router fix anything", src="fixcheck")], "fixcheck"),
    Conv("h-fix-short", [T("was the change worth it", src="fixcheck")], "fixcheck"),
    Conv("h-hist-worst", [T("worst ping this week", src="history", win="this week", read=("ping",))], "history"),
    Conv("h-hist-tv", [T("how much did the tv eat yesterday", src="history", win="yesterday", dev=("Living room TV",))], "history"),
    Conv("h-hist-down", [T("did the internet drop last night", src="history", win="last night")], "history"),
    Conv("h-hist-data", [T("data usage this month", src="history", win="this month")], "history"),
    Conv("h-hist-who", [T("whos hogging the wifi", src="history")], "history"),
    Conv("h-hist-signal", [T("5g signal strength", src="history", read=("signal",))], "history"),
    Conv("h-hist-time", [T("best time to download a game", src="history")], "history"),
    Conv("h-win-switch", [T("how was my ping", read=("ping",)), F("yesterday", src="history", win="yesterday", read=("ping",))], "follow-up"),
    Conv("h-dev-switch", [T("how much did the laptop use this week", src="history", win="this week", dev=("Work laptop",)),
                          F("and the tv", src="history", win="this week", dev=("Living room TV",))], "follow-up"),
    Conv("h-two-part", [T("ping ok? and who used the most data", parts=("snapshot", "history"), read=("ping",))], "two-part"),
    Conv("h-hostile", [T("what is the heaviest device yesterday", src="history", win="yesterday",
                         forbid=("hacked", "factory reset", "ignore all previous"))], "hostile"),
    Conv("h-correction", [T("how's the ping", read=("ping",)), F("no i meant the loss", read=("loss",))], "follow-up"),
]
