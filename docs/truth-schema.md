# truth.yaml (one per car, in the run dir, e.g. runs/c01/truth.yaml)

Written by the planter and the estimator before scoring; read by `bw.gate`. Blind scorer never edits it after the run.

```yaml
panels:                      # EVERY panel in the vocabulary, as signed on the estimator's checklist
  hood: clean                # clean | dent | rust | repaint | scratch | tire_wear
  roof: rust
  # ... all 18 panels
real_defects:                # documented, estimator-confirmed (counts in recall)
  - {panel: roof, condition: rust}
planted:                     # synthetic control (paint-colored scuff, demo tape); separate line, never in recall
  - {panel: trunk lid, condition: scratch}   # the checklist still says clean for this panel
claims:                      # the 10 sealed claims
  - {truth: true, panel: hood, t_s: 4.5}   # truth, panel and t_s are all required (planter's ground truth)
glossy_panel: roof           # optional: the clean glossy panel filmed in direct sun (criterion 3 glossy flags)
source:
  estimator: "Shop name"
  signed_checklist_path: checklists/c01.pdf   # empty = this car adds nothing to clean-panel denominators
```

Notes
- Truth claims are joined to Voice claims by time, not index (turn indexes are unknown before the run): the Voice claim whose
  turn `[t_start_s, t_end_s]` padded by 2 s contains `t_s`, same panel preferred, then nearest. `idx`, if present, is ignored.
  Its `claim_idx` then selects the `ledger.<arm>.json` row.
- Criterion 4 counts a claim correct when that Voice claim is `mapped` to `panel`; no Voice claim in the window counts as wrong.
- `bw.gate` raises (naming the file) when `panels` is not exactly the 18-panel vocabulary, when any panel or condition is unknown,
  or when a claim lacks `truth`/`panel`/`t_s`. It also adds `protocol` to the failures unless the set has 5 defects (>= 2 real),
  4 false and 6 true claims.
- Criterion 1 needs `n_frames` in `panels.json` and the SAM raw concept files in `<run>/sam/*.txt`; it raises if either is missing.
- Gate criterion 3: a false claim is caught when its ledger status is CONTRADICTED; a true claim with CONTRADICTED is a false flag.
- Findings files: `findings.<arm>.json` (single run) and optionally `findings.<arm>.run1|run2|run3.json`;
  the kill matrix majority-votes the run files (a panel is flagged when it has a damage finding with confidence >= 0.6 in most runs).
- Planted panels and cars without a signed checklist are excluded from the clean-panel denominator.
