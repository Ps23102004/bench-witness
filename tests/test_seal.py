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
