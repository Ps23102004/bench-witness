"""Claim ledger: seller claims vs what the judge saw per panel -> SUPPORTED / CONTRADICTED / UNVERIFIABLE."""
import argparse
import json
from pathlib import Path
from typing import NamedTuple

MIN_CONFIDENCE = 0.6


class Row(NamedTuple):
    claim_idx: int
    text: str
    panel: str | None
    seller_says: str  # ok | damage
    car_shows: str | None
    status: str
    confidence: float | None
    t_s: float | None


def _get(x, name, default=None):
    return x.get(name, default) if isinstance(x, dict) else getattr(x, name, default)


def build_ledger(claims, findings, panel_tracks_present) -> list[Row]:
    """One Row per claim. UNVERIFIABLE is never a contradiction: unmapped claim, untracked panel, unverifiable or weak finding."""
    rows = []
    for c in claims:
        panel, says = _get(c, "panel"), _get(c, "polarity", "ok")
        base = (_get(c, "idx"), _get(c, "text", ""), panel, says)
        mine = [f for f in findings if _get(f, "panel") == panel] if panel else []
        f = max(mine, key=lambda f: _get(f, "confidence", 0), default=None)
        if _get(c, "status") == "unmapped" or panel not in panel_tracks_present or f is None:
            rows.append(Row(*base, None, "UNVERIFIABLE", None, None))
            continue
        cond, conf = _get(f, "condition"), _get(f, "confidence", 0)
        if cond == "unverifiable" or conf < MIN_CONFIDENCE:
            status = "UNVERIFIABLE"
        elif (says == "ok") == (cond == "clean"):  # ok+clean and damage+damage agree
            status = "SUPPORTED"
        else:
            status = "CONTRADICTED"
        rows.append(Row(*base, cond, status, conf, _get(f, "t_s")))
    return rows


def write_ledger(path, rows):
    """Write <path> (.json) and the same name with .md: a table."""
    path = Path(path)
    path.write_text(json.dumps([r._asdict() for r in rows], indent=2))
    lines = ["| # | Seller said | Panel | Seller | Car shows | Status | Conf | t (s) |", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        conf = "" if r.confidence is None else f"{r.confidence:.2f}"
        t = "" if r.t_s is None else f"{r.t_s:.1f}"
        text = r.text.replace("|", "/")
        lines.append(f"| {r.claim_idx} | {text} | {r.panel or ''} | {r.seller_says} | {r.car_shows or ''} | {r.status} | {conf} | {t} |")
    path.with_suffix(".md").write_text("\n".join(lines) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Build the claim ledger for one run directory.")
    ap.add_argument("run_dir")
    ap.add_argument("--arm", default="sam_crops")
    a = ap.parse_args(argv)
    run = Path(a.run_dir)
    claims = json.loads((run / "claims.json").read_text())
    found = json.loads((run / f"findings.{a.arm}.json").read_text())
    found = found["findings"] if isinstance(found, dict) else found
    present = {p for p, rows in json.loads((run / "panels.json").read_text())["panels"].items() if rows}
    rows = build_ledger(claims, found, present)
    write_ledger(run / f"ledger.{a.arm}.json", rows)
    print(json.dumps([r._asdict() for r in rows], indent=2))


if __name__ == "__main__":
    main()
