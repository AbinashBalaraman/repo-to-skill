"""Public CLI contract: a local, non-executing preview of validated package bytes."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
FIXTURE = (
    PROJECT / "fixtures" / "agent-system" / "youtube-automation" / "expected" / "inventory.json"
)


class PackagePreviewTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.temporary = self.work / "temporary"
        self.temporary.mkdir()
        self.inventory = self.work / "inventory.json"
        self.data = json.loads(FIXTURE.read_bytes())
        self.save()

    def save(self):
        self.inventory.write_text(json.dumps(self.data), encoding="utf-8")

    def cli(self, action, *flags):
        return subprocess.run(
            [sys.executable, "-m", "r2s", action, self.inventory, *flags],
            cwd=self.work,
            env={
                **os.environ,
                "PYTHONPATH": str(PROJECT / "src"),
                "PYTHONDONTWRITEBYTECODE": "1",
                "TMPDIR": str(self.temporary),
                "TEMP": str(self.temporary),
                "TMP": str(self.temporary),
            },
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )

    def test_manifest_is_reproducible_and_matches_every_installed_byte(self):
        before = set(self.work.iterdir())
        one = self.cli("preview", "--json")
        two = self.cli("preview", "--json")
        self.assertEqual(one.returncode, 0, one.stderr)
        self.assertEqual(one.stdout, two.stdout)
        self.assertEqual(before, set(self.work.iterdir()))
        self.assertEqual(list(self.temporary.iterdir()), [])
        result = json.loads(one.stdout)
        self.assertEqual(result["format"], "r2s.preview.v1")
        self.assertEqual(result["operations"], sum(result["bindings"].values()))
        self.assertTrue(result["deferred_gates"])
        emitted = self.cli("convert", "--emit", "skills")
        self.assertEqual(emitted.returncode, 0, emitted.stderr)
        root = self.work / "skills" / result["skill"]
        entries = []
        for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
            if path.is_file():
                data = path.read_bytes()
                entries.append(
                    {
                        "path": path.relative_to(root).as_posix(),
                        "bytes": len(data),
                        "sha256": hashlib.sha256(data).hexdigest(),
                    }
                )
        self.assertEqual(result["files"], entries)
        self.assertNotEqual(self.cli("preview", "--json", "--profile", "full").stdout, one.stdout)
        self.assertIn("No package installed", self.cli("preview").stdout)

    def test_draft_preview_neither_promotes_nor_modifies_the_inventory(self):
        self.data["inventory_status"] = "draft"
        self.save()
        before = self.inventory.read_bytes()
        refused = self.cli("preview", "--json")
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(refused.stdout, "")
        preview = self.cli("preview", "--accept-unreviewed", "--json")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertEqual(json.loads(preview.stdout)["inventory_status"], "accepted-unreviewed")
        self.assertEqual(self.inventory.read_bytes(), before)

    def test_failed_secret_check_reports_location_not_content_and_installs_nothing(self):
        # Public AWS documentation example; specifically recognised by the bundled scanner.
        marker = "AKIA" + "IOSFODNN7EXAMPLE"
        self.data["operations"][0]["evidence"][0]["detail"] = marker
        self.save()
        for action, flags in [("preview", ("--json",)), ("convert", ("--emit", "skills"))]:
            with self.subTest(action=action):
                failed = self.cli(action, *flags)
                self.assertNotEqual(failed.returncode, 0)
                self.assertNotIn(marker, failed.stdout + failed.stderr)
                self.assertIn("references/bindings.md:", failed.stderr)
                self.assertEqual(failed.stdout, "")
        self.assertEqual(list((self.work / "skills").iterdir()), [])
        self.assertEqual(list(self.temporary.iterdir()), [])

    def test_large_package_keeps_all_rows_and_human_gates_in_linked_references(self):
        template = self.data["operations"][0]
        self.data["operations"] = [
            {
                **template,
                "id": f"step-{index}",
                "requires": ["video.generate"],
                "stand_in": None,
                "optional": False,
                "gate": ["privacy"],
                "gate_confidence": "high",
            }
            for index in range(600)
        ]
        self.save()
        result = self.cli("convert", "--emit", "skills")
        self.assertEqual(result.returncode, 0, result.stderr)
        [pkg] = (self.work / "skills").iterdir()
        main = (pkg / "SKILL.md").read_text(encoding="utf-8")
        bindings = (pkg / "references" / "bindings.md").read_text(encoding="utf-8")
        blocked = (pkg / "references" / "blocked.md").read_text(encoding="utf-8")
        self.assertLess(len(main.splitlines()), 100)
        self.assertIn("Deferred gate classes: privacy", main)
        self.assertIn("(references/blocked.md)", main)
        self.assertEqual(bindings.count("deferred: privacy"), 600)
        self.assertEqual(blocked.count("Do not proceed."), 600)
        for index in range(600):
            self.assertIn(f"| `step-{index}` |", bindings)

    def test_existing_package_is_preserved_when_emitting(self):
        preview = self.cli("preview", "--json")
        destination = self.work / "skills" / json.loads(preview.stdout)["skill"]
        destination.mkdir(parents=True)
        keep = destination / "user-note.txt"
        keep.write_bytes(b"user edit")
        refused = self.cli("convert", "--emit", "skills")
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(list(destination.iterdir()), [keep])
        self.assertEqual(keep.read_bytes(), b"user edit")
        self.assertEqual(list(destination.parent.iterdir()), [destination])

    def test_evidence_preserves_content_as_data_not_markdown(self):
        detail = "Two lines of notes:\n# Next section\n```"
        self.data["operations"][0]["evidence"][0]["detail"] = detail
        self.data["source"]["sha"] = "01234567"
        self.save()
        result = self.cli("convert", "--emit", "skills")
        self.assertEqual(result.returncode, 0, result.stderr)
        [package] = (self.work / "skills").iterdir()
        bindings = (package / "references" / "bindings.md").read_text(encoding="utf-8")
        self.assertNotIn("\n# Next section", bindings)
        records = [json.loads(line) for line in bindings.splitlines() if line.startswith("    {")]
        self.assertIn(detail, [r.get("detail") for r in records])
        self.assertIn('source_sha: "01234567"', (package / "SKILL.md").read_text(encoding="utf-8"))

    def test_invalid_inputs_exit_without_tracebacks_or_packages(self):
        for data in (
            None,
            {"source": []},
            {**self.data, "source": {"kind": "git", "url": []}},
            {**self.data, "source": {"kind": "git", "url": "https://example.org/r?ref=main"}},
        ):
            self.inventory.write_text(json.dumps(data), encoding="utf-8")
            failed = self.cli("preview", "--json")
            self.assertNotEqual(failed.returncode, 0)
            self.assertNotIn("Traceback", failed.stderr)
            self.assertEqual(failed.stdout, "")
            self.assertEqual(list(self.temporary.iterdir()), [])
