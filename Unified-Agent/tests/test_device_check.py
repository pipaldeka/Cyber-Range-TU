from pathlib import Path
from unittest.mock import Mock

import device_check as checks


def test_switch_definition():
    xml = (Path(checks.__file__).parent / "infra/novatech.xml").read_text()
    assert checks.private_definition(xml)
    for element in ("<forward mode='nat'/>", "<ip address='192.0.2.1'/>", "<route/>"):
        assert not checks.private_definition(xml.replace("</network>", element + "</network>"))
    assert not checks.private_definition(None)


def test_model_fallback_does_not_pass(monkeypatch):
    monkeypatch.setenv("LAB_OLLAMA_MODEL", "")
    monkeypatch.setattr(checks, "choose", lambda *_: ("coach", "Rules (model fallback)"))
    assert not checks.probe("demo")
    monkeypatch.setattr(checks, "choose", lambda *_: ("review", "Ollama · demo"))
    assert checks.probe("demo")


def test_no_unrequested_generation(monkeypatch):
    probe = Mock()
    monkeypatch.setattr(checks, "probe", probe)
    monkeypatch.setattr(checks, "local_models", lambda: ["installed"])
    monkeypatch.setattr(checks, "kvm_ready", lambda: False)
    for args, code in [([], 0), (["--require-kvm"], 1), (["--probe-model", "unknown"], 1)]:
        monkeypatch.setattr(checks.sys, "argv", ["device_check.py", *args])
        assert checks.main() == code
    probe.assert_not_called()
