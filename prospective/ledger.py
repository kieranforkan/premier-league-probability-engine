"""Append-only, hash-chained forecast records.

Each line stores the SHA-256 of the line before it, so editing, deleting or
reordering any past record breaks every later hash. LIVE, REPLAY and
EXPERIMENTAL forecasts are kept in separate files.
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

RECORDS = Path(__file__).resolve().parent / "records"
KINDS = ("live", "replay", "experimental", "odds")
GENESIS = "0" * 64


class LedgerError(Exception):
    pass


def digest(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def utc(text: str) -> datetime:
    t = datetime.fromisoformat(text)
    if t.tzinfo is None:
        raise LedgerError(f"Timestamp has no time zone: {text}")
    return t.astimezone(timezone.utc)


class Ledger:
    def __init__(self, kind: str, folder: Path = RECORDS):
        if kind not in KINDS:
            raise LedgerError(f"Unknown record type: {kind}")
        self.kind, self.path = kind, Path(folder) / f"{kind}.jsonl"

    def read(self) -> list:
        if not self.path.exists():
            return []
        return [json.loads(x) for x in self.path.read_text(encoding="utf-8").splitlines() if x]

    def verify(self) -> str:
        """Return the head hash, or raise if any record was changed, removed or reordered."""
        previous = GENESIS
        for i, r in enumerate(self.read()):
            body = {k: v for k, v in r.items() if k != "hash"}
            if r["sequence"] != i or r["previous"] != previous or digest(body) != r["hash"]:
                raise LedgerError(f"{self.path.name}: record {i} has been altered")
            previous = r["hash"]
        return previous

    def append(self, record: dict, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        previous, past = self.verify(), self.read()
        if self.kind == "live":
            self._check_live(record, past, now)
        body = {"sequence": len(past), "recorded_utc": now.isoformat(), **record, "previous": previous}
        body["hash"] = digest(body)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(body, ensure_ascii=False) + "\n")
        return body

    @staticmethod
    def _check_live(r: dict, past: list, now: datetime) -> None:
        kickoff, made = utc(r["kickoff_utc"]), utc(r["generated_utc"])
        if made >= kickoff:
            raise LedgerError("A forecast made at or after kickoff is a replay, not a live forecast")
        if made > now:
            raise LedgerError("Generation time is in the future")
        if now >= kickoff and not r.get("imported_from"):
            raise LedgerError("Kickoff has passed: this can only be recorded as a replay")
        if any(p["fixture"] == r["fixture"] and p["model_id"] == r["model_id"] for p in past):
            raise LedgerError(f"Fixture {r['fixture']} already has a live forecast. The first one stands")
        p = r["probabilities"]
        if set(p) != {"H", "D", "A"} or abs(sum(p.values()) - 1) > 1e-9 or min(p.values()) <= 0:
            raise LedgerError("Probabilities must be positive and sum to 1")
        for k in ("model_id", "model_sha256", "data_cutoff_utc", "results_known"):
            if k not in r:
                raise LedgerError(f"Missing field: {k}")


def append_only(old: str, new: str) -> bool:
    """True if every line of the old file is still present, unchanged and in the same place."""
    a, b = old.splitlines(), new.splitlines()
    return b[:len(a)] == a
