from types import SimpleNamespace as NS

from bw.speak import sentence, template

Z = {"left thumb": "contaminated", "right wrist": "unverifiable", "left palm": "clean"}


def test_template_names_hits_and_unknowns():
    t = template(Z)
    assert "left thumb" in t and "right wrist" in t and "clean" not in t.lower()


def test_llm_sentence_dropping_a_zone_falls_back(tmp_path):
    from bw.spend import SpendLog
    usage = {"input_tokens": 10, "output_tokens": 10, "input_tokens_details": {"cached_tokens": 0}}
    client = NS(responses=NS(create=lambda **kw: NS(output_text="Your hands look clean.", usage=usage)))
    assert sentence(Z, client, SpendLog(tmp_path / "s.jsonl")) == template(Z)


def test_speak_plays_the_verdict(tmp_path, monkeypatch):
    import json
    import bw.speak as sp
    (tmp_path / "prediction.json").write_text(json.dumps({"zones": Z}))
    calls = []
    monkeypatch.setattr(sp.shutil, "which", lambda _: "/usr/bin/say")
    monkeypatch.setattr(sp.subprocess, "run", lambda cmd, **kw: calls.append((cmd, kw)))
    sp.speak(tmp_path)
    assert calls[-1] == (["afplay", str(tmp_path / "verdict.m4a")], {"check": False})
