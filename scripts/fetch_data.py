"""Fetch, verify and vendor the public benchmark data this project uses.

Every upstream file is pinned to a commit and a sha256. The script refuses a
file whose hash does not match, so the vendored data can always be traced back
to one exact upstream version (see AUDIT.md for the evidence).

Usage:
    python scripts/fetch_data.py                 # download from GitHub, then build
    python scripts/fetch_data.py --cache DIR     # use (and fill) a local cache
    python scripts/fetch_data.py --check         # rebuild in memory, fail on drift

Outputs, all under src/agent_eval_harness/data/:
    bfcl/subset.jsonl, bfcl/tasks.jsonl, bfcl/LICENSE
    ops/tasks.jsonl                                  (synthetic, built from code)
    taubench/<model>-<domain>.jsonl, taubench/LICENSE (compact trajectories)
    pandalm/labels.jsonl, pandalm/LICENSE             (labels only, no text)
    MANIFEST.json                                     (sha256 + provenance)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agent_eval_harness.agreement import pandalm_label_rows  # noqa: E402
from agent_eval_harness.suites import tasks_to_jsonl  # noqa: E402
from agent_eval_harness.suites.bfcl import build_bfcl_tasks, select_subset  # noqa: E402
from agent_eval_harness.suites.ops_build import build_ops_tasks  # noqa: E402
from agent_eval_harness.taubench import compact_trajectory  # noqa: E402

DATA = ROOT / "src" / "agent_eval_harness" / "data"
GH = "https://raw.githubusercontent.com"
TAU_COMMIT = "59a200c6d575d595120f1cb70fea53cef0632f6b"
BFCL_COMMIT = "6ea57973c7a6097fd7c5915698c54c17c5b1b6c8"
PANDALM_COMMIT = "3871806e72b4832f815ecafd24d3503c73403f48"
BFCL_DIR = "berkeley-function-call-leaderboard/bfcl_eval/data"
TAU = f"{GH}/sierra-research/tau-bench/{TAU_COMMIT}"
BFCL = f"{GH}/ShishirPatil/gorilla/{BFCL_COMMIT}/{BFCL_DIR}"

SOURCES: dict[str, dict[str, str]] = {
    "taubench/gpt-4o-retail.json": {
        "url": f"{TAU}/historical_trajectories/gpt-4o-retail.json",
        "sha256": "df01707894836168ff0ec9616b0bf08f66c7e5afcf313e5fe4f7a2f5c2ec938b",
        "license": "MIT",
    },
    "taubench/gpt-4o-airline.json": {
        "url": f"{TAU}/historical_trajectories/gpt-4o-airline.json",
        "sha256": "e9e6c0297660c537f83d4fd9c476ce7a9a86ecd2784874b7bfc13be598e37bfa",
        "license": "MIT",
    },
    "taubench/sonnet-35-new-retail.json": {
        "url": f"{TAU}/historical_trajectories/sonnet-35-new-retail.json",
        "sha256": "0df526398e9d2720c32d340815cffb04fe8c4f8a61b1f4f84bf3bb558f760131",
        "license": "MIT",
    },
    "taubench/sonnet-35-new-airline.json": {
        "url": f"{TAU}/historical_trajectories/sonnet-35-new-airline.json",
        "sha256": "fe62fcd514b855b36f156dd4c3c7748597b392b006aff739b53337a9f3ba94d1",
        "license": "MIT",
    },
    "taubench/LICENSE": {
        "url": f"{TAU}/LICENSE",
        "sha256": "243d23d45b80122b5ac575586ccef352fdc9c45e6d7d2605449aca8a17478b42",
        "license": "MIT",
    },
    "bfcl/BFCL_v4_simple_python.json": {
        "url": f"{BFCL}/BFCL_v4_simple_python.json",
        "sha256": "82dd63ba502eb2520c6b5d1d9a5c4b590e03ff261565175561f6228a367d1991",
        "license": "Apache-2.0",
    },
    "bfcl/possible_answer.json": {
        "url": f"{BFCL}/possible_answer/BFCL_v4_simple_python.json",
        "sha256": "90cd5bc653690ee8e459b5b3f3fc9458606f7f3fcbf795bb51b7dc581f8c86dc",
        "license": "Apache-2.0",
    },
    "bfcl/LICENSE": {
        "url": f"{GH}/ShishirPatil/gorilla/{BFCL_COMMIT}/LICENSE",
        "sha256": "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4",
        "license": "Apache-2.0",
    },
    "pandalm/testset-v1.json": {
        "url": f"{GH}/WeOpenML/PandaLM/{PANDALM_COMMIT}/data/testset-v1.json",
        "sha256": "cc154f9067c7382d7ea86f8f246511a5e1ac87e1fddd845c5938d789505b07a4",
        "license": "Apache-2.0",
    },
    "pandalm/gpt-3.5-turbo-testset-v1.json": {
        "url": f"{GH}/WeOpenML/PandaLM/{PANDALM_COMMIT}/data/gpt-3.5-turbo-testset-v1.json",
        "sha256": "4c00aa7b3eeae504050a037422ba6f5b0a2ee041680f47bb77b8a4b549b128e3",
        "license": "Apache-2.0",
    },
    "pandalm/pandalm-7b-testset-v1.json": {
        "url": f"{GH}/WeOpenML/PandaLM/{PANDALM_COMMIT}/data/pandalm-7b-testset-v1.json",
        "sha256": "9a40b62a7bb2aa87ca77eb8bfcb51539b5a62f974ce91678d30e834d65ed0a7e",
        "license": "Apache-2.0",
    },
    "pandalm/LICENSE": {
        "url": f"{GH}/WeOpenML/PandaLM/{PANDALM_COMMIT}/LICENSE",
        "sha256": "4670bc86a291c1bf35e91e20da0cb534fc255c9f20c2ed6380e7538e8b421ba3",
        "license": "Apache-2.0",
    },
}
MAX_BYTES = 64 * 1024 * 1024
TAU_RUNS = [
    ("gpt-4o", "retail"),
    ("gpt-4o", "airline"),
    ("sonnet-35-new", "retail"),
    ("sonnet-35-new", "airline"),
]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fetch(key: str, cache: Path | None) -> bytes:
    """Return the bytes of one pinned source, from the cache or GitHub."""
    spec = SOURCES[key]
    cached = cache / key if cache else None
    if cached and cached.is_file():
        data = cached.read_bytes()
    else:
        url = spec["url"]
        if not url.startswith("https://raw.githubusercontent.com/"):
            raise SystemExit(f"refusing non-pinned URL {url}")
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise SystemExit(f"{key}: larger than {MAX_BYTES} bytes")
        if cached:
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_bytes(data)
    digest = sha256(data)
    if digest != spec["sha256"]:
        raise SystemExit(f"{key}: sha256 {digest} does not match pinned {spec['sha256']}")
    return data


def json_lines(data: bytes) -> list[Any]:
    text = data.decode("utf-8").strip()
    if text.startswith("["):
        loaded: list[Any] = json.loads(text)
        return loaded
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def dump_jsonl(rows: list[Any]) -> bytes:
    return "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows).encode(
        "utf-8"
    )


def build(cache: Path | None) -> dict[str, tuple[bytes, dict[str, str]]]:
    """Build every vendored file in memory: path -> (bytes, provenance)."""
    out: dict[str, tuple[bytes, dict[str, str]]] = {}

    def src(key: str) -> dict[str, str]:
        return {
            "source": SOURCES[key]["url"],
            "upstream_sha256": SOURCES[key]["sha256"],
            "license": SOURCES[key]["license"],
        }

    # BFCL: fixed 40-item subset, plus tasks built from it.
    questions = json_lines(fetch("bfcl/BFCL_v4_simple_python.json", cache))
    answers = json_lines(fetch("bfcl/possible_answer.json", cache))
    subset = select_subset(questions, answers)
    bfcl_prov = {
        **src("bfcl/BFCL_v4_simple_python.json"),
        "answers": SOURCES["bfcl/possible_answer.json"]["url"],
        "selection": "every 10th item, simple_python_0 to simple_python_390",
    }
    out["bfcl/subset.jsonl"] = (dump_jsonl(subset), bfcl_prov)
    out["bfcl/tasks.jsonl"] = (
        tasks_to_jsonl(build_bfcl_tasks(subset)).encode("utf-8"),
        {**bfcl_prov, "derived_by": "suites/bfcl.py build_bfcl_tasks"},
    )
    out["bfcl/LICENSE"] = (fetch("bfcl/LICENSE", cache), src("bfcl/LICENSE"))

    # Synthetic ops suite, built from code in this repository.
    out["ops/tasks.jsonl"] = (
        tasks_to_jsonl(build_ops_tasks()).encode("utf-8"),
        {"source": "synthetic, suites/ops_build.py", "license": "MIT"},
    )
    for name in ("ops/world.json", "ops/site.jsonl"):
        out[name] = (
            (DATA / name).read_bytes(),
            {"source": "synthetic, written for this repository", "license": "MIT"},
        )

    # tau-bench: compact trajectories (reward, tool calls, ground truth actions).
    for model, domain in TAU_RUNS:
        key = f"taubench/{model}-{domain}.json"
        records = json.loads(fetch(key, cache))
        rows = [compact_trajectory(r, model, domain) for r in records]
        out[f"taubench/{model}-{domain}.jsonl"] = (
            dump_jsonl(rows),
            {**src(key), "derived_by": "taubench.py compact_trajectory"},
        )
    out["taubench/LICENSE"] = (fetch("taubench/LICENSE", cache), src("taubench/LICENSE"))

    # PandaLM: human and judge labels only (no prompt or response text).
    rows = pandalm_label_rows(
        json.loads(fetch("pandalm/testset-v1.json", cache)),
        json.loads(fetch("pandalm/gpt-3.5-turbo-testset-v1.json", cache)),
        json.loads(fetch("pandalm/pandalm-7b-testset-v1.json", cache)),
    )
    out["pandalm/labels.jsonl"] = (
        dump_jsonl(rows),
        {
            **src("pandalm/testset-v1.json"),
            "judges": ", ".join(
                [
                    SOURCES["pandalm/gpt-3.5-turbo-testset-v1.json"]["url"],
                    SOURCES["pandalm/pandalm-7b-testset-v1.json"]["url"],
                ]
            ),
            "derived_by": "agreement.py pandalm_label_rows",
        },
    )
    out["pandalm/LICENSE"] = (fetch("pandalm/LICENSE", cache), src("pandalm/LICENSE"))
    return out


def manifest_bytes(files: dict[str, tuple[bytes, dict[str, str]]]) -> bytes:
    manifest = {
        "schema_version": 1,
        "note": "sha256 of every vendored data file; loading a suite refuses a mismatch.",
        "files": {
            rel: {"sha256": sha256(data), "bytes": len(data), **prov}
            for rel, (data, prov) in sorted(files.items())
        },
    }
    return (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", type=Path, help="local cache of upstream files")
    parser.add_argument("--check", action="store_true", help="fail if vendored data drifted")
    args = parser.parse_args(argv)
    files = build(args.cache)
    files_and_manifest = {rel: data for rel, (data, _) in files.items()}
    files_and_manifest["MANIFEST.json"] = manifest_bytes(files)
    drift = [
        rel
        for rel, data in files_and_manifest.items()
        if not (DATA / rel).is_file() or (DATA / rel).read_bytes() != data
    ]
    if args.check:
        for rel in drift:
            print(f"drift: {rel}")
        print("ok" if not drift else f"{len(drift)} file(s) drifted")
        return 1 if drift else 0
    for rel, data in files_and_manifest.items():
        path = DATA / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        print(f"wrote {rel} ({len(data)} bytes, sha256 {sha256(data)[:12]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
