"""Offline assertions on the two corpus generators and capped graph checks."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

if __package__:
    from .check import measure_graph
    from .generate import KNOWLEDGE, MANIFEST, card_path, frozen, generate, verify, write_files
else:
    from check import measure_graph
    from generate import KNOWLEDGE, MANIFEST, card_path, frozen, generate, verify, write_files


class PerformanceTest(unittest.TestCase):
    def test_complete_fingerprints(self):
        hashes = set()
        for version in ("v1", "v2"):
            files = frozen(version)
            self.assertEqual(len(files), 21003)
            hashes.add(json.loads(files[MANIFEST])["content_sha256"])
        self.assertEqual(len(hashes), 2)

    def test_cross_document_and_closing_links(self):
        local = generate(2, "v1")
        connected = generate(2, "v2")
        tenth = KNOWLEDGE / card_path(10, "rx-queue")
        last = KNOWLEDGE / card_path(20, "tx-budget")
        self.assertIn(b"/rx-queue/perf-card-00001.md", local[tenth])
        self.assertIn(b"/tx-budget/perf-card-00011.md", connected[tenth])
        self.assertIn(b"/rx-queue/perf-card-00001.md", connected[last])
        with self.assertRaises(ValueError):
            generate(2, "v3")

    def test_no_reuse_and_tamper_detection(self):
        files = generate(2, "v2")
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "corpus"
            write_files(root, files)
            verify(root, files)
            with self.assertRaises(FileExistsError):
                write_files(root, files)
            (root / KNOWLEDGE / card_path(10, "rx-queue")).write_text("changed", encoding="utf8")
            with self.assertRaises(ValueError):
                verify(root, files)

    def test_validate_graph_using_full_publish_even_when_display_is_capped(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "index.sqlite"
            conn = sqlite3.connect(db)
            conn.executescript("""
                CREATE TABLE panel_graph_nodes(id);
                CREATE TABLE panel_graph_edges(source, target, kind);
                INSERT INTO panel_graph_nodes VALUES ('a'),('b'),('c');
                INSERT INTO panel_graph_edges VALUES ('a','b','card'),('b','c','card');
            """)
            conn.close()
            row = {"node_count": 3, "edge_count": 2, "truncated": True,
                   "nodes": [{"id": "a"}, {"id": "b"}], "edges": [{"source": "a", "target": "b", "kind": "card"}]}
            self.assertEqual(measure_graph(db, row)["components"], 1)
            for mutation in [{"truncated": False}, {"nodes": [{"id": "a"}]}, {"edge_count": 1}]:
                with self.assertRaises(ValueError):
                    measure_graph(db, {**row, **mutation})


if __name__ == "__main__":
    unittest.main()
