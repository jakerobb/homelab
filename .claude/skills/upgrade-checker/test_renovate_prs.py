"""Tests for renovate_prs.py's holds and reverts. No network needed.

    python3 -m unittest discover -s .claude/skills/upgrade-checker
"""

import unittest
from unittest import mock

import renovate_prs as r

class Automerge(unittest.TestCase):
    def evaluate(self, title="Lock file maintenance", labels=("automerge",), held=False, status=False, reverted=None):
        pr = {"number": 1, "title": title, "url": "", "state": "OPEN", "isDraft": False, "author": {"login": r.OWNER},
              "baseRefName": "main", "headRefName": "renovate/x", "headRefOid": "abc", "isCrossRepository": False,
              "labels": [{"name": x} for x in labels], "commits": [1], "mergeable": "MERGEABLE", "createdAt": "",
              "comments": [{"author": {"login": r.OWNER}, "body": r.MARKER.format("key")}] if held else [],
              "statusCheckRollup": [{"name": "ci", "conclusion": "SUCCESS"}]
              + ([{"context": r.HOLD_STATUS, "state": "FAILURE"}] if status else [])}
        with mock.patch.object(r, "read_diff", return_value=([], "normal", "key", [])), \
                mock.patch.object(r, "reverted_keys", return_value=reverted or {}):
            return r.evaluate("x", pr), pr

    def test_automerge_prs_are_reviewed_except_our_own_images(self):
        self.assertEqual(self.evaluate()[0]["blockers"], [])
        self.assertEqual(self.evaluate(f"Update docker.io/{r.OWNER}/x Docker tag to v1")[0]["blockers"],
                         ["our own image, which Renovate merges itself"])

    def test_a_reverted_version_is_not_merged_again(self):
        self.assertEqual(self.evaluate(reverted={"key": 7})[0]["blockers"],
                         ["this version was merged before and reverted (#7)"])
        self.assertEqual(self.evaluate(reverted={"other": 7})[0]["blockers"], [])

    def test_a_hold_that_lost_its_status_is_reported(self):
        again = "but Renovate can still merge it: run `hold` again"
        self.assertIn(again, self.evaluate(held=True)[0]["blockers"])
        self.assertNotIn(again, self.evaluate(held=True, status=True)[0]["blockers"])
        self.assertNotIn(again, self.evaluate(held=True, labels=())[0]["blockers"])

    def hold(self, **kwargs):
        result, pr = self.evaluate(**kwargs)
        with mock.patch.object(r, "evaluate", return_value=result), mock.patch.object(r, "load", return_value=pr), \
                mock.patch.object(r, "repos", return_value=["x"]), mock.patch.object(r, "gh") as gh, \
                mock.patch.object(r.Path, "read_text", return_value="why"), mock.patch("builtins.print"):
            r.cmd_hold("x", "1", "file")
        return [c.args[:2] for c in gh.call_args_list]

    def test_hold_posts_a_status_only_where_renovate_would_merge(self):
        status = ("api", f"repos/{r.OWNER}/x/statuses/abc")
        self.assertIn(status, self.hold())
        self.assertIn(("pr", "comment"), self.hold())
        self.assertEqual(self.hold(held=True), [status])
        self.assertNotIn(status, self.hold(labels=()))


class Revert(unittest.TestCase):
    BUMP = {"a.yaml": (["image: a:2"], ["image: a:1"])}
    UNDO = {"a.yaml": (["image: a:1"], ["image: a:2"])}

    def revert(self, diff=None, checks="SUCCESS", merged=(5,), was=("lint", "renovate/stability-days")):
        """Returns (the gh calls made, how it ended)."""
        calls = []

        def gh(*args, **_):
            calls.append(args[:3])
            return mock.Mock(stdout=f"https://github.com/{r.OWNER}/x/pull/6\n")

        def load(repo, number):
            done = ("pr", "merge", "6") in calls
            return {"url": "u", "state": "MERGED" if done else "OPEN", "commits": [1], "mergeable": "MERGEABLE",
                    "headRefOid": "abc", "statusCheckRollup": [{"name": "lint", "conclusion": checks}] if number == 6 else
                    [{"name": n, "conclusion": "SUCCESS"} for n in was]}
        with mock.patch.multiple(
                r, gh=gh, load=load, repos=lambda: ["x"], reverted_keys=lambda _: {}, CHECKS_TIME=0,
                merged_since=lambda *_: [{"number": n, "title": "Update a to 2"} for n in merged],
                read_diff=lambda *_: ([], "normal", "key", []),
                changes=lambda _, n: self.BUMP if n == 5 else diff or self.UNDO), \
                mock.patch.object(r.Path, "read_text", return_value="why"), mock.patch("builtins.print"), \
                mock.patch.object(r.time, "sleep"):
            try:
                r.cmd_revert("x", "5", "file")
                return calls, "ok"
            except SystemExit as e:
                return calls, str(e)

    def test_merges_the_exact_opposite_once_green(self):
        calls, end = self.revert()
        self.assertEqual(end, "ok")
        self.assertIn(("pr", "merge", "6"), calls)
        self.assertLess(calls.index(("pr", "comment", "5")), calls.index(("pr", "revert", "5")))

    def test_leaves_anything_else_open(self):
        for kwargs in ({"diff": {"a.yaml": (["image: a:0"], ["image: a:2"])}}, {"checks": "FAILURE"}, {"checks": "PENDING"},
                       {"was": ("lint", "e2e")}):
            calls, end = self.revert(**kwargs)
            self.assertIn("NOT merged", end)
            self.assertNotIn(("pr", "merge", "6"), calls)

    def test_refuses_what_was_not_just_merged(self):
        calls, end = self.revert(merged=())
        self.assertIn("REFUSED", end)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
