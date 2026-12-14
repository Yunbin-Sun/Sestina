"""Supply minimized historical events to the frozen study in a temporary tree."""
from collections import Counter
import json
from pathlib import Path
import sys
from unittest.mock import patch

D = Path("experiments/validator_semantics_v1").resolve()
sys.path.insert(0, str(D))
import study
from study import cases


class HistoricalEvents:
    def __init__(self, path):
        self.pending = {}
        self.attempts = {}
        self.counts = Counter()
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                item = json.loads(line)
                source = item["source"]
                if source in self.pending:
                    raise ValueError("Duplicate historical event")
                self.pending[source] = item
                if "attempt" in item:
                    key = Path(source).with_name("result.json")
                    assert key not in self.attempts
                    assert Path(source).name == "attempt-%04d.jsonl" % item["attempt"]
                    self.attempts[key] = item["attempt"]
        assert len(self.pending) == 2120 and len(self.attempts) == 60

    def journal(self, row):
        item = self.pending.pop(row["source"])
        # This compares source identifiers. The full private journal is not shipped.
        assert item["source_hash"] == row["source_hash"]
        raw = item["raw"]
        assert isinstance(raw, str)
        assert (cases.digest(raw) if raw else "") == row["raw_sha"]
        if "goal" in item:
            self.counts["prefix"] += 1
            assert raw
            return raw, [dict(kind="workspace", goal=item["goal"],
                              first_screen={"controls": item["controls"]})]
        if not raw:
            assert set(item) == {"source", "source_hash", "raw"}
            self.counts["no_draft"] += 1
            return "", []
        self.counts["table_draft"] += 1
        return raw, [
            dict(kind="reset", first_screen_sha256=item["screen_hash"]),
            dict(kind="validation", version=1, **item["validation"]),
        ]


def main():
    events = HistoricalEvents(Path("fixtures/historical_events.jsonl"))
    read = cases.read

    def read_input(path):
        # Recover the selected M5 attempt in memory. Never open a runs/ path.
        if path.name == "result.json":
            return {"attempt": events.attempts.pop(path)}
        return read(path)

    assert not (D / "results").exists()
    out = Path("diagnostics")
    with patch.object(cases, "journal", events.journal), patch.object(cases, "read", read_input):
        study.run(out)
    assert not events.pending and not events.attempts
    assert events.counts == dict(prefix=89, table_draft=2029, no_draft=2)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable Python assertions")
    main()
