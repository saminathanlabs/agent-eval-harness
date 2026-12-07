"""Suite registry and integrity checks.

Every vendored data file is listed in ``data/MANIFEST.json`` with its sha256.
Loading a suite verifies the hash first and refuses a file that does not match
(FR-01), so a silently edited task cannot change results.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from importlib import resources
from typing import Any

from agent_eval_harness.types import Task

SUITES: dict[str, str] = {"ops": "ops/tasks.jsonl", "bfcl": "bfcl/tasks.jsonl"}


class SuiteError(ValueError):
    """A suite is unknown, missing or fails its integrity check."""


@dataclass(frozen=True)
class Suite:
    name: str
    sha256: str
    tasks: tuple[Task, ...]


def data_path(relative: str) -> Any:
    return resources.files("agent_eval_harness").joinpath("data", *relative.split("/"))


def read_data_bytes(relative: str) -> bytes:
    path = data_path(relative)
    if not path.is_file():
        raise SuiteError(f"missing data file {relative}")
    data: bytes = path.read_bytes()
    return data


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_manifest() -> dict[str, Any]:
    manifest: dict[str, Any] = json.loads(read_data_bytes("MANIFEST.json"))
    return manifest


def verify_file(relative: str, manifest: dict[str, Any] | None = None) -> str:
    """Return the sha256 of a vendored file, raising ``SuiteError`` on mismatch."""
    manifest = manifest or load_manifest()
    entry = manifest["files"].get(relative)
    if entry is None:
        raise SuiteError(f"{relative} is not listed in MANIFEST.json")
    digest = sha256_bytes(read_data_bytes(relative))
    if digest != entry["sha256"]:
        raise SuiteError(f"{relative}: sha256 {digest} does not match manifest {entry['sha256']}")
    return digest


def verify_all() -> dict[str, str]:
    manifest = load_manifest()
    return {rel: verify_file(rel, manifest) for rel in sorted(manifest["files"])}


def parse_tasks(data: bytes) -> tuple[Task, ...]:
    tasks = []
    for number, line in enumerate(data.decode("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            tasks.append(Task.from_dict(json.loads(line)))
        except (ValueError, KeyError) as exc:
            raise SuiteError(f"line {number}: {exc}") from None
    ids = [t.id for t in tasks]
    if len(ids) != len(set(ids)):
        raise SuiteError("duplicate task ids")
    return tuple(tasks)


def load_suite(name: str, verify: bool = True) -> Suite:
    if name not in SUITES:
        raise SuiteError(f"unknown suite {name!r}; known: {sorted(SUITES)}")
    relative = SUITES[name]
    digest = verify_file(relative) if verify else sha256_bytes(read_data_bytes(relative))
    tasks = parse_tasks(read_data_bytes(relative))
    for task in tasks:
        if task.suite != name:
            raise SuiteError(f"task {task.id} belongs to suite {task.suite}, not {name}")
    return Suite(name=name, sha256=digest, tasks=tasks)


def tasks_to_jsonl(tasks: list[Task] | tuple[Task, ...]) -> str:
    return "".join(json.dumps(t.to_dict(), sort_keys=True, ensure_ascii=False) + "\n"
                   for t in tasks)
