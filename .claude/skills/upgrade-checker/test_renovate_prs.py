"""Tests for renovate_prs.py's npm release-age check. No network needed.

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
            self.assertEqual(r.release_age_problems("x", {"headRefName": "renovate/npm-vite-vulnerability"}), [])


if __name__ == "__main__":
    unittest.main()
