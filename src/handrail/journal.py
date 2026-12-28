"""Append-only, hash-chained task journal (the audit trail)."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


GENESIS = "0" * 64


class Journal:
    """One JSON object per line, each entry chained to the previous hash."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._entries: list[dict] = []
        self._last = GENESIS
        self._seq = 0
        if self.path.exists():
            for raw in self.path.read_text(encoding="utf-8").splitlines():
                raw = raw.strip()
                if not raw:
                    continue
                entry = json.loads(raw)
                self._entries.append(entry)
                self._last = entry["hash"]
                self._seq = int(entry["seq"])

    def append(self, kind: str, **payload: Any) -> dict:
        self._seq += 1
        entry = {
            "seq": self._seq,
            "ts": round(time.time(), 3),
            "kind": kind,
            "payload": payload,
            "prev": self._last,
        }
        entry["hash"] = hashlib.sha256(canonical_json(entry).encode("utf-8")).hexdigest()
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self._entries.append(entry)
        self._last = entry["hash"]
        return entry

    @property
    def entries(self) -> list[dict]:
        return list(self._entries)

    def kinds(self) -> list[str]:
        return [entry["kind"] for entry in self._entries]

    def unresolved(self) -> list[dict]:
        """Intents that have no result, or an uncertain result not reconciled yet."""
        results: dict[int, dict] = {}
        reconciled: set[int] = set()
        for entry in self._entries:
            if entry["kind"] == "action.result":
                results[int(entry["payload"]["intent_seq"])] = entry["payload"]
            elif entry["kind"] == "reconcile.resolved":
                if entry["payload"].get("outcome_known"):
                    reconciled.add(int(entry["payload"]["intent_seq"]))
        open_intents = []
        for entry in self._entries:
            if entry["kind"] != "action.intent":
                continue
            seq = int(entry["seq"])
            if seq in reconciled:
                continue
            result = results.get(seq)
            if result is None or result.get("uncertain"):
                open_intents.append(entry)
        return open_intents


_MISSING = object()


def verify(path: str | Path) -> tuple[bool, str]:
    """Recompute the hash chain; return (ok, message)."""
    prev = GENESIS
    count = 0
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        return False, f"cannot read journal: {exc}"
    for line_no, raw in enumerate(lines, start=1):
        raw = raw.strip()
        if not raw:
            continue
        try:
            entry = json.loads(raw)
        except json.JSONDecodeError:
            return False, f"line {line_no}: not JSON"
        if not isinstance(entry, dict):
            return False, f"line {line_no}: not a journal entry object"
        if entry.get("prev") != prev:
            return False, f"line {line_no}: broken chain (prev hash mismatch)"
        body = {key: value for key, value in entry.items() if key != "hash"}
        expected = hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()
        if entry.get("hash") != expected:
            return False, f"line {line_no}: content hash mismatch"
        prev = entry["hash"]
        count += 1
    return True, f"{count} entries, chain intact"
