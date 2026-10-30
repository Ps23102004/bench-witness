import pytest

from bw import sam_events as se
from bw.car_panels import PANELS, load_passes, track_panels
from bw.spend import SpendLog
from test_car_panels import FakeSam

FRONT, DRIVER, REAR, PASSENGER = range(0, 400, 100)  # pass start frames, 10 fps: gaps far beyond PASS_GAP_S


def wire(*objs):
    """objs = (id, first_frame, last_frame, x): a 100 px wide box per frame."""
    by_frame = {}
    for oid, f0, f1, x in objs:
        for f in range(f0, f1 + 1):
            by_frame.setdefault(f, []).append(f"{oid}<|box;x1={x};y1=10;x2={x + 99};y2=110;w=1280;h=720;c=0.9|>")
    return "".join(f"<{f}f>" + ",".join(bs) + "\n" for f, bs in sorted(by_frame.items()))


def run(tmp_path, monkeypatch, concepts, passes_yaml=None, n=450):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(se, "probe", lambda v: (10.0, (1280, 720), n))
    monkeypatch.setattr(se, "sam_input", lambda v: v)
    v = tmp_path / "video.mp4"
    v.write_bytes(b"fake video")
    if passes_yaml is not None:
        (tmp_path / "passes.yaml").write_text(passes_yaml)
    # a filler hood box keeps every pass alive, so the four passes exist whatever the test asks about
    concepts = {"hood": wire(*[(1, s, s + 9, 300) for s in (FRONT, DRIVER, REAR, PASSENGER)]), **concepts}
    return track_panels(FakeSam(lambda c: concepts.get(c, "")), v, spend=SpendLog(tmp_path / "s.jsonl"))


def frames(track):
    return sorted(track)


# horizontal order is the OPPOSITE of the time order on purpose: the first object seen is at the right of the frame
DOORS = wire((9, FRONT, FRONT + 9, 400),                        # front pass: door glimpsed at a corner, never named
             (5, DRIVER, DRIVER + 19, 800), (7, DRIVER + 5, DRIVER + 19, 100),
             (2, PASSENGER, PASSENGER + 19, 100), (3, PASSENGER + 6, PASSENGER + 19, 800))
WHEELS = wire((1, DRIVER, DRIVER + 19, 600), (2, DRIVER + 8, DRIVER + 19, 50),
              (3, PASSENGER, PASSENGER + 19, 50), (4, PASSENGER + 8, PASSENGER + 19, 600))


def test_default_counterclockwise_driver_side_first_door_is_front_left(tmp_path, monkeypatch):
    t = run(tmp_path, monkeypatch, {"door": DOORS, "wheel": WHEELS})
    assert frames(t["front-left door"]) == list(range(DRIVER, DRIVER + 20)) and t["front-left door"][DRIVER].left == 800
    assert frames(t["rear-left door"]) == list(range(DRIVER + 5, DRIVER + 20)) and t["rear-left door"][DRIVER + 5].left == 100
    assert t["front-left wheel"][DRIVER].left == 600 and t["rear-left wheel"][DRIVER + 8].left == 50


def test_passenger_pass_walks_rear_to_front_when_counterclockwise(tmp_path, monkeypatch):
    t = run(tmp_path, monkeypatch, {"door": DOORS, "wheel": WHEELS})
    assert t["rear-right door"][PASSENGER].left == 100 and t["front-right door"][PASSENGER + 6].left == 800
    assert t["rear-right wheel"][PASSENGER].left == 50 and t["front-right wheel"][PASSENGER + 8].left == 600
    named = [f for p in PANELS if "door" in p for f in t[p]]
    assert min(named) == DRIVER  # the glimpse in the front pass is not named


def test_clockwise_default_order_is_front_passenger_rear_driver(tmp_path, monkeypatch):
    t = run(tmp_path, monkeypatch, {"door": DOORS}, "direction: clockwise\n")
    # pass 1 is now the passenger side, walked front -> rear: first door seen is front-right
    assert t["front-right door"][DRIVER].left == 800 and t["rear-right door"][DRIVER + 5].left == 100
    # pass 3 is now the driver side, walked rear -> front: first door seen is rear-left
    assert t["rear-left door"][PASSENGER].left == 100 and t["front-left door"][PASSENGER + 6].left == 800
    assert load_passes(tmp_path) == (["front", "passenger-side", "rear", "driver-side"], "clockwise")


def test_explicit_order_overrides_default(tmp_path, monkeypatch):
    # driver side filmed first, then the front
    t = run(tmp_path, monkeypatch, {"door": wire((5, FRONT, FRONT + 9, 800), (7, FRONT + 4, FRONT + 9, 100))},
            "order: [driver-side, front, rear, passenger-side]\n")
    assert t["front-left door"][FRONT].left == 800 and t["rear-left door"][FRONT + 4].left == 100


def test_simultaneous_first_sight_falls_back_to_view_geometry(tmp_path, monkeypatch):
    both = wire((5, DRIVER, DRIVER + 9, 700), (7, DRIVER, DRIVER + 9, 100),
                (2, PASSENGER, PASSENGER + 9, 100), (3, PASSENGER, PASSENGER + 9, 700))
    t = run(tmp_path, monkeypatch, {"door": both})
    # driver side faces the camera with the car's front on the image left; passenger side is mirrored
    assert t["front-left door"][DRIVER].left == 100 and t["rear-left door"][DRIVER].left == 700
    assert t["front-right door"][PASSENGER].left == 700 and t["rear-right door"][PASSENGER].left == 100


def test_front_and_rear_passes_name_bumpers_and_end_panels_only(tmp_path, monkeypatch):
    bumper = wire((1, FRONT, FRONT + 9, 100), (1, DRIVER, DRIVER + 9, 200), (1, REAR, REAR + 9, 300))
    fender = wire((1, DRIVER, DRIVER + 9, 150), (2, FRONT, FRONT + 9, 150), (3, PASSENGER, PASSENGER + 9, 250))
    t = run(tmp_path, monkeypatch, {"bumper": bumper, "fender": fender})
    assert frames(t["front bumper"]) == list(range(FRONT, FRONT + 10)) and frames(t["rear bumper"]) == list(range(REAR, REAR + 10))
    assert frames(t["front-left fender"]) == list(range(DRIVER, DRIVER + 10)) and frames(t["front-right fender"]) == list(range(PASSENGER, PASSENGER + 10))
    assert frames(t["hood"]) == sorted(f for s in (FRONT, DRIVER, REAR, PASSENGER) for f in range(s, s + 10))  # single-name panels: any pass


def test_passes_beyond_the_order_are_not_named(tmp_path, monkeypatch):
    t = run(tmp_path, monkeypatch, {"door": DOORS}, "order: [front, driver-side]\n")
    assert t["front-left door"] and not t["front-right door"] and not t["rear-right door"]


def test_missing_yaml_means_default(tmp_path):
    assert load_passes(tmp_path) == (["front", "driver-side", "rear", "passenger-side"], "counterclockwise")


@pytest.mark.parametrize("text", ["direction: sideways\n", "order: [front, roof]\n", "order: front\n", "- a\n"])
def test_malformed_passes_yaml_names_the_file(tmp_path, text):
    (tmp_path / "passes.yaml").write_text(text)
    with pytest.raises(ValueError, match="passes.yaml"):
        load_passes(tmp_path)


def test_reinit_never_crosses_into_a_pass_where_the_panel_is_not_named(tmp_path, monkeypatch):
    prompts = []

    def on_call(text):
        if text.startswith("<"):
            prompts.append(text)
            return ""
        return {"door": wire((5, DRIVER, DRIVER + 9, 100)), "roof": wire((1, FRONT, FRONT + 9, 100)),
                "hood": wire(*[(1, s, s + 9, 300) for s in (FRONT, DRIVER, REAR, PASSENGER)])}.get(text, "")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(se, "probe", lambda v: (10.0, (1280, 720), 450))
    monkeypatch.setattr(se, "sam_input", lambda v: v)
    v = tmp_path / "video.mp4"
    v.write_bytes(b"fake video")
    t = track_panels(FakeSam(on_call), v, spend=SpendLog(tmp_path / "s.jsonl"))
    assert t["front-left door"] and t["roof"]
    # roof (any pass) is re-initialised into passes 1..3; the left door only lives in the driver pass, so never
    assert len(prompts) == 3 and all(p.startswith(f"<{s}f>") for p, s in zip(prompts, (DRIVER, REAR, PASSENGER)))
