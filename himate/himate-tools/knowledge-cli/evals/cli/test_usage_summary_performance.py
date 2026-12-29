"""Regression guard for the local usage hot lists across destination partitions."""
from datetime import datetime, timezone
import importlib
from pathlib import Path
import sqlite3


def test_summary_groups_ten_thousand_cards_in_one_pass(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "runtime"))
    usage = importlib.import_module("himate_knowledge.usage")
    root, tool = tmp_path / "wifi", tmp_path / "tool"
    root.mkdir()
    tool.mkdir()
    (tool / ".install.json").write_text('{"package":"@himate/knowledge-cli"}')
    key = usage.root_key(root)
    now = datetime(2026, 12, 28, tzinfo=timezone.utc)
    with usage._writer(usage._store_path(root), tool, key) as db:
        db.execute("INSERT INTO usage_roots VALUES(?,?,?)", (key, now.isoformat(), 10000))
        db.executemany("INSERT INTO usage_cards VALUES(?,?,?,?,?,?)",
                       ((key, "2026-12-27", str(i), "original", 1, 0) for i in range(10000)))
        db.executemany("INSERT INTO usage_cards VALUES(?,?,?,?,?,?)", [
            (key + ":local", "2026-12-28", "0", "first", 3, 1),
            (key + ":target", "2026-12-28", "0", "latest", 4, 1),
            (key, "2026-12-01", "0", "old", 99, 99),
            ("other", "2026-12-28", "0", "foreign", 99, 99),
            (key, "2026-12-28", "7", "cited", 0, 4),
        ])

    # Bound SQLite work instead of relying on a wall-clock threshold on CI.
    ticks = 0
    connect = sqlite3.connect

    def progress():
        nonlocal ticks
        ticks += 1
        return ticks > 3000

    def tracked(*args, **kwargs):
        db = connect(*args, **kwargs)
        db.set_progress_handler(progress, 1000)
        return db

    monkeypatch.setattr(sqlite3, "connect", tracked)
    result = usage.summary(root, tool, {"include_card_counts": True, "limit": 1}, now=now)
    assert 0 < ticks <= 3000
    assert len(result["card_counts"]) == 10000
    assert result["rankings"]["reads"] == [
        {"card_id": "0", "title": "latest", "reads": 8, "citations": 2}]
    assert result["rankings"]["citations"] == [
        {"card_id": "7", "title": "cited", "reads": 1, "citations": 4}]
