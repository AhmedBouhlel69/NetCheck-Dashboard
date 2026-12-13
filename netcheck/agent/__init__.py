"""NetCheck investigations: finding out why the connection failed, from NetCheck's own measurements.

Separate from the analyst (netcheck/analyst), which it never changes or depends on. Built in phases:

    label.py    phase 0: the evidence around each recorded incident, a suggested cause, and the cause you confirm.
                The confirmed labels are what later phases are scored against:  python -m netcheck.agent.label
    sim.py      simulated incidents with a known cause (no router needed), and a first narrator through Ollama:
                python -m netcheck.agent.sim [--narrate]
    evidence.py bounded, read-only history readers; causes.py rule-based hypotheses and confidence.
    engine.py   resumable investigations: python -m netcheck.agent.engine --incident ID
    eval.py     compare rules with reviewed labels and the simulator: python -m netcheck.agent.eval
    service.py  deduplicated background jobs and local API support; live.py has bounded read-only checks.
    llm.py      optional Ollama narrator; selected causes remain rule-based and model output is guarded.
    timeline.py gathers events, groups nearby incidents and finds repeated signatures.
    storage.py  keeps investigation JSON and incident links in SQLite for 90 days.
    complaint.py complaint packs for the provider, prepared, never sent: python -m netcheck.agent.complaint
    fixcheck.py evidence behind Optimize findings, and before/after each applied fix:
                python -m netcheck.agent.fixcheck [--finding ID | --selftest]
    planner.py  phase 6 experiment: the model picks which check to read next, scored against fixed orders
                (not used by the app): python -m netcheck.agent.planner --score --model MODEL
"""
