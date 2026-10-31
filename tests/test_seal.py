import pytest

from bw.seal import SealError, check_seal, seal


def test_seal_refuses_unfilled(tmp_path):
    p = tmp_path / "p.md"; p.write_text("name: <<FILL name>>\n")
    with pytest.raises(ValueError, match="unfilled"):
        seal(p, tmp_path / "p.sha256")


def test_seal_mismatch_refuses(tmp_path):
    p = tmp_path / "p.md"; p.write_text("planter: Alex\n"); out = tmp_path / "p.sha256"
    digest = seal(p, out)
    assert out.read_text().startswith(digest)
    check_seal(p, out)
    p.write_text("planter: Alex\nextra\n")
    with pytest.raises(SealError, match="p.md"):
        check_seal(p, out)


def test_client_requires_seal(monkeypatch, tmp_path):
    import bw.config as c
    monkeypatch.setattr(c, "SEAL_PATH", tmp_path / "missing.sha256")
    monkeypatch.delenv("BW_UNSEALED", raising=False)
    with pytest.raises(SealError):
        c.client()
    with pytest.raises(SealError):
        c.async_client()


def test_api_key_requires_seal(monkeypatch, tmp_path):
    import bw.config as c
    monkeypatch.setattr(c, "SEAL_PATH", tmp_path / "missing.sha256")
    monkeypatch.delenv("BW_UNSEALED", raising=False)
    with pytest.raises(SealError):
        c.api_key()


def test_valid_seal_and_bypass_let_guard_through(monkeypatch, tmp_path):
    import bw.config as c
    p = tmp_path / "p.md"; p.write_text("planter: Alex\n"); out = tmp_path / "p.sha256"
    seal(p, out)
    monkeypatch.setattr(c, "PROTOCOL_PATH", p); monkeypatch.setattr(c, "SEAL_PATH", out)
    monkeypatch.delenv("BW_UNSEALED", raising=False)
    c.require_seal()
    monkeypatch.setattr(c, "SEAL_PATH", tmp_path / "missing.sha256")
    monkeypatch.setenv("BW_UNSEALED", "1")
    c.require_seal()


def test_prose_mentions_of_fill_do_not_block_seal(tmp_path):
    p = tmp_path / "p.md"
    p.write_text("# Title (fill every <<FILL>> before sealing)\nno `<<FILL>>` left\nname: Alex\n")
    seal(p, tmp_path / "p.sha256")


def test_hand_written_seal_over_unfilled_is_rejected(tmp_path):
    import hashlib
    p = tmp_path / "p.md"; p.write_text("name: <<FILL name>>\n"); out = tmp_path / "p.sha256"
    out.write_text(hashlib.sha256(p.read_bytes()).hexdigest() + "  p.md\n")
    with pytest.raises(SealError, match="unfilled"):
        check_seal(p, out)


def _phys(monkeypatch, tmp_path, text="g: 9.81\n"):
    import bw.config as c
    p = tmp_path / "phys-protocol-v1.md"; p.write_text(text); out = tmp_path / "phys-protocol.sha256"
    monkeypatch.setattr(c, "PHYS_PROTOCOL_PATH", p); monkeypatch.setattr(c, "PHYS_SEAL_PATH", out)
    monkeypatch.delenv("BW_UNSEALED", raising=False); monkeypatch.setenv("BW_PROTOCOL", "phys")
    return c, p, out


def test_phys_seal_missing_names_phys_protocol(monkeypatch):
    import bw.config as c
    monkeypatch.delenv("BW_UNSEALED", raising=False); monkeypatch.setenv("BW_PROTOCOL", "phys")
    monkeypatch.setattr(c, "PHYS_SEAL_PATH", c.REPO / "docs" / "nonexistent-phys.sha256")
    with pytest.raises(SealError, match="phys-protocol-v1.md"):
        c.require_seal()


def test_car_unaffected_by_default(monkeypatch):
    import bw.config as c
    monkeypatch.delenv("BW_PROTOCOL", raising=False)
    assert c.active_protocol() == (c.PROTOCOL_PATH, c.SEAL_PATH)
    assert c.PROTOCOL_PATH.name == "walkaround-witness-protocol-v1.md" and c.SEAL_PATH.name == "protocol.sha256"


def test_unknown_protocol_names_allowed(monkeypatch):
    import bw.config as c
    monkeypatch.setenv("BW_PROTOCOL", "boat")
    with pytest.raises(SystemExit, match="car, phys"):
        c.active_protocol()


def test_phys_unfilled_refuses_to_seal_via_cli(monkeypatch, tmp_path):
    import bw.seal as s
    c, p, out = _phys(monkeypatch, tmp_path, "x: <<FILL x>>\n")
    with pytest.raises(SystemExit, match="unfilled"):
        s.main(["--protocol", "phys"])
    assert not out.exists()


def test_phys_cli_seals_only_phys_then_edit_refused(monkeypatch, tmp_path):
    import bw.seal as s
    c, p, out = _phys(monkeypatch, tmp_path)
    s.main(["--protocol", "phys"])
    assert out.exists()
    c.require_seal()
    p.write_text("g: 9.81\nedited\n")
    with pytest.raises(SealError, match="phys-protocol-v1.md"):
        c.require_seal()
    monkeypatch.setenv("BW_UNSEALED", "1")
    c.require_seal()


def test_phys_run_defaults_env(monkeypatch):
    import os
    monkeypatch.delenv("BW_PROTOCOL", raising=False)
    import bw.phys.run as r
    with pytest.raises(SystemExit):
        r.main([])  # argparse exits on missing args, after the env default is set
    assert os.environ["BW_PROTOCOL"] == "phys"


def test_backticked_marker_with_content_is_unfilled(tmp_path):
    import pytest
    from bw.seal import _check_filled
    p = tmp_path / "p.md"
    p.write_text("# head <<FILL x>>\nmention `<<FILL>>` is prose\ntracer (`<<FILL tracer: soap>>`)\n")
    with pytest.raises(ValueError, match="line 3"):
        _check_filled(p)
