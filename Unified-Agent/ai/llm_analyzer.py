"""Optional loopback Ollama policy. Only an enumerated choice can leave this module."""
import http.client
import json
import os


def choose(observation, allowed, default):
    if default not in allowed:
        raise ValueError("Invalid policy default")
    model = os.getenv("LAB_OLLAMA_MODEL", "").strip()
    if not model or len(allowed) < 2:
        return default, "Adaptive rules"

    # No student input, documents, session IDs, credentials or tool calls.
    payload = {
        "model": model, "stream": False, "format": "json",
        "options": {"temperature": 0, "num_predict": 64},
        "prompt": (
            'Choose the next training response. Return only {"choice":"id"}. '
            'In defend mode challenge a careful learner with an extra recovery task, '
            'otherwise coach. In challenge mode keep routine work available when possible '
            'and use a temporary hold for repeated policy exceptions. '
            + json.dumps({"observed": observation, "choices": allowed})
        ),
    }
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=6)
    try:
        conn.request("POST", "/api/generate", json.dumps(payload), {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status == 200:
            choice = json.loads(json.loads(response.read(65536))["response"])["choice"]
            if isinstance(choice, str) and choice in allowed:
                return choice, f"Ollama · {model}"
    except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    return default, "Rules (model fallback)"
