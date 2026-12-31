#!/usr/bin/env python3
"""Pre-download all 9 offline neural AI detectors used by server.py for diagnostics."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

os.environ["HF_HUB_DISABLE_XET"] = "1"
os.environ.pop("HF_HUB_OFFLINE", None)

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BASE_IGNORE_PATTERNS: tuple[str, ...] = (
    "*.msgpack",
    "*.h5",
    "*.ot",
    "*.onnx",
    "onnx/*",
    "flax_*",
    "tf_*",
    "rust_*",
)

# Pinned verified commit SHAs and weight format metadata (RADAR & MAGE publish only pytorch_model.bin).
DETECTOR_SPECS: list[dict[str, Any]] = [
    {
        "repo_id": "GeorgeDrayson/modernbert-ai-detection-raid-mage",
        "revision": "e047d9c56f51a7e5c5ef5b0dd556f519bb9dd624",
        "has_safetensors": True,
    },
    {
        "repo_id": "yaful/MAGE",
        "revision": "0d82ca0fdf6ebef5babb813cc11bd8eb2552c846",
        "has_safetensors": False,
    },
    {
        "repo_id": "fakespot-ai/roberta-base-ai-text-detection-v1",
        "revision": "f9cdb14d1f8b105f597d80fa7b56f20c6ea0e9db",
        "has_safetensors": True,
    },
    {
        "repo_id": "desklib/ai-text-detector-v1.01",
        "revision": "5fdea974cd4287c61674951ec78803aa274e2fb7",
        "has_safetensors": True,
    },
    {
        "repo_id": "rasbt/ai-text-detector-modernbert",
        "revision": "a6efd4bf6ecd852f332b2569ae0f98cae13b7985",
        "has_safetensors": True,
    },
    {
        "repo_id": "TrustSafeAI/RADAR-Vicuna-7B",
        "revision": "4ff1f23a69a36aa1df47b0933be6279f1b896c9b",
        "has_safetensors": False,
    },
    {
        "repo_id": "yaya36095/xlm-roberta-text-detector",
        "revision": "67be71eab5c49f8ec2c1b8e0e224db48e50e91f3",
        "has_safetensors": True,
    },
    {
        "repo_id": "SuperAnnotate/ai-detector",
        "revision": "74b2b8580915c202607c09f64f8170eaa87a6a14",
        "has_safetensors": True,
    },
    {
        "repo_id": "openai-community/gpt2-medium",
        "revision": "6dcaa7a952f72f9298047fd5137cd6e4f05f41da",
        "has_safetensors": True,
    },
]

DETECTORS: list[str] = [spec["repo_id"] for spec in DETECTOR_SPECS]


def ignore_patterns_for(spec: dict[str, Any]) -> list[str]:
    """Skip pytorch_model.bin only when the repo publishes safetensors weights."""
    patterns = list(BASE_IGNORE_PATTERNS)
    if spec.get("has_safetensors", True):
        patterns.append("pytorch_model.bin")
    return patterns


def main() -> None:
    from huggingface_hub import snapshot_download

    for idx, spec in enumerate(DETECTOR_SPECS, 1):
        repo_id = spec["repo_id"]
        revision = spec["revision"]
        print(f"[{idx}/{len(DETECTOR_SPECS)}] Downloading {repo_id} @ {revision[:10]} ...", flush=True)
        snapshot_download(
            repo_id=repo_id,
            revision=revision,
            ignore_patterns=ignore_patterns_for(spec),
        )
        print(f"  OK {repo_id}", flush=True)

    print("\nVerifying offline loading (HF_HUB_OFFLINE=1) ...", flush=True)
    os.environ["HF_HUB_OFFLINE"] = "1"
    import server

    status = server.check_humanizer_status()
    print(status, flush=True)
    ready_count = status.count("READY")
    if ready_count != len(DETECTOR_SPECS):
        raise RuntimeError(f"Expected {len(DETECTOR_SPECS)}/{len(DETECTOR_SPECS)} READY detectors, got {ready_count}.")
    print(f"\nSUCCESS: {ready_count}/{len(DETECTOR_SPECS)} offline neural detectors READY!", flush=True)


if __name__ == "__main__":
    main()
