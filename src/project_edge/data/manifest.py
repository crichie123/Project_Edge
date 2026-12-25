"""Append-only data manifests (spec §3.6). One JSON object per line, committed to Git."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

SCHEMA_VERSION = 1


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class Manifest:
    path: Path
    root: Path  # file paths in entries are stored relative to this

    def record(self, file_path: Path, **fields) -> dict:
        entry = {
            "file_path": file_path.resolve().relative_to(self.root.resolve()).as_posix(),
            "sha256": fields.pop("sha256", None) or sha256_file(file_path),
            "recorded_at": utc_now(),
            "schema_version": SCHEMA_VERSION,
            **fields,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, sort_keys=True, default=str) + "\n")
        return entry

    def entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        with open(self.path, encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def verify(self) -> list[str]:
        """Return problems: missing files or checksum mismatches (latest entry per file wins)."""
        latest = {e["file_path"]: e for e in self.entries()}
        problems = []
        for rel, e in latest.items():
            p = self.root / rel
            if not p.exists():
                problems.append(f"missing: {rel}")
            elif sha256_file(p) != e["sha256"]:
                problems.append(f"checksum mismatch: {rel}")
        return problems
