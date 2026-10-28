from bw.ledger import build_ledger, write_ledger
import json


def C(idx, panel, polarity, status="mapped"):
    return {"idx": idx, "text": f"{panel} {polarity}", "panel": panel, "polarity": polarity,
            "t_start_s": 1.0, "t_end_s": 2.0, "status": status}


def F(panel, cond, conf, t=3.0):
    return {"panel": panel, "condition": cond, "confidence": conf, "t_s": t, "evidence": "x"}


DOOR_OK, HOOD_OK = C(0, "rear-left door", "ok"), C(1, "hood", "ok")
BOTH = {"rear-left door", "hood"}


def test_missing_panel_is_unverifiable():
    rows = build_ledger([DOOR_OK], [F("rear-left door", "repaint", 0.9)], panel_tracks_present=set())
    assert rows[0].status == "UNVERIFIABLE"


def test_contradiction_and_support():
    rows = build_ledger([DOOR_OK, HOOD_OK], [F("rear-left door", "repaint", 0.9), F("hood", "clean", 0.8)], BOTH)
    assert [r.status for r in rows] == ["CONTRADICTED", "SUPPORTED"]
    assert rows[0].car_shows == "repaint" and rows[0].t_s == 3.0


def test_low_confidence_is_unverifiable():
    assert build_ledger([HOOD_OK], [F("hood", "dent", 0.4)], {"hood"})[0].status == "UNVERIFIABLE"


def test_unverifiable_finding_and_unmapped_claim_and_no_finding():
    assert build_ledger([HOOD_OK], [F("hood", "unverifiable", 0.9)], {"hood"})[0].status == "UNVERIFIABLE"
    assert build_ledger([C(0, None, "ok", "unmapped")], [F("hood", "dent", 0.9)], {"hood"})[0].status == "UNVERIFIABLE"
    assert build_ledger([HOOD_OK], [], {"hood"})[0].status == "UNVERIFIABLE"


def test_seller_admits_damage():
    d = C(0, "hood", "damage")
    assert build_ledger([d], [F("hood", "dent", 0.9)], {"hood"})[0].status == "SUPPORTED"
    assert build_ledger([d], [F("hood", "clean", 0.9)], {"hood"})[0].status == "CONTRADICTED"


def test_most_confident_finding_wins():
    rows = build_ledger([HOOD_OK], [F("hood", "dent", 0.65), F("hood", "clean", 0.95)], {"hood"})
    assert rows[0].status == "SUPPORTED"


def test_write_ledger(tmp_path):
    rows = build_ledger([HOOD_OK], [F("hood", "clean", 0.8)], {"hood"})
    write_ledger(tmp_path / "ledger.sam_crops.json", rows)
    assert json.loads((tmp_path / "ledger.sam_crops.json").read_text())[0]["status"] == "SUPPORTED"
    assert "SUPPORTED" in (tmp_path / "ledger.sam_crops.md").read_text()
