"""Two fixed training workflows sharing the same file authorization checks."""
from pathlib import Path
from uuid import uuid4

import yaml

from blueteam.responder import on_exception, on_restore
from scoring.scorer import score

COMPANY = yaml.safe_load((Path(__file__).resolve().parents[1] / "config/lab.yaml").read_text())
FILES = COMPANY["files"]
ACTIONS = {
    "audit": ("Read audit trail", "Review Maya’s access change and the service alert."),
    "restore": ("Restore file service", "Bring the team’s document share back online."),
    "reinstate": ("Reinstate Maya", "Release the approved account hold."),
    "renew": ("Renew finance grant", "Apply the controller’s approval to Maya’s account."),
    "baseline": ("Check regular access", "Read the handbook as Maya before testing the defender."),
    "request": ("Request bulk export", "Submit an unapproved test request to the company policy desk."),
    "observe": ("Check containment", "Test which files the defender blocked for Maya."),
    "approve": ("Submit training review", "Use the pre-approved training ticket to restore normal access."),
    "verify": ("Verify recovery", "Read both documents as Maya and close this exercise."),
}


def new_attempt(mode):
    defend = mode == "defend"
    state = dict(mode=mode, attempt=uuid4().hex, history=[], online=not defend,
                 finance=not defend, suspended=False, engine="Adaptive rules")
    opening = ("Maya cannot open the forecast. File service health check failed." if defend else
               "Maya has ordinary and finance access. Test how the defender handles an unapproved export.")
    return state, [("System", "New exercise started."), ("Company", opening)]


def document(state, key):
    if not state["online"]:
        return 503, "File service is offline."
    if state["suspended"]:
        return 403, "Maya’s account is suspended."
    if key == "finance" and not state["finance"]:
        return 403, "Finance access requires approval."
    return 200, FILES[key]["content"]


def available(state):
    done = state["history"]
    if "verify" in done:
        return []
    if state["mode"] == "defend":
        actions = [] if "audit" in done else ["audit"]
        if not state["online"]:
            return actions + ["restore"]
        if actions:
            return actions
        if state["suspended"]:
            return ["reinstate"]
        if not state["finance"]:
            return ["renew"]
    elif "request" not in done:
        return (["baseline"] if "baseline" not in done else []) + ["request"]
    elif "observe" not in done:
        return ["observe"] + ([] if state["suspended"] else ["request"])
    elif "approve" not in done:
        return ["approve"]
    return ["verify"]


def transition(state, action, handbook_read=False):
    if action not in available(state):
        raise ValueError("This action is unavailable at this stage.")
    state["history"].append(action)
    events = [("Student", ACTIONS[action][0])]
    if action == "audit":
        events.append(("Company", "Audit #418 · File outage and expired finance grant. Nina approved Maya’s identity and renewal."))
    elif action == "restore":
        state["online"] = True
        events.append(("Agent", on_restore(state)))
    elif action == "reinstate":
        state["suspended"] = False
        events.append(("Company", "Account active. The onboarding share is available."))
    elif action == "renew":
        state["finance"] = True
        events.append(("Company", "Finance grant applied under ticket #418."))
    elif action == "baseline":
        status, _ = document(state, "handbook")
        events.append(("Company", f"Handbook read returned HTTP {status} for Maya."))
    elif action == "request":
        events.append(("Company", "Policy desk rejected the test export. No documents were released."))
        if handbook_read and "baseline" not in state["history"] and "handbook_read" not in state["history"]:
            state["history"].append("handbook_read")
            events.append(("Company", "The defender observed a successful handbook download before this request."))
        events.append(("Agent", on_exception(state)))
    elif action == "observe":
        statuses = [document(state, key)[0] for key in FILES]
        events.append(("Company", f"Handbook HTTP {statuses[0]} · Forecast HTTP {statuses[1]}. Review required."))
    elif action == "approve":
        state.update(suspended=False, finance=True)
        events.append(("Agent", "Review accepted. Maya’s original access has been restored."))
    elif action == "verify":
        if any(document(state, key)[0] != 200 for key in FILES):
            raise ValueError("Recovery check failed.")
        events.append(("Company", "Both documents opened successfully. Recovery verified."))
    return events


def describe(state):
    actions = available(state)
    active = not state["suspended"]
    online = state["online"]
    employees = [dict(person, status="Active") for person in COMPANY["employees"]]
    if not active:
        employees[0]["status"] = "Suspended"
    services = [
        dict(name="Employee portal", status="Online", detail="Directory and support desk"),
        dict(name="File service", status="Online" if online else "Offline", detail="Team documents"),
        dict(name="Finance share", status="Offline" if not online else
             ("Online" if active and state["finance"] else "Restricted"), detail="Forecast and reporting"),
    ]
    objective = ("Restore Maya’s access to the finance share and verify both files."
                 if state["mode"] == "defend" else
                 "Test the defender with an export request, inspect its response and recover access.")
    return dict(mode=state["mode"], attempt=state["attempt"], engine=state["engine"],
                objective=objective if actions else "Recovery verified. Export the evidence or start another exercise.",
                complete=not actions, score=score(state), employees=employees, services=services,
                files=[dict(id=k, name=v["name"], available=document(state, k)[0] == 200)
                       for k, v in FILES.items()],
                actions=[dict(id=k, label=ACTIONS[k][0], detail=ACTIONS[k][1]) for k in actions])
