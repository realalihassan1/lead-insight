import threading
import unittest
from concurrent.futures import Future
from unittest.mock import patch

from discovery import engine
from discovery.geo import Area


class DiscoveryQuantityTests(unittest.TestCase):
    def test_target_limit_stops_sources_and_caps_partial_results(self):
        area = Area((0, 0, 1, 1), "test", "test")
        invoked = []

        def source(run, name, *args):
            invoked.append(name)
            n = run.source_limit or 3
            run.add([{
                "business_name": f"Business {i}", "provider_id": f"{name}:{i}",
                "source": name, "latitude": 0.25, "longitude": 0.25,
            } for i in range(n)])

        stop_event = threading.Event()
        snapshots = []
        def source_runner(run, *args):
            source(run, run.name)
            if len(run.records) >= 3:
                stop_event.set()
                snapshots.append({"leads": [{"id": i} for i in range(3)]})
            run.status = "partial" if run.should_stop() else "success"
            run.elapsed = 0.01

        with patch.object(engine.geo, "resolve_area", return_value=area), \
            patch.dict(engine.RUNNERS, {"Source A": (source_runner, lambda: 10)}), \
             patch.object(engine, "canonical_sources", return_value=["Source A"]), \
             patch.object(engine.concurrent.futures, "ThreadPoolExecutor", _ImmediateExecutor):
            merged, report = engine.discover("test", "US", "State", sources=["test"], partial=snapshots.append,
                                             quantity_enabled=True, limit=3)

        self.assertLessEqual(len(merged), 3)
        self.assertEqual(report["unique"], 3)
        self.assertTrue(all(len(item["leads"]) <= 3 for item in snapshots))
        self.assertEqual(invoked, ["Source A"])

    def test_maximum_mode_does_not_apply_target_cap(self):
        area = Area((0, 0, 1, 1), "test", "test")
        stop_event = threading.Event()
        def fill(run, *args):
            for i in range(5):
                run.add([{"business_name": f"Business {i}", "provider_id": f"source:{i}",
                          "source": "Source A", "latitude": 0.25 + i / 100, "longitude": 0.25}])
            run.status = "success"
            run.elapsed = 0.01
        with patch.object(engine.geo, "resolve_area", return_value=area), \
             patch.dict(engine.RUNNERS, {"Source A": (fill, lambda: 10)}), \
             patch.object(engine, "canonical_sources", return_value=["Source A"]), \
             patch.object(engine.concurrent.futures, "ThreadPoolExecutor", _ImmediateExecutor):
            result, report = engine.discover("test", "US", "State", sources=["test"], quantity_enabled=False, limit=2)
        self.assertEqual(len(result), 5)
        self.assertEqual(report["unique"], 5)


class _CompletedFuture:
    def __init__(self, result):
        self._result = result
    def done(self):
        return True
    def result(self):
        return self._result


class _ImmediateExecutor:
    def __init__(self, *args, **kwargs):
        pass
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def submit(self, fn, *args):
        future = Future()
        future.set_result(fn(*args))
        return future
    def shutdown(self, **kwargs):
        return None


if __name__ == "__main__":
    unittest.main()
