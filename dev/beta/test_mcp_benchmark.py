"""The live probe runs on Linux. These tests cover its control and metric semantics."""
import unittest

if __package__:
    from . import mcp_benchmark as bench
else:
    import mcp_benchmark as bench


class BenchmarkTests(unittest.TestCase):
    def test_nearest_rank_uses_the_maximum_with_five_samples(self):
        self.assertEqual(bench.statistics([4, 1, 10, 2, 3]), {"p50": 3, "p95": 10})
        self.assertEqual(bench.statistics(list(range(1, 21))), {"p50": 10.5, "p95": 19})

    def test_fixed_and_shared_sessions_submit_every_request_before_waiting(self):
        sent = []

        class Client:
            def submit(self, method, params):
                sent.append((self, method, params))
                return len(sent)

            def collect(self, ids):
                if len(sent) != 3:
                    raise ValueError("Collection began before all requests were submitted")
                return [sent[i - 1][2] for i in ids]

        shared = Client()
        for group in ([Client() for _ in range(3)], [Client()] * 3, [shared, Client(), shared]):
            sent.clear()
            self.assertEqual(bench.batch(group, "tools/call", ["A", "B", "C"]), ["A", "B", "C"])


if __name__ == "__main__":
    unittest.main()
