"""Tests for check_apps.py's comparisons. No network needed.

    python3 -m unittest discover -s .claude/skills/upgrade-checker
"""

import unittest

import check_apps as c


def pod(name, ready="True", restarts=0, kind="ReplicaSet", owner="app-5d4f8c7b9d", phase="Running", uid="u1"):
    return {"metadata": {"namespace": "ns", "name": name, "uid": uid, "ownerReferences": [{"kind": kind, "name": owner}]},
            "status": {"phase": phase, "conditions": [{"type": "Ready", "status": ready}],
                       "containerStatuses": [{"name": "main", "restartCount": restarts}]}}


class Pods(unittest.TestCase):
    def test_names_the_workload_not_the_pod(self):
        self.assertEqual(c.pod_problems([pod("app-5d4f8c7b9d-abcde", ready="False")])[0], {"pod of ns/app isn't ready"})

    def test_jobs_are_skipped(self):
        self.assertEqual(c.pod_problems([pod("job-1", ready="False", kind="Job", phase="Failed")]), (set(), {}))


class Compare(unittest.TestCase):
    def new(self, now, restarts=None, before=("old",), had=None):
        return c.new_problems({"problems": list(before), "restarts": had or {}}, set(now), restarts or {})

    def test_only_new_problems_are_reported(self):
        self.assertEqual(self.new({"old", "new"}), ["new"])

    def test_restarts(self):
        self.assertEqual(self.new([], {"ns/app/u1/main": 4}, had={"ns/app/u1/main": 4}), [])
        self.assertEqual(self.new([], {"ns/app/u1/main": 5}, had={"ns/app/u1/main": 4}),
                         ["ns/app (main) restarted 1 time(s)"])
        self.assertEqual(self.new([], {"ns/app/u2/main": 2}, had={"ns/app/u1/main": 4}),
                         ["ns/app (main) restarted 2 time(s)"])

    def test_waits_for_the_merged_version(self):
        self.assertEqual(c.not_deployed({"a": "1.2"}, {"a": ["v1.2"]}, set()), [])
        self.assertEqual(len(c.not_deployed({"a": "1.2"}, {"a": ["1.1"]}, set())), 1)
        self.assertEqual(c.not_deployed({"a": "1.2"}, {"a": ["1.2"]}, {"app a is Synced/Progressing"}),
                         ["app a is Synced/Progressing"])


if __name__ == "__main__":
    unittest.main()
