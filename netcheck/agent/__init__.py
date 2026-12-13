"""NetCheck investigations: finding out why the connection failed, from NetCheck's own measurements.

Separate from the analyst (netcheck/analyst), which it never changes or depends on. Built in phases:

    label.py    phase 0: the evidence around each recorded incident, a suggested cause, and the cause you confirm.
                The confirmed labels are what later phases are scored against:  python -m netcheck.agent.label
    sim.py      simulated incidents with a known cause (no router needed), and a first narrator through Ollama:
                python -m netcheck.agent.sim [--narrate]
"""
