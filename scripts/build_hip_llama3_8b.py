#!/usr/bin/env python3
"""
Disk-safe streaming shard-by-shard LoRA merger for Ollama:
  NousResearch/Meta-Llama-3-8B (ungated mirror of meta-llama/Meta-Llama-3-8B)
+ YixuanEvenXu/Llama-3-8B-HIP-adapter (CMU HIP, arXiv:2605.19516, r=128, alpha=128)

Downloads directly to a temp directory via httpx streaming (zero Hugging Face cache duplication
and no external curl dependency on Windows/Linux/macOS), deletes each raw shard BEFORE writing
the merged shard, imports into Ollama with quantization (int8 or int4), cleans up all temporary
files, and runs a smoke test.
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import torch
from safetensors.torch import load_file, save_file

ADAPT_BASE_URL = "https://huggingface.co/YixuanEvenXu/Llama-3-8B-HIP-adapter/resolve/main"
BASE_URL = "https://huggingface.co/NousResearch/Meta-Llama-3-8B/resolve/main"

META_FILES = [
    "config.json",
    "generation_config.json",
    "model.safetensors.index.json",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
]

SHARDS = [
    "model-00001-of-00004.safetensors",
    "model-00002-of-00004.safetensors",
    "model-00003-of-00004.safetensors",
    "model-00004-of-00004.safetensors",
]


def free_gb(path: Path) -> float:
    return shutil.disk_usage(path).free / (1024**3)


def _configure_stdio_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def download(url: str, dst: Path, retries: int = 3) -> None:
    timeout = httpx.Timeout(30.0, read=120.0)
    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        t0 = time.time()
        print(f"Downloading {dst.name} (attempt {attempt}/{retries}) ...", flush=True)
        try:
            with httpx.Client(follow_redirects=True, timeout=timeout) as client:
                with client.stream("GET", url) as resp:
                    resp.raise_for_status()
                    with dst.open("wb") as fh:
                        for chunk in resp.iter_bytes(chunk_size=8 * 1024 * 1024):
                            if chunk:
                                fh.write(chunk)
            sz = dst.stat().st_size
            print(f"  OK {dst.name}: {sz / 1e9:.2f} GB in {time.time() - t0:.1f}s", flush=True)
            return
        except Exception as exc:
            last_exc = exc
            dst.unlink(missing_ok=True)
            print(f"  WARN {dst.name} failed: {exc}", flush=True)
            if attempt < retries:
                time.sleep(2 * attempt)
    assert last_exc is not None
    raise last_exc


def main() -> None:
    parser = argparse.ArgumentParser(description="Build hip-llama3-8b Ollama model from CMU HIP adapter.")
    parser.add_argument("--quant", choices=("int8", "int4"), default="int8", help="Ollama quant type (int8 for 16GB+ RAM, int4 for 8-12GB RAM).")
    parser.add_argument("--model-name", default="hip-llama3-8b", help="Target Ollama model name.")
    parser.add_argument("--tmp-dir", default=tempfile.gettempdir(), help="Temporary directory for shard streaming.")
    parser.add_argument("--ollama-url", default=os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"))
    args = parser.parse_args()

    tmp_root = Path(args.tmp_dir).expanduser().resolve()
    min_free_gb = 22.0 if args.quant == "int8" else 19.0
    avail = free_gb(tmp_root)
    print(f"Temp dir: {tmp_root} ({avail:.1f} GiB free, recommended >= {min_free_gb:.0f} GiB)", flush=True)
    if avail < min_free_gb:
        print(
            f"ERROR: Not enough free disk space in {tmp_root}: {avail:.1f} GiB < {min_free_gb:.0f} GiB.\n"
            "Free space first or pass --tmp-dir pointing to a larger drive.",
            file=sys.stderr,
        )
        sys.exit(1)

    work_dir = Path(tempfile.mkdtemp(prefix="hip_llama3_build_", dir=str(tmp_root)))
    adapt_dir = work_dir / "adapter"
    merged_dir = work_dir / "merged"
    tmp_shard = work_dir / "shard.safetensors"
    modelfile = work_dir / "Modelfile"

    try:
        adapt_dir.mkdir(parents=True, exist_ok=True)
        merged_dir.mkdir(parents=True, exist_ok=True)
        t_all = time.time()

        for fn in ("adapter_config.json", "adapter_model.safetensors"):
            download(f"{ADAPT_BASE_URL}/{fn}", adapt_dir / fn)

        for fn in META_FILES:
            download(f"{BASE_URL}/{fn}", merged_dir / fn)

        acfg = json.loads((adapt_dir / "adapter_config.json").read_text(encoding="utf-8"))
        scale = float(acfg["lora_alpha"]) / float(acfg["r"])
        print(f"LoRA r={acfg['r']} alpha={acfg['lora_alpha']} -> scale={scale}", flush=True)

        print("Loading adapter weights into RAM ...", flush=True)
        adapt = load_file(str(adapt_dir / "adapter_model.safetensors"), device="cpu")
        lora_pairs: dict[str, tuple[torch.Tensor, torch.Tensor]] = {}
        for k in adapt:
            if k.endswith(".lora_A.weight"):
                prefix = k[: -len(".lora_A.weight")]
                bk = prefix + ".lora_B.weight"
                if bk not in adapt:
                    raise RuntimeError(f"Missing lora_B for {k}")
                base_name = prefix[len("base_model.model.") :] if prefix.startswith("base_model.model.") else prefix
                lora_pairs[base_name + ".weight"] = (adapt[k], adapt[bk])
        del adapt
        gc.collect()
        assert len(lora_pairs) == 224, f"Expected 224 LoRA pairs, got {len(lora_pairs)}"
        print(f"Indexed {len(lora_pairs)} LoRA pairs. Removing adapter file from disk.", flush=True)
        shutil.rmtree(adapt_dir, ignore_errors=True)

        applied_keys: set[str] = set()
        for si, sname in enumerate(SHARDS, 1):
            ts = time.time()
            print(f"\n=== Shard {si}/{len(SHARDS)}: {sname} ===", flush=True)
            download(f"{BASE_URL}/{sname}", tmp_shard)
            src_size = tmp_shard.stat().st_size
            tensors = load_file(str(tmp_shard), device="cpu")
            hits = 0
            for wk in list(tensors.keys()):
                if wk in lora_pairs:
                    la, lb = lora_pairs[wk]
                    w = tensors[wk]
                    tensors[wk] = (w.float() + (lb.float() @ la.float()) * scale).to(w.dtype).contiguous()
                    applied_keys.add(wk)
                    hits += 1
            tmp_shard.unlink(missing_ok=True)
            dst_path = merged_dir / sname
            print(f"  Merged {hits} tensors -> saving {dst_path.name} ...", flush=True)
            save_file(tensors, str(dst_path), metadata={"format": "pt"})
            dst_size = dst_path.stat().st_size
            if not (src_size * 0.98 < dst_size < src_size * 1.02):
                raise RuntimeError(f"Size mismatch for {sname}: src={src_size} dst={dst_size}")
            del tensors
            gc.collect()
            print(f"  Done shard {si} ({dst_size / 1e9:.2f} GB) in {time.time() - ts:.1f}s | free={free_gb(tmp_root):.1f} GiB", flush=True)

        missing = set(lora_pairs.keys()) - applied_keys
        if missing or len(applied_keys) != 224:
            raise RuntimeError(f"Expected 224 merged tensors, got {len(applied_keys)} (missing={sorted(missing)[:5]})")

        print(f"\nMERGE COMPLETE ({time.time() - t_all:.1f}s). Importing into Ollama as '{args.model_name}' (-q {args.quant}) ...", flush=True)
        merged_str = merged_dir.as_posix()
        from_line = f'FROM "{merged_str}"\n' if " " in merged_str else f"FROM {merged_str}\n"
        modelfile.write_text(from_line, encoding="utf-8")
        subprocess.run(
            ["ollama", "create", args.model_name, "-f", str(modelfile), "-q", args.quant],
            check=True,
        )
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)
        print(f"Cleaned temp dir. Free space: {free_gb(tmp_root):.1f} GiB", flush=True)

    print("\nRunning smoke test against Ollama ...", flush=True)
    prompt = (
        "<source_text>\n"
        "The meeting was scheduled for 9:00 a.m. on Tuesday to review the quarterly budget report. "
        "Half of the department attended in person while the remaining staff joined remotely.\n"
        "</source_text>\n\n<target_text>\n"
    )
    with httpx.Client(timeout=180.0) as client:
        resp = client.post(
            f"{args.ollama_url}/api/generate",
            json={
                "model": args.model_name,
                "prompt": prompt,
                "raw": True,
                "stream": False,
                "keep_alive": "1m",
                "options": {"temperature": 1.0, "top_p": 0.95, "stop": ["</target_text>"], "num_predict": 256},
            },
        )
        resp.raise_for_status()
        out = resp.json().get("response", "").strip()
    print("SMOKE OUTPUT:", out, flush=True)
    if len(out) < 20:
        raise RuntimeError(f"Smoke test output looks too short: {out!r}")
    print(f"\nSUCCESS: {args.model_name} ({args.quant}) is built and verified!", flush=True)


if __name__ == "__main__":
    _configure_stdio_utf8()
    main()
