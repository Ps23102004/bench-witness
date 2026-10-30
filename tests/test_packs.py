import pytest
import yaml

from bw import packs
from bw import sam_events as se
from bw.packs import CAR, Pack, PackError, load_pack, pack_for_run

# Frozen copies of the module constants as they were before packs existed (git 6544af8). The car pack must equal them.
OLD_PANELS = ["front bumper", "hood", "windshield", "roof", "trunk lid", "rear bumper",
              "front-left door", "front-right door", "rear-left door", "rear-right door",
              "front-left fender", "front-right fender", "rear-left quarter", "rear-right quarter",
              "front-left wheel", "front-right wheel", "rear-left wheel", "rear-right wheel"]
OLD_CONCEPTS = {"bumper": ["front bumper", "rear bumper"], "hood": ["hood"], "windshield": ["windshield"], "roof": ["roof"],
                "trunk lid": ["trunk lid"], "door": ["front-left door", "front-right door", "rear-left door", "rear-right door"],
                "fender": ["front-left fender", "front-right fender"], "quarter panel": ["rear-left quarter", "rear-right quarter"],
                "wheel": ["front-left wheel", "front-right wheel", "rear-left wheel", "rear-right wheel"]}
OLD_PRIVACY = ("license plate", "vin plate", "person", "car")
OLD_CONDITIONS = ["clean", "dent", "rust", "repaint", "scratch", "tire_wear", "unverifiable"]
OLD_DAMAGE = ("dent", "rust", "repaint", "scratch", "scuff", "crack", "ding", "damag", "repair", "accident", "chip", "bent", "fix")
OLD_NEGATORS = {"no", "not", "never", "without", "zero", "isnt", "wasnt", "hasnt", "havent", "doesnt", "dont", "didnt",
                "nothing", "none", "free"}
OLD_INSTRUCTIONS = f"""You are inspecting a used car from a phone walkaround. Panel vocabulary: {", ".join(OLD_PANELS)}.
Condition vocabulary: {", ".join(OLD_CONDITIONS)}.
For each panel you are asked about, report its condition, your confidence 0-1, the video time t_s in seconds (null if unknown) and one sentence of evidence.
Report `unverifiable` when the panel is not clearly visible; never guess. Report `clean` only when you can see the panel is undamaged."""


def test_car_pack_equals_the_old_constants():
    c = load_pack("car")
    assert c.areas == OLD_PANELS
    assert c.concept_areas == OLD_CONCEPTS == se.CAR_CONCEPTS
    assert tuple(c.privacy_concepts) == OLD_PRIVACY
    assert c.conditions == OLD_CONDITIONS
    assert tuple(c.damage_words) == OLD_DAMAGE and set(c.ok_words) == OLD_NEGATORS
    assert c.voice_keywords == OLD_PANELS
    assert c.instructions == OLD_INSTRUCTIONS
    assert c.measured is True and c.subject_noun == "car" and c.subject_concept == "car"
    assert c.disclaimer == "Flags for your mechanic. Not verdicts."
    assert {k for k, v in c.sam_concepts.items() if v.naming == "pass_aware"} == {"bumper", "door", "fender", "quarter panel", "wheel"}
    assert {k for k, v in c.sam_concepts.items() if v.naming == "single"} == {"hood", "windshield", "roof", "trunk lid"}
    assert c.multi_object == {"bumper", "door", "fender", "quarter panel", "wheel"}
    assert c.reinit_concepts == ["door", "wheel"]


def test_old_module_names_are_aliases_of_the_car_pack():
    from bw import car_judge, car_panels, gate, privacy, voice_claims
    assert car_panels.PANELS == OLD_PANELS and privacy.CONCEPTS == OLD_PRIVACY
    assert car_judge.CONDITIONS == OLD_CONDITIONS and car_judge.INSTRUCTIONS == OLD_INSTRUCTIONS
    assert voice_claims.DAMAGE == OLD_DAMAGE and voice_claims.NEGATORS == OLD_NEGATORS and voice_claims.PANELS == OLD_PANELS
    assert gate.CONDITIONS == ("clean", "dent", "rust", "repaint", "scratch", "tire_wear")
    assert car_panels.MULTI_OBJECT == CAR.multi_object


def test_car_schema_is_unchanged():
    from bw.car_judge import CAR_SCHEMA
    assert CAR_SCHEMA == {
        "type": "object", "additionalProperties": False, "required": ["findings"],
        "properties": {"findings": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["panel", "condition", "confidence", "t_s", "evidence"],
            "properties": {
                "panel": {"type": "string", "enum": OLD_PANELS},
                "condition": {"type": "string", "enum": OLD_CONDITIONS},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                "t_s": {"type": ["number", "null"]},
                "evidence": {"type": "string"},
            }}}}}


def test_apartment_pack_loads_and_is_a_demo():
    a = load_pack("apartment")
    assert a.measured is False and a.demo and a.subject_noun == "apartment"
    assert {"clean", "stain", "crack", "hole", "water_damage", "scratch", "missing", "unverifiable"} == set(a.conditions)
    assert set(a.privacy_concepts) == {"person", "photo frame", "document", "screen"} and a.subject_concept is None
    assert a.disclaimer == "Flags for your landlord or inspector. Not verdicts."
    assert {"living-room walls", "ceiling", "floor", "windows", "entry door", "kitchen counter", "sink", "stove",
            "bathroom tile", "toilet", "outlets"} <= set(a.areas)
    assert sorted(x for c in a.concept_areas.values() for x in c) == sorted(a.areas)  # every area has a concept


def test_load_by_path_and_unknown_name(tmp_path):
    assert load_pack(packs.PACK_DIR / "apartment.yaml").name == "apartment"
    with pytest.raises(PackError, match=r"no pack 'nope'.*apartment.*car"):
        load_pack("nope")


def good():
    return {"name": "boat", "title": "Boat", "measured": False, "subject_noun": "boat", "areas": ["hull", "deck", "mast"],
            "sam_concepts": {"hull": {"areas": ["hull"], "naming": "single"},
                             "deck": {"areas": ["deck"], "naming": "single"},
                             "mast": {"areas": ["mast"], "naming": "single"}},
            "privacy_concepts": ["person"], "conditions": ["clean", "crack", "unverifiable"],
            "damage_words": ["crack"], "ok_words": ["no"], "judge_instructions": "Look at {areas}; use {conditions}.",
            "disclaimer": "Flags for your surveyor. Not verdicts."}


def write(tmp_path, d, name="boat"):
    p = tmp_path / f"{name}.yaml"
    p.write_text(yaml.safe_dump(d))
    return p


def test_good_pack_loads_with_defaults(tmp_path):
    p = load_pack(write(tmp_path, good()))
    assert isinstance(p, Pack) and p.voice_keywords == p.areas and p.subject_concept is None and p.reinit_concepts == []
    assert p.instructions == "Look at hull, deck, mast; use clean, crack, unverifiable."


@pytest.mark.parametrize("mutate,msg", [
    (lambda d: d.pop("areas"), "missing key 'areas'"),
    (lambda d: d.update(measured="yes"), "measured must be true or false"),
    (lambda d: d.update(typo_key=1), "unknown key"),
    (lambda d: d.update(conditions=["clean", "crack"]), "conditions must include 'unverifiable'"),
    (lambda d: d.update(conditions=["crack", "unverifiable"]), "conditions must include 'clean'"),
    (lambda d: d.update(areas=["hull", "hull", "mast", "deck"]), "duplicate"),
    (lambda d: d["sam_concepts"]["hull"].update(areas=["keel"]), "not in areas"),
    (lambda d: d["sam_concepts"].pop("mast"), "never produced by any sam_concept: mast"),
    (lambda d: d["sam_concepts"]["hull"].update(naming="alphabetical"), "naming must be one of"),
    (lambda d: d["sam_concepts"]["hull"].update(areas=["hull", "deck"]), "single concept 'hull' must have exactly one area"),
    (lambda d: d.update(damage_words=["water damage"]), "single words"),
    (lambda d: d.update(subject_concept="boat"), "subject_concept 'boat' must be one of privacy_concepts"),
    (lambda d: d.update(reinit_concepts=["sail"]), "reinit_concepts"),
    (lambda d: d.update(name="Boat!"), "name must match"),
])
def test_validation_errors_are_clear(tmp_path, mutate, msg):
    d = good()
    mutate(d)
    with pytest.raises(PackError, match=msg) as e:
        load_pack(write(tmp_path, d))
    assert "boat.yaml" in str(e.value)  # names the file


def test_pack_name_must_match_file_stem(tmp_path):
    with pytest.raises(PackError, match="name 'boat' does not match the file name 'ship'"):
        load_pack(write(tmp_path, good(), name="ship"))


def test_pack_for_run_precedence(tmp_path):
    assert pack_for_run(tmp_path).name == "car"  # default
    (tmp_path / "passes.yaml").write_text("pack: apartment\n")
    assert pack_for_run(tmp_path).name == "apartment"
    assert pack_for_run(tmp_path, "apartment").name == "apartment"
    with pytest.raises(PackError, match="passes.yaml says pack 'apartment' but --pack car"):
        pack_for_run(tmp_path, "car")
    apartment = load_pack("apartment")
    assert pack_for_run(tmp_path, apartment) is apartment


def test_pack_for_run_reads_the_recorded_pack_json(tmp_path):
    packs.record_pack(tmp_path, load_pack("apartment"))
    assert pack_for_run(tmp_path).name == "apartment"
    assert pack_for_run(tmp_path, "apartment").name == "apartment"
    with pytest.raises(PackError, match="was run with pack 'apartment'"):
        pack_for_run(tmp_path, "car")


def test_ordinal_and_single_naming():
    from bw.car_panels import _name_by_pass
    from bw.sam_events import Box

    def b(f, left):
        return Box(f, f / 10, left, 0, left + 10, 10, 0.9)
    tracks = {7: [b(5, 50), b(6, 50)], 3: [b(1, 0), b(2, 0)], 9: [b(5, 0)]}
    out = _name_by_pass(tracks, ["kitchen sink", "bathroom sink"], [(0, 9)], [None], "counterclockwise", naming="ordinal")
    assert set(out["kitchen sink"]) == {1, 2} and set(out["bathroom sink"]) == {5}  # id 3 first, then 9 (ties with 7 at frame 5, but is left of it); 7 is unnamed
    one = _name_by_pass(tracks, ["sink"], [(0, 9)], [None], "counterclockwise", naming="single")
    assert set(one["sink"]) == {1, 2, 5, 6}
    assert one["sink"][5].left == 50  # largest box per frame; equal areas keep the first seen
