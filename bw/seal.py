"""Protocol seal: hash the filled protocol once; refuse API clients if it changes or is missing."""
import argparse
import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path


class SealError(RuntimeError):
    pass


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _check_filled(protocol_path: Path) -> None:
    """Raise ValueError at the first real <<FILL marker; headers and `backticked` mentions are prose."""
    for n, line in enumerate(Path(protocol_path).read_text().splitlines(), 1):
        if line.startswith("#"):
            continue
        if "<<FILL" in re.sub(r"`[^`]*`", "", line):
            raise ValueError(f"unfilled: <<FILL>> remains at line {n}")


def seal(protocol_path: Path, out_path: Path) -> str:
    """Write '<sha256>  <basename>  <ISO ts>' to out_path; refuse if <<FILL>> remains."""
    protocol_path = Path(protocol_path)
    _check_filled(protocol_path)
    digest = _sha(protocol_path)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    Path(out_path).write_text(f"{digest}  {protocol_path.name}  {stamp}\n")
    return digest


def check_seal(protocol_path: Path, out_path: Path) -> None:
    """Raise SealError naming the protocol file if the seal is missing or does not match."""
    protocol_path, out_path = Path(protocol_path), Path(out_path)
    if not out_path.exists():
        raise SealError(f"protocol not sealed: {out_path} missing for {protocol_path.name}")
    parts = out_path.read_text().split()
    if not parts or parts[0] != _sha(protocol_path):
        raise SealError(f"protocol edited after sealing: {protocol_path.name} hash != {out_path.name}")
    try:
        _check_filled(protocol_path)
    except ValueError as e:
        raise SealError(f"{protocol_path.name} sealed while {e}") from e


if __name__ == "__main__":
    from bw.config import PROTOCOL_PATH, SEAL_PATH
    ap = argparse.ArgumentParser(description="Seal the filled protocol: write its sha256 to docs/protocol.sha256.")
    ap.add_argument("protocol", nargs="?", default=str(PROTOCOL_PATH), help="must be the protocol file (default)")
    a = ap.parse_args()
    if Path(a.protocol).resolve() != PROTOCOL_PATH.resolve():
        ap.error(f"only {PROTOCOL_PATH} can be sealed; the guard hashes that file")
    try:
        print(seal(PROTOCOL_PATH, SEAL_PATH))
    except ValueError as e:
        raise SystemExit(str(e))
