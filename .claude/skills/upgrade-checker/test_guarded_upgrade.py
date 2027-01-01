"""Tests for guarded_upgrade.py's decisions: when it rolls back, and what it refuses. No cluster needed.

    python3 -m unittest discover -s .claude/skills/upgrade-checker
"""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import guarded_upgrade as g


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = 1_000_000.0
        self.applied = []
        self.patch(STATE=Path(tmp.name), log=lambda text: None,
                   argocd=mock.Mock(), kubectl=lambda *a, **k: self.applied.append(a),
                   saved_differs=lambda app, file: "", application=lambda app: {"status": {}})
        for name, fake in (("time", lambda: self.now), ("sleep", self.sleep)):
            p = mock.patch.object(g.time, name, fake)
            p.start()
            self.addCleanup(p.stop)
        self.prepare()

    def patch(self, **fakes):
        for name, fake in fakes.items():
            p = mock.patch.object(g, name, fake)
            p.start()
            self.addCleanup(p.stop)

    def sleep(self, seconds):
        self.now += seconds

    def prepare(self, **extra):
        g.path("cilium", "state").write_text(json.dumps({"version": "1.0.0", "at": self.now, **extra}))

    def work(self, sync=lambda app, target: [], health=lambda app, before: []):
        self.patch(sync_problems=sync, problems=health)
        self.started = self.now
        return g.work("cilium", "1.0.1")


class Work(Case):
    def test_good_upgrade_is_left_alone(self):
        self.assertEqual(self.work()["result"], "ok")
        self.assertEqual(self.applied, [])
        self.assertGreaterEqual(self.now - self.started, g.SOAK)

    def test_hooks_are_not_leftovers(self):
        self.patch(application=lambda app: {"status": {"resources": [
            {"kind": "Role", "name": "hook", "hook": True, "requiresPruning": True},
            {"kind": "Role", "name": "old", "status": "OutOfSync", "requiresPruning": True},
            {"kind": "Role", "name": "current", "status": "Synced"}]}})
        self.assertEqual(self.work()["left_to_prune"], ["Role/old"])

    def test_slow_start_is_not_a_failure(self):
        health = lambda app, before: ["starting"] if self.now < self.started + 120 else []
        self.assertEqual(self.work(health=health)["result"], "ok")
        self.assertEqual(self.applied, [])

    def test_bad_upgrade_rolls_back_in_time(self):
        when = []

        def health(app, before):
            if self.applied:
                when.append(self.now)
                return []
            return ["no traffic"]
        result = self.work(health=health)
        self.assertEqual((result["result"], result["why"]), ("rolled back", ["no traffic"]))
        self.assertIn("apply", self.applied[0])
        self.assertLessEqual(when[0] - self.started, g.SETTLE + 2 * g.POLL)

    def test_failed_sync_rolls_back(self):
        self.assertEqual(self.work(sync=lambda app, target: ["sync failed"])["result"], "rolled back")

    def test_unreachable_argocd_rolls_back(self):
        def sync(app, target):
            raise g.Failed("no API server")
        g.argocd.side_effect = g.Failed("no API server")
        self.assertEqual(self.work(sync=sync)["result"], "rolled back")

    def test_breaking_after_the_first_check_rolls_back(self):
        health = lambda app, before: [] if self.applied or self.now < self.started + g.SOAK else ["broke later"]
        self.assertEqual(self.work(health=health)["why"], ["broke later"])

    def test_one_dropped_packet_does_not_roll_back(self):
        seen = []

        def health(app, before):
            seen.append(1)
            return ["blip"] if len(seen) == 2 else []
        self.assertEqual(self.work(health=health)["result"], "ok")

    def test_rollback_keeps_trying(self):
        tries = []

        def kubectl(*args, **kw):
            tries.append(args)
            if len(tries) < 4:
                raise g.Failed("connection refused")
        self.patch(kubectl=kubectl)
        self.assertEqual(self.work(health=lambda app, before: [] if len(tries) > 3 else ["down"])["result"], "rolled back")

    def test_failed_rollback_says_so(self):
        result = self.work(health=lambda app, before: ["still down"])
        self.assertEqual((result["result"], result["problems_now"]), ("rollback failed", ["still down"]))

    def test_a_crash_still_leaves_a_verdict(self):
        self.patch(work=mock.Mock(side_effect=KeyError("oops")))
        g.cmd__work("cilium", "1.0.1")
        self.assertEqual(json.loads(g.path("cilium", "result").read_text())["result"], "crashed")


class Refusals(Case):
    def test_unprepared(self):
        g.path("cilium", "state").unlink()
        self.assertRaisesRegex(g.Failed, "isn't prepared", g.cmd_ready, "cilium")

    def test_stale(self):
        self.now += g.PREPARED_FOR + 1
        self.assertRaisesRegex(g.Failed, "too long ago", g.cmd_ready, "cilium")

    def test_used(self):
        g.path("cilium", "result").write_text("{}")
        self.assertRaisesRegex(g.Failed, "used already", g.cmd_ready, "cilium")

    def test_changed_diff(self):
        self.patch(read_diff=lambda app, target: ("", "bbb"))
        self.assertRaisesRegex(g.Failed, "diff has changed", g.cmd_sync, "cilium", "1.0.1", "aaa")

    def test_two_at_once(self):
        with g.lock("cilium"):
            self.assertRaisesRegex(g.Failed, "already running", g.cmd_sync, "cilium", "1.0.1", "aaa")
            self.assertRaisesRegex(g.Failed, "is running", g.cmd_prepare, "cilium")

    def test_matter_server_is_not_synced(self):
        self.assertRaisesRegex(g.Failed, "syncs by itself", g.cmd_sync, "matter-server", "1.0.1", "aaa")


class Manifests(unittest.TestCase):
    def test_secrets_are_never_saved(self):
        docs = g.without_secrets("---\nkind: ConfigMap\ndata:\n  x: |\n    ---\n    kind: Secret\n---\nkind: Secret\n---\nkind: Role\n")
        self.assertEqual([d.splitlines()[0] for d in docs], ["kind: ConfigMap", "kind: Role"])


class SyncProblems(Case):
    def status(self, phase="Succeeded", ran="2", compared="2", **resource):
        self.patch(application=lambda app: {"status": {
            "operationState": {"phase": phase, "syncResult": {"revisions": [ran, "abc"]}},
            "sync": {"revisions": [compared, "abc"]},
            "resources": [{"kind": "Role", "name": "x", **resource}] if resource else []}})
        return g.sync_problems("cilium", "2")

    def test_verdicts(self):
        self.assertEqual(self.status(), [])
        self.assertEqual(self.status(status="OutOfSync", requiresPruning=True), [])
        self.assertTrue(self.status(status="OutOfSync"))
        self.assertTrue(self.status(phase="Failed"))
        self.assertTrue(self.status(ran="1"))
        self.assertTrue(self.status(compared="1"))


if __name__ == "__main__":
    unittest.main()
