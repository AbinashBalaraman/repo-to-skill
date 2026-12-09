"""M6: the emitter.

Turns a routed capability report into a portable Agent Skills package. This is the last
arrow in the chain:

    snapshot -> inventory.draft.json -> inventory.json -> report.json -> <skill>/

Design constraints that shape everything here:

  The skill declares its own capability profile. A skill that does not state its
  assumptions cannot fail loudly, so it fails silently. The profile block is the first
  thing in the body, not an appendix.

  Nothing is invented. Bindings come from `capability/router.py`, gates from the
  inventory, stand-ins from the curated catalog. The emitter formats; it does not decide.

  Repository code is never copied. Stand-ins live in the catalog precisely so that
  emitting a skill does not redistribute someone else's source.

  Deterministic. Same report in, byte-identical skill out -- the eval diffs emitted
  skills across revisions.
"""

import hashlib
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from ..capability import invariants, router
from ..capability import report as report_mod
from ..source.local import safe_metadata_url
from ..util.io import write_text
from ..validate import schema, secrets, spec
from . import references as references_mod
from . import skill_md


class EmitError(Exception):
    pass


@contextmanager
def _staged(inventory, profile, vocab, standins, accept_unreviewed=False, parent=None):
    """Build and check the exact bytes for both preview and installation."""
    if schema.validate_inventory(inventory, vocab, standins):
        raise EmitError("invalid inventory; run `r2s validate` for details")
    url = inventory["source"].get("url") or ""
    if not safe_metadata_url(url):
        raise EmitError(
            "use a plain source URL without credentials, query, fragment or control characters"
        )
    with TemporaryDirectory(prefix=".r2s-", dir=parent) as temporary:
        skill_dir, report, warnings = _render_package(
            inventory, profile, Path(temporary), vocab, standins, accept_unreviewed
        )
        # Check for credentials before reporting other diagnostics. Do not echo
        # the line, its neighbours, or any repository-supplied text.
        findings = secrets.scan_directory(skill_dir, strict=True)
        if findings:
            first = findings[0]
            raise EmitError(
                f"secret scan found {len(findings)} possible credential(s); "
                f"first: {first.path}:{first.line} ({first.kind}). No package installed."
            )
        failures = spec.validate_skill(skill_dir)
        failures += spec.validate_profile_declaration(
            (skill_dir / "SKILL.md").read_text(encoding="utf-8")
        )
        if failures:
            raise EmitError("package validation failed: " + "; ".join(failures))
        yield skill_dir, report, warnings


def emit_skill(inventory, profile, out_dir, vocab, standins, accept_unreviewed=False):
    """Install a validated package by a same-filesystem rename, never a partial copy."""
    parent = Path(out_dir)
    parent.mkdir(parents=True, exist_ok=True)
    with _staged(inventory, profile, vocab, standins, accept_unreviewed, parent) as result:
        staged, report, warnings = result
        destination = parent / staged.name
        if destination.is_symlink() or destination.exists():
            raise EmitError(
                f"destination already exists; choose a new output directory: {destination}"
            )
        # Once staged, only this rename makes the package visible to a harness.
        staged.rename(destination)
        return destination, report, warnings


def preview_skill(inventory, profile, vocab, standins, accept_unreviewed=False):
    """Return a reproducible manifest, not the contents of repo-derived evidence."""
    with _staged(inventory, profile, vocab, standins, accept_unreviewed) as result:
        staged, report, _ = result
        files = []
        for path in sorted(staged.rglob("*"), key=lambda p: p.relative_to(staged).as_posix()):
            if path.is_file():
                data = path.read_bytes()
                files.append(
                    {
                        "path": path.relative_to(staged).as_posix(),
                        "bytes": len(data),
                        "sha256": hashlib.sha256(data).hexdigest(),
                    }
                )
        return {
            "format": "r2s.preview.v1",
            "skill": staged.name,
            "profile": profile.id,
            "inventory_status": report["inventory_status"],
            "operations": report["summary"]["operations"],
            "bindings": report["summary"]["bindings"],
            "gates": report["summary"]["gates"],
            "deferred_gates": report["summary"]["deferred_gates"],
            "files": files,
        }


def _render_package(inventory, profile, out_dir, vocab, standins, accept_unreviewed):
    status = inventory.get("inventory_status")
    warnings = []

    if status == "draft" and not accept_unreviewed:
        raise EmitError(
            "refusing to emit from a draft inventory. Review it first, or pass "
            "--accept-unreviewed to emit with the unreviewed status recorded in the "
            "skill."
        )
    if status == "draft":
        inventory = dict(inventory)
        inventory["inventory_status"] = "accepted-unreviewed"
        warnings.append(
            "emitted from an UNREVIEWED inventory. Every low-confidence operation is "
            "flagged inside the skill; treat the bindings as unconfirmed."
        )

    rows = router.resolve(inventory["operations"], profile, vocab, standins)
    summary = router.summarise(rows)
    invariant_failures = invariants.verify(inventory["operations"], rows, profile)

    # I7's emitter half: a gate deferred onto an ask-user operation must appear in the
    # question the skill asks. Without this the gate is reported as satisfied when it
    # was only deferred.
    blocked = [row for row in rows if row["binding"] == "ask-user"]
    questions = references_mod.build_questions(blocked)
    question_failures = invariants.check_deferred_questions(rows, questions)
    invariant_failures = list(invariant_failures) + list(question_failures)

    if invariant_failures:
        # Emitting a skill whose gates did not survive conversion would be the exact
        # failure this project exists to prevent.
        raise EmitError(
            "refusing to emit: gate-survival invariants failed.\n  "
            + "\n  ".join(invariant_failures)
        )

    skill_name = skill_md.package_name(inventory, profile)
    skill_dir = Path(out_dir) / skill_name

    (skill_dir / "references").mkdir(parents=True, exist_ok=True)

    frontmatter, body = skill_md.render(inventory, profile, rows, summary, warnings)
    write_text(skill_dir / "SKILL.md", frontmatter + "\n\n" + body + "\n")

    references_mod.write_all(
        skill_dir / "references", inventory, profile, rows, summary, questions, standins
    )

    # Only stand-in scripts that are actually used get a scripts/ directory.
    used_scripts = references_mod.write_scripts(skill_dir, rows, standins)
    if used_scripts:
        warnings.append(f"{len(used_scripts)} stand-in script(s) copied into scripts/")

    built = report_mod.build_report(inventory, profile, rows, summary, invariant_failures, warnings)
    return skill_dir, built, warnings
