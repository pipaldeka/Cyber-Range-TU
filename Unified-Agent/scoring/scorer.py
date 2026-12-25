"""Objective credit, calculated from verified transitions rather than log text."""


def score(state):
    milestones = ("audit", "restore", "renew", "verify") if state["mode"] == "defend" else (
        "request", "observe", "approve", "verify"
    )
    return 25 * sum(step in state["history"] for step in milestones)
