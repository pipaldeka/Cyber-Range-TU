"""Bounded decisions affecting only the current fictional employee in this lab."""
from ai.llm_analyzer import choose


def on_restore(state):
    audited = "audit" in state["history"]
    decision, engine = choose(
        {"mode": "defend", "audit_before_restore": audited},
        {"coach": "Give recovery guidance", "review": "Require an account review too"},
        "review" if audited else "coach",
    )
    state["engine"] = engine
    if decision == "review":
        state["suspended"] = True
        return "The share is back. A secondary identity hold now blocks Maya. Check her approval before reinstatement."
    return "File service restored. Check the audit trail and renew the finance grant before testing access."


def on_exception(state):
    attempts = state["history"].count("request")
    baseline = any(key in state["history"] for key in ("baseline", "handbook_read"))
    if attempts >= 2:
        # A repeated request always requires review, even if the model disagrees.
        decision, engine = "hold", "Adaptive rules"
    else:
        decision, engine = choose(
            {"mode": "challenge", "exception_count": attempts, "baseline_checked": baseline},
            {"restrict": "Keep ordinary files available", "hold": "Suspend Maya pending review"},
            "restrict" if baseline else "hold",
        )
    state["engine"] = engine
    state["finance"] = False
    if decision == "hold":
        state["suspended"] = True
        return "Maya’s account is suspended pending review. Both files are unavailable."
    return "Only the finance share is restricted. Ordinary work can continue."
