import json
from types import SimpleNamespace as NS

from bw import sam_events as se
from bw.car_panels import (PANELS, PASS_GAP_S, frame_size_from_wire, id_swaps, panel_stability, track_panels, write_panels)
from bw.sam_events import Box, tracks_from_result
from bw.spend import SpendLog

BOX = Box(0, 0.0, 10, 10, 100, 200, 0.9)
WIRE_L = "<0f>0<|box;x1=10;y1=10;x2=100;y2=200;w=1280;h=720;c=0.9|><|mask;x=0;y=0;data=1,1,!!|>\n<1f>0<|box;x1=12;y1=10;x2=102;y2=200;w=1280;h=720;c=0.9|><|mask;x=0;y=0;data=1,1,!!|>\n<2f>3<|box;x1=14;y1=10;x2=104;y2=200;w=1280;h=720;c=0.9|><|mask;x=0;y=0;data=1,1,!!|>\n"


class FakeSam:
    def __init__(self, on_call):
        self.on_call, self.deleted, self.metas = on_call, [], []
        self.files = NS(create=lambda file, purpose: NS(id="file-sam"), delete=self.deleted.append)
        self.responses = NS(create=self._stream)

    def _stream(self, **kw):
        self.metas.append(kw["metadata"])
        text = self.on_call(kw["input"][0]["content"][0]["text"])
        return [NS(type="response.output_text.delta", delta=text),
                NS(type="response.completed", response=NS(usage=NS(video_frames_processed=40)))]


def make_video(tmp_path):
    v = tmp_path / "video.mp4"
    v.write_bytes(b"fake video")
    return v


def test_id_swaps_counts_change_with_persisting_box():
    assert id_swaps({"rear-left door": WIRE_L}) == 1


def test_panel_stability_fraction():
    assert panel_stability({"hood": {0: BOX, 1: BOX}, "roof": {}}, n_frames=4) == {"hood": 0.5, "roof": 0.0}


def test_portrait_rotation_uses_wire_size():
    raw = WIRE_L.replace("w=1280;h=720", "w=720;h=1280")
    assert tracks_from_result(raw, fps=10)
    assert frame_size_from_wire(raw) == (720, 1280)
    assert frame_size_from_wire("") is None


def test_largest_box_per_frame_and_write(tmp_path, monkeypatch):
    two = "<0f>0<|box;x1=0;y1=0;x2=9;y2=9;w=64;h=48|>,1<|box;x1=0;y1=0;x2=29;y2=29;w=64;h=48|>\n"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(se, "probe", lambda v: (10.0, (64, 48), 4))
    monkeypatch.setattr(se, "sam_input", lambda v: v)
    tracks = track_panels(FakeSam(lambda c: two), make_video(tmp_path), spend=SpendLog(tmp_path / "s.jsonl"))
    assert tracks["hood"][0].right == 30
    write_panels(tmp_path / "panels.json", tracks, 10.0, (64, 48), n_frames=4)
    d = json.loads((tmp_path / "panels.json").read_text())
    assert d["n_frames"] == 4  # gate criterion 1 denominator
    assert d["fps"] == 10.0 and d["frame_size"] == [64, 48] and d["panels"]["hood"][0][:2] == [0, 0.0]


def test_track_panels_one_request_per_concept_and_cached(tmp_path, monkeypatch):
    calls = []
    fake = FakeSam(lambda concept: calls.append(concept) or (WIRE_L if concept == "hood" else ""))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(se, "probe", lambda v: (10.0, (1280, 720), 3))
    monkeypatch.setattr(se, "sam_input", lambda v: v)
    log = SpendLog(tmp_path / "s.jsonl")
    tracks = track_panels(fake, make_video(tmp_path), spend=log)
    assert set(tracks) == set(PANELS) and sorted(calls) == sorted(se.CAR_CONCEPTS)  # concurrent: completion order is free
    assert not any("-left" in c or "-right" in c for c in calls)  # no spatial phrases to SAM
    assert (tmp_path / "sam" / "hood.txt").exists() and fake.deleted == ["file-sam"]
    lines = (tmp_path / "s.jsonl").read_text().splitlines()
    assert len(lines) == len(se.CAR_CONCEPTS) and any("video.mp4 hood" in l for l in lines)
    assert len(tracks["hood"]) == 3 and tracks["roof"] == {}
    track_panels(fake, make_video(tmp_path), spend=log)
    assert len(calls) == len(se.CAR_CONCEPTS)  # second run served from cache
    assert len((tmp_path / "s.jsonl").read_text().splitlines()) == len(lines)


def test_lost_panel_reinitialised_with_box_prompt(tmp_path, monkeypatch):
    gap = int(PASS_GAP_S * 10) + 50
    late = f"<{gap}f>0<|box;x1=1;y1=1;x2=9;y2=9;w=1280;h=720|>\n"
    prompts = []

    def on_call(text):
        if text.startswith("<"):
            prompts.append(text)
            return f"<{gap + 1}f>1<|box;x1=20;y1=20;x2=60;y2=60;w=1280;h=720|>\n"
        return {"roof": WIRE_L, "hood": WIRE_L + late}.get(text, "")

    fake = FakeSam(on_call)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(se, "probe", lambda v: (10.0, (1280, 720), gap + 5))
    monkeypatch.setattr(se, "sam_input", lambda v: v)
    tracks = track_panels(fake, make_video(tmp_path), spend=SpendLog(tmp_path / "s.jsonl"))
    assert len(prompts) == 1 and prompts[0].startswith(f"<{gap}f>1<|box;x1=14;y1=10;x2=104;y2=200")
    assert fake.metas[-1]["propagation_direction"] == "forward"
    assert tracks["roof"][gap + 1].left == 20
    assert gap + 1 not in tracks["hood"]  # hood was not lost, so no re-init


def test_id_swaps_counts_one_id_change_among_several():
    raw = ("<0f>0<|box;x1=0;y1=0;x2=9;y2=9;w=64;h=48|>,1<|box;x1=20;y1=0;x2=29;y2=9;w=64;h=48|>\n"
           "<1f>0<|box;x1=0;y1=0;x2=9;y2=9;w=64;h=48|>,2<|box;x1=20;y1=0;x2=29;y2=9;w=64;h=48|>\n")
    assert id_swaps({"door": raw}) == 1


def test_panel_stability_zero_frames():
    assert panel_stability({"hood": {}}, 0) == {"hood": 0.0}


def _wire(*frames):
    """frames = [[(id, x1)...], ...]; 100 px wide boxes, one frame step apart."""
    return "".join(f"<{f}f>" + ",".join(f"{i}<|box;x1={x};y1=0;x2={x + 99};y2=99;w=640;h=480|>" for i, x in objs) + "\n"
                   for f, objs in enumerate(frames))


def test_id_swaps_multi_object_handoff_counts():
    # door 1 keeps its place, door 2 becomes door 3 on the same spot: identity handoff
    raw = _wire([(1, 0), (2, 300)], [(1, 0), (3, 305)])
    assert id_swaps({"door": raw}) == 1
    assert id_swaps({"wheel": raw}) == 1 and id_swaps({"bumper": raw}) == 1


def test_id_swaps_multi_object_exit_plus_entry_is_not_a_swap():
    # one door leaves the frame while another enters somewhere else
    raw = _wire([(1, 0), (2, 300)], [(1, 0), (3, 500)])
    assert id_swaps({"door": raw}) == 0
    assert id_swaps({"door": _wire([(1, 0)], [])}) == 0  # plain exit
    assert id_swaps({"door": _wire([], [(1, 0)])}) == 0  # plain entry


def test_id_swaps_single_object_concept_keeps_strict_rule():
    raw = _wire([(1, 0), (2, 300)], [(1, 0), (3, 500)])
    assert id_swaps({"hood": raw}) == 1  # one id vanished and one appeared, wherever
    assert id_swaps({"roof": _wire([(1, 0)], [(2, 0)])}) == 1


def test_id_swaps_handoff_needs_iou_above_half_and_pairs_one_to_one():
    just_over = _wire([(1, 0)], [(2, 30)])  # IoU = 70 / 130 = 0.54
    just_under = _wire([(1, 0)], [(2, 40)])  # IoU = 60 / 140 = 0.43
    assert id_swaps({"door": just_over}) == 1 and id_swaps({"door": just_under}) == 0
    # two ids vanish, one appears over both: only one handoff
    assert id_swaps({"door": _wire([(1, 0), (2, 10)], [(3, 5)])}) == 1


def test_id_swaps_only_looks_one_frame_step_back():
    raw = _wire([(1, 0)], [], [(2, 0)])  # a frame with no boxes between: exit then entry, not a handoff
    assert id_swaps({"door": raw}) == 0
