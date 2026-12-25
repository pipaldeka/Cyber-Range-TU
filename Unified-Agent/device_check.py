"""Read-only laptop preflight. Uses Python's standard library, never installs software."""
import argparse
import http.client
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from time import monotonic
from xml.etree import ElementTree

from ai.llm_analyzer import choose


def virsh(*args):
    if not shutil.which("virsh"):
        return None
    try:
        result = subprocess.run(
            ["virsh", "--readonly", "-c", "qemu:///system", *args],
            timeout=5, capture_output=True, text=True, stdin=subprocess.DEVNULL,
        )
        return result.stdout if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def private_definition(xml):
    """Check only the libvirt definition. Host routing/firewall still need inspection."""
    try:
        net = ElementTree.fromstring(xml)
    except (ElementTree.ParseError, TypeError):
        return False
    return (net.tag == "network" and net.findtext("name") == "novatech"
            and net.find("bridge") is not None and net.find("bridge").get("name") == "virbr-ntu"
            and all(net.find(tag) is None for tag in ("forward", "ip", "route", "virtualport")))


def kvm_ready():
    if platform.system() != "Linux":
        print("KVM needs a Linux host. The standalone portal can still run here.")
        return False
    access = os.access("/dev/kvm", os.R_OK | os.W_OK)
    print("KVM device access:", "read/write" if access else "missing or inaccessible")
    caps = virsh("domcapabilities", "--virttype", "kvm")
    print("System libvirt KVM capabilities:", "available" if caps else "unavailable")
    active = (virsh("net-list", "--name") or "").splitlines()
    valid = "novatech" in active and private_definition(virsh("net-dumpxml", "novatech"))
    print("Active NovaTech network definition:", "matches" if valid else "missing or unexpected")
    print("Check host firewall, addresses and guest NICs separately per lab-deploy.md.")
    return bool(access and caps and valid)


def local_models():
    connection = http.client.HTTPConnection("127.0.0.1", 11434, timeout=2)
    try:
        connection.request("GET", "/api/tags")
        response = connection.getresponse()
        if response.status != 200:
            return None
        models = json.loads(response.read(1024 * 1024))["models"]
        return [m["name"] for m in models if isinstance(m["name"], str)]
    except (OSError, ValueError, TypeError, KeyError, http.client.HTTPException):
        return None
    finally:
        connection.close()


def probe(model):
    os.environ["LAB_OLLAMA_MODEL"] = model
    start = monotonic()
    decision, engine = choose(
        {"mode": "defend", "audit_before_restore": True},
        {"review": "Add an identity review", "coach": "Give recovery guidance"}, "coach",
    )
    print(f"Decision: {decision} via {engine} in {monotonic() - start:.2f}s")
    return engine == f"Ollama · {model}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-kvm", action="store_true", help="Fail if KVM checks are incomplete")
    parser.add_argument("--probe-model", metavar="TAG", help="Test a listed Ollama tag with a synthetic observation")
    args = parser.parse_args()
    print("Host:", platform.system(), platform.machine(), "Python", platform.python_version())
    print("Free space on checkout drive:", shutil.disk_usage(Path(__file__).parent).free // 2**30, "GiB")
    print("Docker CLI:", "found" if shutil.which("docker") else "unavailable")
    kvm = kvm_ready()
    models = local_models()
    print("Ollama tags:", "unreachable" if models is None else ", ".join(models) or "none installed")
    if args.probe_model:
        if args.probe_model not in (models or []):
            print("No exact match for this model. Nothing was downloaded.")
            return 1
        if not probe(args.probe_model):
            print("Inference failed. If the model was cold, retry once it has loaded.")
            return 1
    return int(args.require_kvm and not kvm)


if __name__ == "__main__":
    sys.exit(main())
