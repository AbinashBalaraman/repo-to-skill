"""End-to-end confirmation at the CLI boundary; no repository code is executed."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "fixtures/agent-system/youtube-automation/expected/inventory.json"
)


class ReviewCliTest(unittest.TestCase):
    def test_confirm_edit_preserve_and_preview(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            draft = json.loads(FIXTURE.read_text())
            draft["inventory_status"] = "draft"
            draft_path = root / "inventory.draft.json"
            output = root / "inventory.json"
            draft_path.write_text(json.dumps(draft))
            command = [sys.executable, "-m", "r2s.cli", "review", str(draft_path)]
            for answers in ("", "\n", "not-an-id\n", draft["operations"][0]["id"] + "\n"):
                r = subprocess.run(command, input=answers, capture_output=True, text=True)
                self.assertNotEqual(r.returncode, 0)
                self.assertFalse(output.exists())
            ids = "".join(op["id"] + "\n" for op in draft["operations"])
            r = subprocess.run(command, input=ids, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(
                json.loads(output.read_text()), {**draft, "inventory_status": "reviewed"}
            )
            self.assertEqual(json.loads(draft_path.read_text()), draft)
            r = subprocess.run(
                [sys.executable, "-m", "r2s.cli", "preview", str(output), "--profile", "bare"],
                capture_output=True,
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            output.write_text("keep this review")
            r = subprocess.run(command, input=ids, capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertEqual(output.read_text(), "keep this review")
