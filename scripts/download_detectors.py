#!/usr/bin/env python3
"""Pre-download all 9 offline neural AI detectors used by server.py for diagnostics."""
from __future__ import annotations

import os
import sys
from pathlib import Path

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

from huggingface_hub import snapshot_download

DETECTORS = [
    "GeorgeDrayson/modernbert-ai-detection-raid-mage",
    "yaful/MAGE",
    "fakespot-ai/roberta-base-ai-text-detection-v1",
    "desklib/ai-text-detector-v1.01",
    "rasbt/ai-text-detector-modernbert",
    "TrustSafeAI/RADAR-Vicuna-7B",
    "yaya36095/xlm-roberta-text-detector",
    "SuperAnnotate/ai-detector",
    "openai-community/gpt2-medium",
]


def main() -> None:
    for idx, repo_id in enumerate(DETECTORS, 1):
        print(f"[{idx}/{len(DETECTORS)}] Downloading {repo_id} ...", flush=True)
        snapshot_download(
            repo_id=repo_id,
            ignore_patterns=[
                "*.msgpack",
                "*.h5",
                "*.ot",
                "*.onnx",
                "onnx/*",
                "flax_*",
                "tf_*",
                "rust_*",
                "pytorch_model.bin",
            ],
        )
        print(f"  OK {repo_id}", flush=True)

    print("\nVerifying offline loading (HF_HUB_OFFLINE=1) ...", flush=True)
    os.environ["HF_HUB_OFFLINE"] = "1"
    import server

    status = server.check_humanizer_status()
    print(status, flush=True)
    ready_count = status.count("READY")
    if ready_count != len(DETECTORS):
        raise RuntimeError(f"Expected {len(DETECTORS)}/{len(DETECTORS)} READY detectors, got {ready_count}.")
    print(f"\nSUCCESS: {ready_count}/{len(DETECTORS)} offline neural detectors READY!", flush=True)


if __name__ == "__main__":
    main()
