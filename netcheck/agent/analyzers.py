"""Turn measured evidence into a checkable core and code-owned interpretation."""
from . import chart_dialog as cd, investigation_state as inv


def analyze(bundle, preference, peak_time=None):
    """All numerical comparisons and implications are decided here, before generation."""
    m = bundle.values()
    v = {item.metric: item.display() for item in bundle.items}
    kind = bundle.scope
    if kind == "greeting":
        return [], dict(conclusion="Hi, I'm Theta. I can check your connection or explain a spike on a chart.")
    if kind == "definition":
        return [], dict(conclusion="Jitter is how much the delay varies from one reply to the next.",
                        impact="Even with a low average delay, uneven timing can make voices sound choppy.")
    required = {"simple_measurement": {"ping"}, "comparison": {"median", "usual"}}.get(kind, {"median", "peak"})
    if not required <= m.keys() or ("peak" in m and m["peak"] < m.get("median", 0)):
        return [], dict(conclusion="I don't have enough matching ping readings to answer that.",
                        next_checks="Check again once Theta has recorded more replies.")
    if kind == "simple_measurement":
        return [f"Your current internet ping is {v['ping']}."], {}
    if kind == "comparison":
        direction = "above" if m["median"] > m["usual"] else "below" if m["median"] < m["usual"] else "the same as"
        return [], dict(conclusion=f"Your median internet ping was {v['median']}.",
                        evidence=f"That's {direction} the usual reading of {v['usual']} for this time.")

    brief = preference == "concise"
    detail = preference == "detailed"
    follow = kind == "followup"
    peak = v["peak"] + (f" at {peak_time}" if peak_time else "")
    core = [f"Your median internet ping was {v['median']}.", f"Your internet ping peaked at {peak}."]
    spike = m["peak"] > max(2 * m["median"], m["median"] + 50)
    parts = {}
    facts = []
    if kind == "gaming":
        needs = cd._NEEDS["gaming"]
        concern = (m.get("loss", 0) > needs["loss"][0] or m.get("jitter", 0) > needs["jitter"][0]
                   or m["median"] > needs["ping"][0] or spike)
        parts["conclusion"] = ("For gaming, I'd watch for uneven response times." if concern
                               else "For gaming, the measured delay looks reasonable.")
    if not brief and kind != "chart_explain":
        if "jitter" in m:
            facts.append(f"Jitter was {v['jitter']}.")
        if "loss" in m:
            facts.append(f"Packet loss was {v['loss']}.")
    if (detail or follow) and "router" in m:
        facts.append(f"Median router ping was {v['router']} across the whole period.")
    if (detail or follow) and m.get("paired") and {"spike_ping", "spike_router"} <= m.keys():
        facts.append(f"During the spikes with paired readings ({v['paired']}), median router ping was "
                     f"{v['spike_router']} and median internet ping was {v['spike_ping']}.")
    if facts:
        parts["evidence"] = " ".join(facts)
    overlap = kind in ("diagnosis", "followup") and 0 < m.get("busy_spikes", 0) <= m.get("spikes", 0)
    if overlap:
        parts["possible_causes"] = (f"Heavy uploads coincided with {v['busy_spikes']} of {v['spikes']} "
                                    "ping spikes with upload readings. That is consistent with a busy connection.")
    if not brief and not follow:
        if kind == "gaming" and m.get("loss", 0) > needs["loss"][0]:
            parts["impact"] = "In a game, " + cd._IMPACT["loss"]["gaming"] + "."
        elif spike:
            parts["impact"] = ("You might notice that peak as a pause even when most replies feel quick."
                               if m["median"] <= 50 else "That peak could feel like a pause.")
        else:
            parts["impact"] = "The median describes a typical reply. The peak only tells you about the slowest one."
    if follow:
        parts["next_checks"] = ("Repeat the comparison with uploads paused to see whether the pattern changes."
                                if m.get("paired") else
                                "Compare router and internet ping at the same time during the next slowdown.")
    elif overlap:
        parts["next_checks"] = "Try pausing large uploads and see whether ping settles."
    elif kind == "gaming":
        parts["next_checks"] = "Compare ping during a match with ping when the connection is idle."
    elif kind == "diagnosis" or detail:
        parts["next_checks"] = "Compare router and internet ping at the same moment to see whether both paths slow down."
    if overlap and not follow:
        parts["confidence_note"] = "Timing alone cannot establish the cause."
    elif follow or kind == "diagnosis":
        parts["missing_evidence"] = "These readings alone can't identify the cause."
    return core, parts


def respond(bundle, req, narrator, slot, default="balanced", peak_time=None):
    """Only the measurement sentences can be reworded. Keep comparisons, advice and caveats together."""
    core, parts = analyze(bundle, inv.preference(req.question, default), peak_time)
    out = dict(source="measurements", sources=[])
    if core:
        plan = cd.Plan(bundle.scope, core, [], claims=cd.gather(core))
        plan.compose = cd.mode_for(plan) == "full"
        out = cd.reply(req, plan, narrator, slot)
    missing = not core and bundle.scope not in ("greeting", "definition") and "evidence" not in parts
    lead = [parts.pop("conclusion", ""), out.get("answer", ""), parts.pop("evidence", "")]
    paragraphs = [" ".join(s for s in lead if s), " ".join(parts.values())]
    text = "\n\n".join(s for s in paragraphs if s)
    if text.count("\n\n") > 1:
        text = text.replace("\n\n", " ", 1)
    out.update(answer=text, evidence_sources=[bundle.source],
               claim_ids=[item.metric for item in bundle.items if item.display() in text],
               missing=missing)
    return out
