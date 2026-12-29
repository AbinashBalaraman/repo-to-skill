"""Exercise acquisition, review, portable package and per-profile report handoffs."""

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from r2s.extract.review import merge_reviewed, stamp_baseline

PROJECT = Path(__file__).resolve().parents[1]
FEED = PROJECT / "fixtures" / "cli-tool" / "feed-sync"
REVIEWED = (
    PROJECT / "fixtures" / "agent-system" / "youtube-automation" / "expected" / "inventory.json"
)


def command(cwd, *args):
    return subprocess.run(
        args,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=25,
        env={
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": str(PROJECT / "src"),
            "GIT_TERMINAL_PROMPT": "0",
        },
        check=False,
    )


class RefreshWorkflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.repo = self.work / "source"
        shutil.copytree(FEED, self.repo)

    def cli(self, *args):
        return command(self.work, sys.executable, "-m", "r2s", *args)

    def git(self, *args):
        result = command(
            self.repo,
            "git",
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "commit.gpgsign=false",
            *args,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_local_git_history_can_be_pinned_and_refreshed_without_network(self):
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-qm", "first fixture")
        first = self.git("rev-parse", "HEAD")
        (self.repo / "NOTES.md").write_text("Second fixture revision.\n", encoding="utf-8")
        self.git("add", "NOTES.md")
        self.git("commit", "-qm", "change fixture")
        head = self.git("rev-parse", "HEAD")
        out = self.work / "output"
        for flags, expected in [
            (("--sha", first), first),
            ((), head),
            (("--sha", head[:12]), head),
        ]:
            result = self.cli("extract", "--url", self.repo.as_uri(), "--out", str(out), *flags)
            self.assertEqual(result.returncode, 0, result.stderr)
            draft = json.loads((out / "inventory.draft.json").read_bytes())
            self.assertEqual(draft["source"]["sha"], expected)
            self.assertFalse(list(out.glob(".r2s-source-*")))
        self.assertFalse((out / "_src").exists())

    def test_leaf_output_does_not_feed_back_and_manual_review_is_preserved(self):
        out = self.repo / "my-output"
        result = self.cli("extract", str(self.repo), "--out", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        draft_path = out / "inventory.draft.json"
        original = draft_path.read_bytes()
        # Previous run's artifacts must not look like fresh source to the analyzer.
        (out / "generated.py").write_text(
            "import click\n@click.command()\ndef unrelated(): pass\n", encoding="utf-8"
        )
        self.assertEqual(self.cli("extract", str(self.repo), "--out", str(out)).returncode, 0)
        self.assertEqual(draft_path.read_bytes(), original)
        previous = json.loads(original)
        previous["inventory_status"] = "reviewed"
        previous["operations"][0]["name"] = "My human-readable label"
        review_path = out / "inventory.json"
        review_path.write_text(json.dumps(previous), encoding="utf-8")
        preserved = review_path.read_bytes()
        self.assertEqual(self.cli("extract", str(self.repo), "--out", str(out)).returncode, 0)
        merged = json.loads(draft_path.read_bytes())
        self.assertEqual(merged["operations"][0]["name"], "My human-readable label")
        self.assertEqual(merged["inventory_status"], "draft")
        self.assertEqual(review_path.read_bytes(), preserved)
        self.assertNotEqual(
            self.cli("extract", str(self.repo), "--sha", "abc1234", "--out", str(out)).returncode, 0
        )

    def test_equivalent_scan_paths_share_a_baseline_but_outside_paths_are_rejected(self):
        draft = {"source": {"kind": "local"}, "operations": []}
        stamp_baseline(draft, self.repo, self.repo)
        expected = draft["review_baseline"]
        stamp_baseline(draft, self.repo, self.repo / ".." / self.repo.name)
        self.assertEqual(draft["review_baseline"], expected)
        with self.assertRaises(ValueError):
            stamp_baseline(draft, self.repo, self.repo / "..")

    def test_stale_edits_same_line_different_facts_and_unrelated_reviews(self):
        draft = json.loads(REVIEWED.read_bytes())
        draft["inventory_status"] = "draft"
        draft["source"] = {"kind": "local", "url": None}
        stamp_baseline(draft, self.repo, self.repo)
        edited = copy.deepcopy(draft)
        edited["inventory_status"] = "reviewed"
        edited["operations"][0]["name"] = "Reviewer override"
        for field, value in [
            ("gate", ["spend"]),
            ("requires", ["file.read"]),
            (
                "evidence",
                [
                    {
                        "source": "traced",
                        "loc": edited["operations"][0]["evidence"][0]["loc"],
                        "detail": "Revised contract at same location",
                    }
                ],
            ),
        ]:
            with self.subTest(field=field):
                changed = copy.deepcopy(draft)
                changed["operations"][0][field] = value
                stamp_baseline(changed, self.repo, self.repo)
                result, changes = merge_reviewed(changed, edited)
                self.assertEqual(result["operations"][0], changed["operations"][0])
                self.assertTrue(any("review again" in reason for reason in changes))
        for previous in (
            {**edited, "inventory_status": "draft"},
            {**edited, "review_baseline": None},
        ):
            self.assertEqual(merge_reviewed(draft, previous)[0]["operations"], draft["operations"])
        changed = copy.deepcopy(draft)
        stamp_baseline(changed, self.work, self.work)
        self.assertEqual(merge_reviewed(changed, edited)[0]["operations"], changed["operations"])

    def test_multi_profile_reports_are_complete_not_last_profile_wins(self):
        out = self.work / "reports"
        result = self.cli("convert", str(REVIEWED), "--all", "--reports-dir", str(out))
        self.assertEqual(result.returncode, 0, result.stderr)
        profiles = {p.stem: json.loads(p.read_bytes()) for p in out.glob("*.json")}
        self.assertEqual(set(profiles), {"bare", "claude-code", "workbuddy", "full"})
        for pid, content in profiles.items():
            self.assertEqual(pid, content["profile"]["id"])
            self.assertTrue(content["invariants"]["passed"])
        legacy = self.work / "old-report.json"
        legacy.write_bytes(b"preserve me")
        refused = self.cli("convert", str(REVIEWED), "--all", "--json-out", str(legacy))
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(legacy.read_bytes(), b"preserve me")
