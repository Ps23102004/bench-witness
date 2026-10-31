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
    """Raise ValueError at the first real <<FILL marker (one with content, backticked or not); headers and the bare
    `<<FILL>>` mention are prose."""
    for n, line in enumerate(Path(protocol_path).read_text().splitlines(), 1):
        if line.startswith("#"):
            continue
        if re.search(r"<<FILL[^>]", line) or "<<FILL" in re.sub(r"`[^`]*`", "", line):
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


def main(argv=None):
    from bw.config import PROTOCOLS, active_protocol
    ap = argparse.ArgumentParser(description="Seal the filled protocol: write its sha256 next to it (docs/protocol.sha256 or docs/phys-protocol.sha256).")
    ap.add_argument("protocol_file", nargs="?", help="must be the selected protocol file (default)")
    ap.add_argument("--protocol", choices=PROTOCOLS, default="car", help="which protocol to seal (default car)")
    a = ap.parse_args(argv)
    protocol_path, seal_path = active_protocol(a.protocol)
    if a.protocol_file and Path(a.protocol_file).resolve() != protocol_path.resolve():
        ap.error(f"only {protocol_path} can be sealed with --protocol {a.protocol}; the guard hashes that file")
    try:
        print(seal(protocol_path, seal_path))
    except ValueError as e:
        raise SystemExit(str(e))


if __name__ == "__main__":
    main()
