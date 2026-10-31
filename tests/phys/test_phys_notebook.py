import json
import wave
from types import SimpleNamespace as NS

import pytest

from bw.phys import notebook as nb
from bw.spend import SpendLog
from bw.voice_claims import Turn

USAGE = {"input_tokens": 300, "output_tokens": 80, "input_tokens_details": {"cached_tokens": 0}}
TRANSCRIPT = "The string length is 50 centimetres. Ball diameter 4 centimetres. It has a mass of 60 grams."


def field(value=None, unit=None, quote=None):
    return {"value": value, "unit": unit, "quote": quote}


def reply(length=None, diameter=None, mass=None, notes="", confidence=0.9):
    return {"length": length or field(), "ball_diameter": diameter or field(), "mass": mass or field(),
            "notes": notes, "confidence": confidence}


GOOD = reply(field(50, "cm", "string length is 50 centimetres"), field(4, "cm", "Ball diameter 4 centimetres"),
             field(60, "g", "mass of 60 grams"))


class FakeClient:
    def __init__(self, payload):
        self.payload, self.calls = payload, []
        self.responses = NS(create=self._create)

    def _create(self, **kw):
        self.calls.append(kw)
        return NS(output_text=json.dumps(self.payload), usage=USAGE)


@pytest.fixture(autouse=True)
def _cache_in_tmp(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # bw.cache writes ./cache


def extract(client, spend, text=TRANSCRIPT, **kw):
    return nb.spoken_from_transcript(text, client=client, spend=SpendLog(spend), **kw)


def test_unit_conversion_in_code(tmp_path):
    s = extract(FakeClient(GOOD), tmp_path / "s.jsonl")
    assert s["length_m"] == pytest.approx(0.5) and s["ball_diameter_mm"] == pytest.approx(40) and s["mass_kg"] == pytest.approx(0.06)
    assert s["source"] == "llm" and s["confidence"] == 0.9
    assert s["source_quote_per_field"]["mass_kg"] == "mass of 60 grams"


def test_other_units(tmp_path):
    p = reply(field(0.45, "m", "string length is 50 centimetres"), field(38, "mm", "Ball diameter 4 centimetres"), field(0.05, "kg", "mass of 60 grams"))
    s = extract(FakeClient(p), tmp_path / "s.jsonl")
    assert (s["length_m"], s["ball_diameter_mm"], s["mass_kg"]) == (0.45, 38, 0.05)


def test_model_sees_only_the_transcript(tmp_path):
    c = FakeClient(GOOD)
    extract(c, tmp_path / "s.jsonl")
    kw = c.calls[0]
    content = kw["input"][0]["content"]
    assert [p["type"] for p in content] == ["input_text"] and TRANSCRIPT in content[0]["text"]
    assert kw["text"]["format"]["type"] == "json_schema" and "files" not in kw


@pytest.mark.parametrize("length,diameter,mass,gone", [
    (field(5, "m", "string length is 50 centimetres"), field(), field(), "length_m"),          # 5 m
    (field(0.01, "m", "string length is 50 centimetres"), field(), field(), "length_m"),       # 1 cm
    (field(), field(0.4, "mm", "Ball diameter 4 centimetres"), field(), "ball_diameter_mm"),   # 0.4 mm
    (field(), field(30, "cm", "Ball diameter 4 centimetres"), field(), "ball_diameter_mm"),    # 300 mm
    (field(), field(), field(60, "kg", "mass of 60 grams"), "mass_kg"),                        # 60 kg
    (field(), field(), field(0.5, "g", "mass of 60 grams"), "mass_kg"),                        # 0.5 g
])
def test_implausible_values_rejected(tmp_path, length, diameter, mass, gone):
    s = extract(FakeClient(reply(length, diameter, mass)), tmp_path / "s.jsonl")
    assert s[gone] is None and s["source_quote_per_field"][gone] is None
    assert any("implausible" in n for n in s["notes"])


def test_boundary_values_accepted(tmp_path):
    p = reply(field(3, "m", "string length is 50 centimetres"), field(5, "mm", "Ball diameter 4 centimetres"), field(5, "kg", "mass of 60 grams"))
    s = extract(FakeClient(p), tmp_path / "s.jsonl")
    assert (s["length_m"], s["ball_diameter_mm"], s["mass_kg"]) == (3, 5, 5)


def test_null_fields_and_unknown_unit(tmp_path):
    s = extract(FakeClient(reply(field(50, "furlongs", "string length is 50 centimetres"), field(), field(60, None, "mass of 60 grams"))), tmp_path / "s.jsonl")
    assert s["length_m"] is None and s["ball_diameter_mm"] is None and s["mass_kg"] is None
    assert sum("unit" in n for n in s["notes"]) == 2  # nothing said (diameter) is not a rejection


def test_quote_must_come_from_the_transcript(tmp_path):
    p = reply(field(50, "cm", "the pendulum is fifty centimetres long"))
    s = extract(FakeClient(p), tmp_path / "s.jsonl")
    assert s["length_m"] is None and any("quote" in n for n in s["notes"])


def test_empty_transcript_makes_no_call(tmp_path):
    c = FakeClient(GOOD)
    s = extract(c, tmp_path / "s.jsonl", text="   ")
    assert c.calls == [] and s["length_m"] is None and any("no speech" in n for n in s["notes"])


def test_cache_hit_on_rerun_and_spend_recorded_once(tmp_path):
    c = FakeClient(GOOD)
    spend = tmp_path / "s.jsonl"
    a = extract(c, spend, note="notebook runs/G1/spoken.json")
    b = extract(c, spend, note="notebook runs/G1/spoken.json")
    assert len(c.calls) == 1 and a == b
    recs = [json.loads(line) for line in spend.read_text().splitlines()]
    assert len(recs) == 1 and recs[0]["model"] == nb.MODEL and recs[0]["cost_usd"] > 0 and "runs/G1/spoken.json" in recs[0]["note"]


def test_spend_cap_checked_before_call(tmp_path):
    c = FakeClient(GOOD)
    with pytest.raises(Exception, match="cap"):
        nb.spoken_from_transcript(TRANSCRIPT, client=c, spend=SpendLog(tmp_path / "s.jsonl", cap_usd=0.0))
    assert c.calls == []


def test_unpriced_model_refused(tmp_path):
    with pytest.raises(ValueError, match="unpriced"):
        extract(FakeClient(GOOD), tmp_path / "s.jsonl", model="gpt-x")


# ---- regex mode ------------------------------------------------------------------------------------------------------

def test_regex_mode_needs_no_client():
    s = nb.spoken_from_transcript(TRANSCRIPT, no_llm=True)
    assert (s["length_m"], s["ball_diameter_mm"], s["mass_kg"]) == (pytest.approx(0.5), pytest.approx(40), pytest.approx(0.06))
    assert s["source"] == "regex" and s["confidence"] is None
    assert s["source_quote_per_field"]["length_m"] == "string length is 50 centimetres"


@pytest.mark.parametrize("text,key,want", [
    ("length 50 centimetres", "length_m", 0.5),
    ("the pendulum string is 0.75 metres", "length_m", 0.75),
    ("string length 500 millimeters", "length_m", 0.5),
    ("diameter 4 centimetres", "ball_diameter_mm", 40),
    ("ball diameter is 38 mm", "ball_diameter_mm", 38),
    ("mass 60 grams", "mass_kg", 0.06),
    ("the ball has a mass of 0.06 kilograms", "mass_kg", 0.06),
    ("mass 60 g", "mass_kg", 0.06),
])
def test_regex_phrasings(text, key, want):
    assert nb.spoken_from_transcript(text, no_llm=True)[key] == pytest.approx(want)


def test_regex_missing_and_implausible_are_null():
    s = nb.spoken_from_transcript("length 20 metres, diameter four centimetres", no_llm=True)
    assert s["length_m"] is None and s["ball_diameter_mm"] is None and s["mass_kg"] is None
    assert any("implausible" in n for n in s["notes"])


def test_regex_takes_last_when_corrected():
    s = nb.spoken_from_transcript("length 50 centimetres, no sorry, length 52 centimetres", no_llm=True)
    assert s["length_m"] == pytest.approx(0.52) and any("last" in n for n in s["notes"])


# ---- agreement -------------------------------------------------------------------------------------------------------

def test_agreement_per_field():
    spoken = {"length_m": 0.502, "ball_diameter_mm": 40.4, "mass_kg": 0.0605}
    typed = {"length_m": 0.5, "ball_diameter_mm": 40.0, "mass_kg": 0.06}
    a = nb.agreement(spoken, typed)
    assert a["length_m"]["abs_diff"] == pytest.approx(0.002) and a["length_m"]["pct_diff"] == pytest.approx(0.4)
    assert a["length_m"]["within_tol"] is False and a["length_m"]["tol"] == 0.001
    assert a["ball_diameter_mm"]["within_tol"] is True and a["ball_diameter_mm"]["abs_diff"] == pytest.approx(0.4)
    assert a["mass_kg"]["within_tol"] is True and a["mass_kg"]["pct_diff"] == pytest.approx(0.8333, rel=1e-3)


def test_agreement_exactly_at_tolerance_counts_within():
    a = nb.agreement({"length_m": 0.501, "ball_diameter_mm": 41.0, "mass_kg": 0.061}, {"length_m": 0.5, "ball_diameter_mm": 40.0, "mass_kg": 0.06})
    assert all(v["within_tol"] for v in a.values())


def test_agreement_with_missing_side_is_not_compared():
    a = nb.agreement({"length_m": None, "ball_diameter_mm": 40, "mass_kg": 0.06}, {"length_m": 0.5, "ball_diameter_mm": None, "mass_kg": 0.06})
    assert a["length_m"]["within_tol"] is None and "not said" in a["length_m"]["reason"]
    assert a["ball_diameter_mm"]["within_tol"] is None and "not typed" in a["ball_diameter_mm"]["reason"]
    assert a["mass_kg"]["within_tol"] is True


DATA = """# data
Site: latitude (0.1 deg) 40.7, elevation (m) 10. Ball: mass (g) 59, diameter (mm) 40. Card: 85.6 mm.

| id | system | pivot-to-ball-top length (m) | mass (kg) | fps | note |
|---|---|---|---|---|---|
| P1 | pendulum ~0.30 | 0.301 | | 30 | |
| G1 | glasses, head still | 0.5035 | 0.0605 | 30 | exploratory |
| G2 | glasses, moving | <<FILL>> | | | |
"""


def test_typed_values_from_data_file():
    assert nb.typed_values(DATA, "G1") == {"length_m": 0.5035, "ball_diameter_mm": 40.0, "mass_kg": 0.0605}


def test_typed_mass_falls_back_to_site_grams_and_unfilled_length_is_none():
    assert nb.typed_values(DATA, "P1")["mass_kg"] == pytest.approx(0.059)
    assert nb.typed_values(DATA, "G2")["length_m"] is None


def test_typed_unknown_row():
    with pytest.raises(SystemExit, match="G9"):
        nb.typed_values(DATA, "G9")


# ---- CLI -------------------------------------------------------------------------------------------------------------

def _wav(path, secs=1):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000 * secs)
    return path


@pytest.fixture
def cli(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "G1.mp4").write_bytes(b"x")
    seen = {}
    monkeypatch.setattr(nb, "extract_audio", lambda v: _wav(raw / "audio.wav"))
    turns = [Turn(1, "The string length is 50 centimetres.", 1.0, 3.0), Turn(2, "Ball diameter 4 centimetres.", 4.0, 6.0),
             Turn(3, "It has a mass of 60 grams.", 7.0, 9.0)]

    def fake_transcribe(http, wav, *, keywords=None, spend, pack=None):
        seen["wav"], seen["keywords"] = wav, keywords
        return turns
    monkeypatch.setattr(nb, "transcribe", fake_transcribe)
    monkeypatch.setattr(nb, "make_client", lambda: FakeClient(GOOD))
    (tmp_path / "phys-data.md").write_text(DATA)
    return NS(tmp=tmp_path, raw=raw / "G1.mp4", seen=seen)


def test_cli_no_llm_writes_spoken_json_with_agreement(cli, capsys):
    out = cli.tmp / "runs" / "G1" / "spoken.json"
    nb.main([str(cli.raw), "--out", str(out), "--typed-row", "G1", "--data", str(cli.tmp / "phys-data.md"), "--no-llm",
             "--spend-log", str(cli.tmp / "s.jsonl")])
    d = json.loads(out.read_text())
    assert d["source"] == "regex" and d["length_m"] == pytest.approx(0.5) and d["typed_row"] == "G1"
    assert d["agreement"]["length_m"]["abs_diff"] == pytest.approx(0.0035)
    assert d["agreement"]["mass_kg"]["within_tol"] is True
    assert "mass of 60 grams" in d["transcript"]
    assert "string" in cli.seen["keywords"] and "pendulum" in cli.seen["keywords"] and len(cli.seen["keywords"]) == 11
    assert cli.seen["wav"] == out.parent / "audio.wav" and not (cli.raw.parent / "audio.wav").exists()  # audio sits with the run, not in raw/
    assert "speech" in capsys.readouterr().out.lower()


def test_cli_llm_path_and_no_agreement_without_typed_row(cli):
    out = cli.tmp / "runs" / "G1" / "spoken.json"
    nb.main([str(cli.raw), "--out", str(out), "--spend-log", str(cli.tmp / "s.jsonl")])
    d = json.loads(out.read_text())
    assert d["source"] == "llm" and d["model"] == nb.MODEL and "agreement" not in d
    assert d["ball_diameter_mm"] == pytest.approx(40)
