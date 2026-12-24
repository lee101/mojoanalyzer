from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass

DEFAULT = "nvidia"


@dataclass(frozen=True, slots=True)
class Gpu:
    """How one lane group (warp, wavefront) fetches global memory."""

    name: str
    lanes: int
    fetch: int
    row_walk: str = "not measured on this GPU"


NVIDIA = Gpu("nvidia", 32, 32, "measured on an RTX 5090: 1.2-1.4x slower at 64-128 floats a row, 2.7x from 256")
GPUS = {
    "nvidia": NVIDIA,
    "amd-mi300": Gpu("amd-mi300", 64, 128),
}


def parse_gpu(spec: str) -> Gpu:
    """A profile name, or `LANES:BYTES` for hardware without one, e.g. `64:128`."""
    if spec in GPUS:
        return GPUS[spec]
    lanes, _, fetch = spec.partition(":")
    if lanes.isdigit() and fetch.isdigit() and 1 <= int(lanes) <= 256 and 1 <= int(fetch) <= 4096:
        return Gpu(spec, int(lanes), int(fetch))
    raise ValueError(f"unknown gpu {spec!r}: use {', '.join(GPUS)} or LANES:BYTES")


def detect_gpu() -> str:
    """The profile for this machine's GPU, or the default when there is none we know."""
    if shutil.which("nvidia-smi") is None and (tool := shutil.which("rocminfo")):
        out = subprocess.run([tool], capture_output=True, text=True, check=False).stdout
        if "gfx942" in out or "gfx941" in out:
            return "amd-mi300"
    return DEFAULT
