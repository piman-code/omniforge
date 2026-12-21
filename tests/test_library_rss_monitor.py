"""The owned RSS monitor rides out brief ps failures under load; a lasting one still stops."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from omniforge import convert as core, library_limits as limits

SOURCE = Path(limits.__file__).resolve().parents[1]
WEB_STATIC = SOURCE / 'omniforge' / 'web_static'

# The real monitor entry point with one substitution: a collector that fails
# on the planned calls the way an overloaded `ps` does (RssMonitorUnavailable
# after its one-second deadline) and otherwise measures the real tree.
FLAKY_MONITOR = r'''
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location('library_limits', sys.argv[1])
limits = importlib.util.module_from_spec(spec); spec.loader.exec_module(limits)
plan = json.loads(sys.argv[2])
if plan.get('grace') is not None: limits.COLLECTOR_GRACE_SECONDS = plan['grace']
calls = [0]
def flaky(pid, details=None):
    calls[0] += 1
    failing = calls[0] in plan['fail_calls'] or (plan.get('fail_from') is not None and calls[0] >= plan['fail_from'])
    if failing: raise limits.RssMonitorUnavailable('collect', error_type='TimeoutExpired', timeout_seconds=1)
    return limits.owned_rss(pid, details)
args = sys.argv[3:]
limits._monitor_worker(*(int(value) for value in args[1:5]), collector=flaky, **json.loads(args[5]))
'''


class RssMonitorStartupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='omniforge-rss-monitor-')).resolve()
        boundary = patch.object(core, 'PROJECT', self.root); boundary.start(); self.addCleanup(boundary.stop)
        self.queue = self.root / 'queue'

    def flaky_monitor(self, fail_calls=(), fail_from=None, grace=None):
        plan = json.dumps({'fail_calls': list(fail_calls), 'fail_from': fail_from, 'grace': grace})
        real = subprocess.Popen
        def spawn(args, **kw):
            if len(args) > 3 and args[3] == '--owned-rss-monitor':
                args = [sys.executable, '-B', '-c', FLAKY_MONITOR, limits.__file__, plan, *args[3:]]
            return real(args, **kw)
        return patch.object(limits.subprocess, 'Popen', spawn)

    def saved_record(self):
        return json.loads((self.queue / 'resource-observations' / 'run-001' / 'limits.json').read_text())

    def test_late_first_sample_arms_the_budget_instead_of_stopping(self):
        with self.flaky_monitor(fail_calls=[1, 2, 3]):
            with limits.memory_budget(self.queue, sample_seconds=.1) as record:
                pass
        self.assertIsNone(record['reason'])
        # A real ps may time out once more on a loaded Mac: a lower bound only.
        self.assertGreaterEqual(record['collector_retries'], 3)
        self.assertGreaterEqual(record['samples'], 1)
        self.assertNotIn('collector_error', record)

    def test_brief_mid_run_failures_are_retried(self):
        with self.flaky_monitor(fail_calls=[2, 3]):
            with limits.memory_budget(self.queue, sample_seconds=.1) as record:
                time.sleep(1.5)
        self.assertIsNone(record['reason'])
        self.assertGreaterEqual(record['collector_retries'], 2)
        self.assertGreaterEqual(record['samples'], 2)

    def test_budget_applies_from_the_first_successful_sample(self):
        with self.flaky_monitor(fail_calls=[1, 2]):
            with self.assertRaises(limits.MemoryBudgetExceeded) as caught:
                with limits.memory_budget(self.queue, threshold=1, sample_seconds=.1):
                    time.sleep(3)
        self.assertEqual(str(caught.exception), 'LIBRARY_MEMORY_BUDGET_EXCEEDED')
        record = self.saved_record()
        self.assertGreaterEqual(record['collector_retries'], 2)
        self.assertEqual(record['samples'], 1)

    def test_lasting_startup_failure_still_stops(self):
        started = time.monotonic()
        with self.flaky_monitor(fail_from=1, grace=1.0), patch.object(limits, 'COLLECTOR_GRACE_SECONDS', 1.0):
            with self.assertRaises(limits.MemoryBudgetExceeded) as caught:
                with limits.memory_budget(self.queue, sample_seconds=.1):
                    self.fail('an unmonitored body must never run')
        self.assertEqual(str(caught.exception), 'LIBRARY_RSS_MONITOR_UNAVAILABLE')
        self.assertLess(time.monotonic() - started, 8)
        record = self.saved_record()
        self.assertEqual(record['reason'], 'LIBRARY_RSS_MONITOR_UNAVAILABLE')
        self.assertEqual(record['collector_error']['phase'], 'collect')
        self.assertEqual(record['collector_error']['error_type'], 'TimeoutExpired')
        self.assertGreaterEqual(record['collector_retries'], 2)
        self.assertEqual(record['samples'], 0)

    def test_lasting_mid_run_failure_still_stops(self):
        with self.flaky_monitor(fail_from=2, grace=1.0), patch.object(limits, 'COLLECTOR_GRACE_SECONDS', 1.0):
            with self.assertRaises(limits.MemoryBudgetExceeded) as caught:
                with limits.memory_budget(self.queue, sample_seconds=.1):
                    deadline = time.monotonic() + 8
                    while time.monotonic() < deadline: time.sleep(.05)
        self.assertEqual(str(caught.exception), 'LIBRARY_RSS_MONITOR_UNAVAILABLE')
        record = self.saved_record()
        self.assertEqual(record['samples'], 1)
        self.assertEqual(record['collector_error']['phase'], 'collect')
        self.assertGreaterEqual(record['collector_retries'], 2)

    def test_a_stop_request_ends_the_startup_wait_early(self):
        from omniforge.process import Cancelled
        started = time.monotonic()
        stop_at = started + .5
        with self.flaky_monitor(fail_from=1):
            with self.assertRaises(Cancelled):
                with limits.memory_budget(self.queue, sample_seconds=.1, cancelled=lambda: time.monotonic() >= stop_at):
                    self.fail('an unmonitored body must never run')
        self.assertLess(time.monotonic() - started, 4)
        record = self.saved_record()
        self.assertIsNone(record['reason'])
        self.assertEqual(record['samples'], 0)
        self.assertGreaterEqual(record['collector_retries'], 1)

    def test_the_stop_keeps_its_korean_notice(self):
        for name in ('workspace.js', 'vault_sync.js'):
            text = (WEB_STATIC / name).read_text(encoding='utf-8')
            self.assertTrue(re.search(r"LIBRARY_RSS_MONITOR_UNAVAILABLE:\s*'[^']*[가-힣][^']*'", text), name)


if __name__ == '__main__':
    unittest.main()
