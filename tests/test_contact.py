import json

from bw import contact as ct
from bw.packs import load_pack
from bw.render import parse_boxes

GLOVE = (100, 100, 150, 150)


def wire(frames):
    """{frame: (x1, y1, x2, y2)} -> SAM wire text, one object per frame."""
    return "".join(f"<{f}f>1<|box;x1={a};y1={b};x2={c};y2={d};w=640;h=480|>" for f, (a, b, c, d) in frames.items())


def compute(glove, hand):
    return ct.compute_contact(parse_boxes(wire(glove)), parse_boxes(wire(hand)), 10, (640, 480))


def glove_always(n=40):
    return {f: GLOVE for f in range(n)}


def test_writes_contact_json_with_padding(tmp_path):
    (tmp_path / "sam").mkdir()
    hand = {f: (155, 100, 200, 150) if 20 <= f < 24 else (300, 100, 340, 150) for f in range(40)}  # 5 px away for f 20..23
    (tmp_path / "sam" / "nitrile glove.txt").write_text(wire(glove_always()))
    (tmp_path / "sam" / "hand.txt").write_text(wire(hand))
    res = ct.write_contact(tmp_path, load_pack("doffing"))
    assert res["windows"] == [{"start_f": 15, "end_f": 28, "box": [100.0, 100.0, 200.0, 150.0]}]
    assert [r[0] for r in res["rows"]] == list(range(15, 29)) and res["rows"][0][1] == 1.5
    assert res["fps"] == 10 and res["frame_size"] == [640, 480]
    assert json.loads((tmp_path / "contact.json").read_text()) == res


def test_no_contact_far_or_gloved_hand():
    far = {f: (300, 100, 340, 150) for f in range(40)}
    gloved = {f: (102, 102, 150, 150) for f in range(40)}  # hand box mostly covered by the glove
    assert compute(glove_always(), far) == {"fps": 10, "frame_size": [640, 480], "windows": [], "rows": []}
    assert compute(glove_always(), gloved)["windows"] == []


def test_gap_threshold_and_overlap():
    near = lambda gap: {f: (150 + gap, 100, 200 + gap, 150) for f in range(10, 14)}
    assert len(compute(glove_always(), near(12))["windows"]) == 1
    assert compute(glove_always(), near(13))["windows"] == []
    assert len(compute(glove_always(), {f: (140, 100, 200, 150) for f in range(10, 14)})["windows"]) == 1  # overlapping


def test_run_length_and_merge():
    on = lambda fs: {f: (155, 100, 200, 150) for f in fs}
    assert compute(glove_always(), on([10]))["windows"] == []  # one frame is not a run
    w = compute(glove_always(), on([10, 11, 14, 15]))["windows"]  # gap of 2 frames merges
    assert [(x["start_f"], x["end_f"]) for x in w] == [(5, 20)]
    w = compute(glove_always(60), on([10, 11, 30, 31]))["windows"]  # 18-frame gap stays split
    assert [(x["start_f"], x["end_f"]) for x in w] == [(5, 16), (25, 36)]


def test_hand_box_containing_glove_is_gloved():
    big = {f: (90, 90, 200, 200) for f in range(40)}  # IoU with the glove only 0.21, but holds all of it
    assert compute(glove_always(), big)["windows"] == []
