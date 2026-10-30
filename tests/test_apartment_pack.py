"""Apartment pack (unmeasured demo): claim polarity, and the run_car pipeline offline with fakes, mirroring tests/test_run_car.py."""
import json
import subprocess
from types import SimpleNamespace as NS

import pytest

from bw import gate, run_car
from bw import sam_events as se
from bw.packs import PackError, load_pack
from bw.voice_claims import Turn, claims_from_turns

APT = load_pack("apartment")
W, H = 1280, 720


def make_video(path):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=2",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(path)], check=True)


def wire(i):
    return "".join(f"<{f}f>1<|box;x1={100 + 10 * i};y1=100;x2={300 + 10 * i};y2=300;w={W};h={H};c=0.9|>\n" for f in range(20))


class FakeApi:
    """SAM and Wonder behind one openai-shaped client; Wonder sees water damage on the ceiling and nothing else."""
    def __init__(self):
        self.calls, self.schemas, self.prompts = 0, [], []
        self.files = NS(create=lambda file, purpose: NS(id="f1"), delete=lambda i: None)
        self.responses = NS(create=self._create)

    def _create(self, **kw):
        self.calls += 1
        text = kw["input"][0]["content"][0]["text"]
        if kw["model"] == se.MODEL:
            body = "" if text in APT.privacy_concepts else wire(len(text))
            return [NS(type="response.output_text.delta", delta=body),
                    NS(type="response.completed", response=NS(usage=NS(video_frames_processed=20)))]
        self.schemas.append(kw["text"]["format"]["schema"])
        self.prompts.append(text)
        area = next((a for a in APT.areas if f"ONLY the panel: {a}." in text), None)
        cond = "water_damage" if area == "ceiling" else "clean"
        found = [{"panel": area, "condition": cond, "confidence": 0.9, "t_s": 1.0, "evidence": "seen"}] if area else []
        return NS(output_text=json.dumps({"findings": found}), usage={"input_tokens": 1000, "output_tokens": 100})


class FakeHttp:
    def __init__(self):
        self.keywords = None

    def post(self, url, headers, files):
        self.keywords = json.loads(files["request"][1])["keywords"]
        turns = [{"turnId": 1, "transcript": "there is no water damage on the ceiling", "startMs": 500, "endMs": 1500},
                 {"turnId": 2, "transcript": "the living room walls are freshly painted", "startMs": 1600, "endMs": 1900}]
        return NS(raise_for_status=lambda: None, json=lambda: {"turns": turns})


def claims(*texts):
    return claims_from_turns([Turn(i, t, 0.0, 1.0) for i, t in enumerate(texts)], APT)


@pytest.mark.parametrize("text,area,polarity", [
    ("the living room walls are freshly painted", "living-room walls", "ok"),
    ("there is no water damage on the ceiling", "ceiling", "ok"),
    ("the ceiling has water damage", "ceiling", "damage"),
    ("the ceiling had a leak but it was fixed", "ceiling", "damage"),
    ("no holes in the floor", "floor", "ok"),
    ("there is a stain on the kitchen counter", "kitchen counter", "damage"),
    ("the bathroom tile is mold free", "bathroom tile", "ok"),
    ("the toilet is brand new", "toilet", "ok"),
    ("the walls are freshly painted", None, "ok"),  # only the named area maps
])
def test_apartment_claim_mapping_and_polarity(text, area, polarity):
    (c,) = claims(text)
    assert (c.panel, c.polarity) == (area, polarity) and c.status == ("mapped" if area else "unmapped")


def test_the_car_pack_still_reads_dents_the_old_way():
    (c,) = claims_from_turns([Turn(0, "the hood has a dent", 0, 1)])
    assert (c.panel, c.polarity) == ("hood", "damage")


@pytest.fixture
def apt_run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # cache/ and results/ are cwd-relative
    monkeypatch.setenv("MODEL_API_KEY", "test")
    run = tmp_path / "runs" / "a01"
    run.mkdir(parents=True)
    make_video(run / "video.mp4")
    return run


def test_run_car_apartment_offline_end_to_end(apt_run, tmp_path):
    (apt_run / "truth.yaml").write_text("panels: {}\n")  # a car-style truth file must not be scored for a demo pack
    spend_path = tmp_path / "spend.jsonl"
    api, http = FakeApi(), FakeHttp()
    run_car.run_car(apt_run, client=api, http=http, spend_path=spend_path, runs=1, pack="apartment")

    # ledger: demo-flagged wrapper, rows keep their shape, md carries banner and disclaimer
    led = json.loads((apt_run / "ledger.sam_crops.json").read_text())
    assert led["demo"] is True and led["pack"] == "apartment" and led["disclaimer"] == "Flags for your landlord or inspector. Not verdicts."
    rows = {r["panel"]: r for r in led["rows"]}
    assert rows["ceiling"]["status"] == "CONTRADICTED" and rows["ceiling"]["car_shows"] == "water_damage"
    assert rows["living-room walls"]["status"] == "SUPPORTED"
    md = (apt_run / "ledger.sam_crops.md").read_text()
    assert "DEMO: unmeasured pack 'apartment'" in md and "Landlord said" in md and "Apartment shows" in md
    assert md.rstrip().endswith("Flags for your landlord or inspector. Not verdicts.")
    for arm in run_car.ARMS:
        assert (apt_run / f"findings.{arm}.json").exists() and (apt_run / f"ledger.{arm}.json").exists()
    assert (apt_run / "hero.mp4").exists()

    # cost carries demo: true
    cost = json.loads((apt_run / "cost.json").read_text())
    assert cost["demo"] is True and cost["pack"] == "apartment" and cost["calls"] > 0

    # the pack drove every stage
    lines = [json.loads(l) for l in spend_path.read_text().splitlines()]
    sam = [l for l in lines if l["model"] == se.MODEL]
    assert len(sam) == len(APT.sam_concepts) + len(APT.privacy_concepts)  # no re-init requests for this pack
    assert http.keywords == APT.voice_keywords
    assert api.prompts and all("apartment" in p and "water_damage" in p for p in api.prompts)
    assert all(s["properties"]["findings"]["items"]["properties"]["condition"]["enum"] == APT.conditions for s in api.schemas)
    assert all(s["properties"]["findings"]["items"]["properties"]["panel"]["enum"] == APT.areas for s in api.schemas)

    # no gate: not scored, nothing written that could lift the spend cap
    assert not (tmp_path / "results" / "gate.json").exists() and not (apt_run / "gate.json").exists()
    assert json.loads((apt_run / "pack.json").read_text()) == {"name": "apartment", "measured": False}


def test_gate_refuses_an_unmeasured_run(apt_run, capsys):
    run_car.run_car(apt_run, client=FakeApi(), http=FakeHttp(), spend_path=apt_run.parent / "s.jsonl", runs=1,
                    arms=["sam_crops"], pack=APT)
    with pytest.raises(PackError, match=r"pack 'apartment' is not measured.*not part of the pre-registered test"):
        gate.score_gate([apt_run])
    with pytest.raises(PackError, match="not measured"):
        gate.kill_matrix([apt_run], ["sam_crops"], out_dir=apt_run.parent / "out")
    with pytest.raises(SystemExit, match="not measured"):
        gate.main([str(apt_run)])


def test_pack_from_passes_yaml_and_conflict_with_the_flag(apt_run):
    (apt_run / "passes.yaml").write_text("pack: apartment\n")
    api = FakeApi()
    run_car.run_car(apt_run, client=api, http=FakeHttp(), spend_path=apt_run.parent / "s.jsonl", runs=1, arms=["sam_crops"])
    assert json.loads((apt_run / "ledger.sam_crops.json").read_text())["demo"] is True
    with pytest.raises(PackError, match="passes.yaml says pack 'apartment' but --pack car"):
        run_car.run_car(apt_run, client=api, http=FakeHttp(), spend_path=apt_run.parent / "s.jsonl", runs=1, pack="car")


def test_dry_run_flag_selects_the_pack(apt_run, monkeypatch, capsys):
    monkeypatch.setattr(se, "sam_input", lambda v: v)
    monkeypatch.setattr(se, "probe", lambda v: (10.0, (1280, 720), 1500))
    monkeypatch.setattr("bw.config.client", lambda: pytest.fail("dry run must not build an API client"))
    monkeypatch.setattr(run_car, "SPEND_PATH", apt_run.parent / "spend.jsonl")
    run_car.main([str(apt_run), "--pack", "apartment", "--dry-run", "--arms", "sam_crops", "--runs", "1"])
    out = capsys.readouterr().out
    assert "sam privacy: 4 requests x 1500 frames" in out and "sam panels: 11 requests x 1500 frames" in out
    assert "re-init" not in out and "wonder sam_crops: 1 runs x 11 panels" in out and "$0.55" in out
    with pytest.raises(SystemExit) as e:
        run_car.main([str(apt_run), "--pack", "nope", "--dry-run"])
    assert e.value.code == 2


def test_measured_car_ledger_stays_a_plain_list(tmp_path, monkeypatch):
    from bw.ledger import Row, read_ledger, write_ledger
    rows = [Row(0, "no dents", "hood", "ok", "clean", "SUPPORTED", 0.9, 1.0)]
    write_ledger(tmp_path / "l.json", rows, load_pack("car"))
    assert isinstance(json.loads((tmp_path / "l.json").read_text()), list) and read_ledger(tmp_path / "l.json")[0]["panel"] == "hood"
    assert "Flags for your mechanic. Not verdicts." in (tmp_path / "l.md").read_text()
    assert "DEMO" not in (tmp_path / "l.md").read_text()
