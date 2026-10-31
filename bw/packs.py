"""Scenario packs: everything that makes the pipeline about cars (or apartments, or anything else) lives in packs/<name>.yaml.

A pack names the areas to check, the SAM concepts that find them, the privacy concepts to black out, the judge's
condition enum and instructions, and the claim-polarity words. Only packs with `measured: true` can be scored by
bw.gate; the pre-registered test (docs/walkaround-witness-protocol-v1.md) covers the car pack only.
"""
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

PACK_DIR = Path(__file__).resolve().parent.parent / "packs"
NAMINGS = ("pass_aware", "ordinal", "single")
REQUIRED = ("name", "title", "measured", "subject_noun", "areas", "sam_concepts", "privacy_concepts", "conditions",
            "damage_words", "ok_words", "judge_instructions", "disclaimer")
OPTIONAL = ("voice_keywords", "subject_concept", "speaker_noun", "reinit_concepts", "track_concepts")


class PackError(ValueError):
    pass


@dataclass(frozen=True)
class Concept:
    """One SAM noun: the areas it can produce, in horizontal order, and how objects are named (see bw.car_panels._name_by_pass)."""
    areas: list[str]
    naming: str  # pass_aware (car: doors, wheels by walkaround pass) | ordinal (first, second... by time) | single (one object, largest box)


@dataclass(frozen=True)
class Pack:
    name: str
    title: str
    measured: bool
    subject_noun: str  # 'car', 'apartment': used in report headings
    areas: list[str]  # the vocabulary; the `panel` field of every finding and claim
    sam_concepts: dict[str, Concept]
    privacy_concepts: list[str]
    conditions: list[str]  # the judge enum; must include clean and unverifiable
    damage_words: list[str]  # claim words (prefix match) that make a claim "damage"
    ok_words: list[str]  # words before a damage word that turn the claim back to "ok" ("no dents")
    judge_instructions: str  # may contain {areas} and {conditions}
    disclaimer: str
    voice_keywords: list[str] = field(default_factory=list)  # Voice keyword bias; defaults to areas
    subject_concept: str | None = None  # privacy concept naming the subject itself (car): its largest box stays visible
    speaker_noun: str = "seller"
    reinit_concepts: list[str] = field(default_factory=list)  # non-empty: box-prompt re-init across passes; len = cost allowance
    track_concepts: list[str] = field(default_factory=list)  # SAM-only concepts that produce no area (doffing: glove, hand)

    @property
    def demo(self) -> bool:
        return not self.measured

    @property
    def concept_areas(self) -> dict[str, list[str]]:
        return {c: list(v.areas) for c, v in self.sam_concepts.items()}

    @property
    def multi_object(self) -> set[str]:
        return {c for c, v in self.sam_concepts.items() if len(v.areas) > 1}

    @property
    def instructions(self) -> str:
        return self.judge_instructions.replace("{areas}", ", ".join(self.areas)).replace("{conditions}", ", ".join(self.conditions))


def _fail(path, msg):
    raise PackError(f"{path}: {msg}")


def _str_list(path, d, key, *, words=False, nonempty=True):
    v = d[key]
    if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v) or (nonempty and not v):
        _fail(path, f"{key} must be a {'non-empty ' if nonempty else ''}list of strings (YAML reads bare no/yes/on/off as booleans: quote them)")
    if len(set(v)) != len(v):
        _fail(path, f"{key} has a duplicate entry: {sorted(x for x in v if v.count(x) > 1)}")
    if words and any(" " in x or x != x.lower() for x in v):
        _fail(path, f"{key} must be single words, lowercase (claims are matched word by word): {[x for x in v if ' ' in x or x != x.lower()]}")
    return list(v)


def _parse(path, d) -> Pack:
    if not isinstance(d, dict):
        _fail(path, "want a YAML mapping")
    for k in REQUIRED:
        if k not in d:
            _fail(path, f"missing key {k!r}")
    for k in d:
        if k not in REQUIRED + OPTIONAL:
            _fail(path, f"unknown key {k!r}; known: {', '.join(REQUIRED + OPTIONAL)}")
    if not isinstance(d["name"], str) or not re.fullmatch(r"[a-z][a-z0-9_]*", d["name"]):
        _fail(path, f"name must match [a-z][a-z0-9_]*, got {d['name']!r}")
    if d["measured"] is not True and d["measured"] is not False:
        _fail(path, f"measured must be true or false, got {d['measured']!r}")
    for k in ("title", "subject_noun", "judge_instructions", "disclaimer", "speaker_noun"):
        if k in d and not (isinstance(d[k], str) and d[k].strip()):
            _fail(path, f"{k} must be a non-empty string")
    areas = _str_list(path, d, "areas")
    conditions = _str_list(path, d, "conditions")
    for need in ("clean", "unverifiable"):
        if need not in conditions:
            _fail(path, f"conditions must include {need!r} (the ledger needs it)")
    privacy = _str_list(path, d, "privacy_concepts", nonempty=False)
    damage, ok = _str_list(path, d, "damage_words", words=True), _str_list(path, d, "ok_words", words=True, nonempty=False)
    if not isinstance(d["sam_concepts"], dict) or not d["sam_concepts"]:
        _fail(path, "sam_concepts must be a mapping of concept -> {areas: [...], naming: ...}")
    concepts, produced = {}, []
    for c, v in d["sam_concepts"].items():
        if not isinstance(v, dict) or set(v) != {"areas", "naming"}:
            _fail(path, f"sam_concepts.{c} must be a mapping with exactly the keys areas and naming")
        if v["naming"] not in NAMINGS:
            _fail(path, f"sam_concepts.{c}: naming must be one of {NAMINGS}, got {v['naming']!r}")
        sub = _str_list(path, {"areas": v["areas"]}, "areas")
        off = [a for a in sub if a not in areas]
        if off:
            _fail(path, f"sam_concepts.{c}: areas {off} not in areas")
        if v["naming"] == "single" and len(sub) != 1:
            _fail(path, f"single concept {c!r} must have exactly one area, got {len(sub)} (use ordinal or pass_aware)")
        concepts[c] = Concept(sub, v["naming"])
        produced += sub
    dup = sorted({a for a in produced if produced.count(a) > 1})
    if dup:
        _fail(path, f"areas produced by more than one sam_concept (duplicate): {dup}")
    missing = [a for a in areas if a not in produced]
    if missing:
        _fail(path, f"areas never produced by any sam_concept: {', '.join(missing)}")
    subject = d.get("subject_concept")
    if subject is not None and subject not in privacy:
        _fail(path, f"subject_concept {subject!r} must be one of privacy_concepts {privacy}")
    reinit = _str_list(path, d, "reinit_concepts", nonempty=False) if "reinit_concepts" in d else []
    if [c for c in reinit if c not in concepts]:
        _fail(path, f"reinit_concepts must be sam_concepts keys, got {reinit}")
    keywords = _str_list(path, d, "voice_keywords") if "voice_keywords" in d else list(areas)
    track = _str_list(path, d, "track_concepts", nonempty=False) if "track_concepts" in d else []
    if [c for c in track if c in concepts or c in privacy]:
        _fail(path, f"track_concepts must not repeat sam_concepts or privacy_concepts: {track}")
    return Pack(name=d["name"], title=d["title"], measured=d["measured"], subject_noun=d["subject_noun"], areas=areas,
                sam_concepts=concepts, privacy_concepts=privacy, conditions=conditions, damage_words=damage, ok_words=ok,
                judge_instructions=d["judge_instructions"], disclaimer=d["disclaimer"], voice_keywords=keywords,
                subject_concept=subject, speaker_noun=d.get("speaker_noun", "seller"), reinit_concepts=reinit, track_concepts=track)


def list_packs() -> list[str]:
    return sorted(p.stem for p in PACK_DIR.glob("*.yaml"))


def load_pack(name_or_path) -> Pack:
    """packs/<name>.yaml by name, or any .yaml path. Raises PackError naming the file and the problem."""
    s = str(name_or_path)
    path = Path(s) if s.endswith((".yaml", ".yml")) or "/" in s else PACK_DIR / f"{s}.yaml"
    if not path.is_file():
        raise PackError(f"no pack {s!r} ({path} not found); known packs: {', '.join(list_packs())}")
    try:
        d = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise PackError(f"{path}: not valid YAML: {e}") from e
    pack = _parse(path, d)
    if pack.name != path.stem:
        _fail(path, f"name {pack.name!r} does not match the file name {path.stem!r}")
    return pack


CAR = load_pack("car")


def _as_pack(p) -> Pack:
    return p if isinstance(p, Pack) else load_pack(p)


def record_pack(run_dir, pack):
    """<run>/pack.json: which pack produced this run, so bw.gate and later commands cannot mix them up."""
    (Path(run_dir) / "pack.json").write_text(json.dumps({"name": pack.name, "measured": pack.measured}))


def pack_for_run(run_dir, requested=None) -> Pack:
    """The pack for a run directory. `requested` (CLI --pack, a name or Pack) must agree with `pack:` in <run>/passes.yaml
    and with <run>/pack.json from an earlier run. Default: car."""
    run = Path(run_dir)
    passes = run / "passes.yaml"
    cfg = yaml.safe_load(passes.read_text()) if passes.exists() else None
    configured = cfg.get("pack") if isinstance(cfg, dict) else None
    recorded = None
    if (run / "pack.json").exists():
        try:
            recorded = json.loads((run / "pack.json").read_text()).get("name")
        except (ValueError, AttributeError):
            _fail(run / "pack.json", "not valid JSON from record_pack; delete it to start over")
    want = _as_pack(requested).name if requested is not None else None
    if want and configured and want != configured:
        raise PackError(f"{passes} says pack {configured!r} but --pack {want}: make them agree")
    if want and recorded and want != recorded:
        raise PackError(f"{run} was run with pack {recorded!r} (pack.json), not {want!r}: use a fresh run directory")
    if configured and recorded and configured != recorded:
        raise PackError(f"{passes} says pack {configured!r} but {run} was run with pack {recorded!r} (pack.json)")
    if isinstance(requested, Pack):
        return requested
    return load_pack(want or configured or recorded or "car")


def add_pack_arg(ap):
    ap.add_argument("--pack", help=f"scenario pack (default: pack: in <run>/passes.yaml, else car); known: {', '.join(list_packs())}")
