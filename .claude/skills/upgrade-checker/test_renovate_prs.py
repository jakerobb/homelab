"""Tests for renovate_prs.py's lock file checks and holds. No network needed.

    python3 -m unittest discover -s .claude/skills/upgrade-checker
"""

import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import renovate_prs as r

NOW = datetime(2026, 12, 26, 9, 34, tzinfo=timezone.utc)


def lock(**packages):
    return json.dumps({"packages": {"": {"version": "1.0.0"}, **{
        f"node_modules/{name}": {"version": v} if isinstance(v, str) else v for name, v in packages.items()}}})


class TooNew(unittest.TestCase):
    def check(self, old, new, ages):
        def published(package):
            days = ages.get("@".join(package))
            return None if days is None else NOW - timedelta(days=days)
        with mock.patch.object(r, "published", published):
            return r.too_new(old, new, NOW)

    def test_young_version_is_reported_and_old_enough_one_is_not(self):
        self.assertEqual(self.check(lock(a="1.0.0", b="1.0.0"), lock(a="1.0.1", b="1.0.1"),
                                    {"a@1.0.1": 0.3, "b@1.0.1": 3.1}), ["a@1.0.1"])

    def test_young_version_we_already_have_is_fine(self):
        self.assertEqual(self.check(lock(a="1.0.1"), lock(a="1.0.1"), {"a@1.0.1": 0.3}), [])

    def test_unknown_age_is_reported(self):
        self.assertEqual(self.check(lock(), lock(a="1.0.0"), {}), ["a@1.0.0"])

    def test_nested_aliased_linked_and_bundled_packages(self):
        new = lock(**{"a/node_modules/@s/b": "2.0.0", "alias": {"name": "real", "version": "1.0.0"},
                      "here": {"version": "1.0.0", "link": True}, "inner": {"version": "1.0.0", "inBundle": True}})
        self.assertEqual(r.npm_versions(new), {("@s/b", "2.0.0"), ("real", "1.0.0")})

    def test_security_fixes_do_not_wait(self):
        with mock.patch.object(r, "gh_json", side_effect=AssertionError("should not look")):
            self.assertEqual(r.lock_file_problems("x", {"headRefName": "renovate/npm-vite-vulnerability"}), [])


class Downgrades(unittest.TestCase):
    def check(self, old, new, expected):
        self.assertEqual(r.downgrades(lock(**old), lock(**new)), expected)

    def test_lower_version_is_reported_and_higher_or_new_one_is_not(self):
        self.check({"a": "11.0.27", "b": "1.0.9"}, {"a": "11.0.23", "b": "1.0.10", "c": "1.0.0"},
                   ["a 11.0.27 -> 11.0.23"])

    def test_each_major_is_compared_with_itself(self):
        self.check({"a": "2.0.1", "x/node_modules/a": "1.0.0"}, {"a": "2.0.0", "x/node_modules/a": "1.0.1"},
                   ["a 2.0.1 -> 2.0.0"])

    def test_moving_a_copy_or_dropping_a_major_is_fine(self):
        self.check({"a": "2.0.0", "x/node_modules/a": "1.0.0"}, {"a": "1.0.0", "x/node_modules/a": "2.0.0"}, [])
        self.check({"a": "2.0.0", "x/node_modules/a": "1.0.0"}, {"a": "1.0.1"}, [])

    def test_going_back_a_major_is_reported(self):
        self.check({"a": "2.0.0"}, {"a": "1.9.0"}, ["a 2.0.0 -> 1.9.0"])

    def test_prereleases(self):
        self.check({"a": "1.0.0", "b": "1.0.0-rc.2"}, {"a": "1.0.0-rc.1", "b": "1.0.0-rc.10"},
                   ["a 1.0.0 -> 1.0.0-rc.1"])


class Automerge(unittest.TestCase):
    def evaluate(self, title="Lock file maintenance", labels=("automerge",), held=False, status=False):
        pr = {"number": 1, "title": title, "url": "", "state": "OPEN", "isDraft": False, "author": {"login": r.OWNER},
              "baseRefName": "main", "headRefName": "renovate/x", "headRefOid": "abc", "isCrossRepository": False,
              "labels": [{"name": x} for x in labels], "commits": [1], "mergeable": "MERGEABLE", "createdAt": "",
              "comments": [{"author": {"login": r.OWNER}, "body": r.MARKER.format("key")}] if held else [],
              "statusCheckRollup": [{"name": "ci", "conclusion": "SUCCESS"}]
              + ([{"context": r.HOLD_STATUS, "state": "FAILURE"}] if status else [])}
        with mock.patch.object(r, "read_diff", return_value=([], "normal", "key", [])), \
                mock.patch.object(r, "lock_file_problems", return_value=[]):
            return r.evaluate("x", pr), pr

    def test_automerge_prs_are_reviewed_except_our_own_images(self):
        self.assertEqual(self.evaluate()[0]["blockers"], [])
        self.assertEqual(self.evaluate(f"Update docker.io/{r.OWNER}/x Docker tag to v1")[0]["blockers"],
                         ["our own image, which Renovate merges itself"])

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


if __name__ == "__main__":
    unittest.main()
