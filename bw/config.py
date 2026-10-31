"""Shared Meta Model API client setup. Key comes from $MODEL_API_KEY or the macOS Keychain."""
import os
import subprocess
from pathlib import Path

BASE_URL = "https://api.meta.ai/v1"
KEYCHAIN_SERVICE = "meta-model-api"
REPO = Path(__file__).resolve().parent.parent
PROTOCOL_PATH = REPO / "docs" / "walkaround-witness-protocol-v1.md"
SEAL_PATH = REPO / "docs" / "protocol.sha256"
PHYS_PROTOCOL_PATH = REPO / "docs" / "phys-protocol-v1.md"
PHYS_SEAL_PATH = REPO / "docs" / "phys-protocol.sha256"
GLOW_PROTOCOL_PATH = REPO / "docs" / "glow-protocol-v1.md"
GLOW_SEAL_PATH = REPO / "docs" / "glow-protocol.sha256"
PROTOCOLS = ("car", "phys", "glow")


def active_protocol(name: str | None = None) -> tuple[Path, Path]:
    """(protocol_path, seal_path) for `name` or $BW_PROTOCOL (default car). Read at call time."""
    name = name or os.environ.get("BW_PROTOCOL") or "car"
    if name == "car":
        return PROTOCOL_PATH, SEAL_PATH
    if name == "phys":
        return PHYS_PROTOCOL_PATH, PHYS_SEAL_PATH
    if name == "glow":
        return GLOW_PROTOCOL_PATH, GLOW_SEAL_PATH
    raise SystemExit(f"unknown BW_PROTOCOL {name!r}: allowed values are {', '.join(PROTOCOLS)}")


def require_seal() -> None:
    """No API client before the protocol is sealed (BW_UNSEALED=1 skips; probe and tests only)."""
    if os.environ.get("BW_UNSEALED") == "1":
        return
    from bw.seal import check_seal
    check_seal(*active_protocol())


def api_key() -> str:
    require_seal()
    key = os.environ.get("MODEL_API_KEY")
    if not key:
        try:
            key = subprocess.run(
                ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", os.environ.get("USER", ""), "-w"],
                capture_output=True, text=True, check=True, timeout=10,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            key = ""
    if not key:
        raise SystemExit(
            "no Meta Model API key: export MODEL_API_KEY or run\n"
            f'  security add-generic-password -s {KEYCHAIN_SERVICE} -a "$USER" -w'
        )
    return key


def client():
    from openai import OpenAI
    return OpenAI(base_url=BASE_URL, api_key=api_key())


def async_client():
    from openai import AsyncOpenAI
    return AsyncOpenAI(base_url=BASE_URL, api_key=api_key())
