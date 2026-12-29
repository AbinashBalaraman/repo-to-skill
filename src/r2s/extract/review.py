"""Review report generation.

The review tool *is* the labelling tool -- the same loop that produces goldens for the
eval is a product feature. So the report is ordered by what needs attention, never
alphabetically: low confidence first, then gates, then the rest. A reviewer who reads
only the top of this file has seen the parts most likely to be wrong.
"""

import hashlib
import json
from pathlib import Path

ATTENTION_ORDER = {"low": 0, "medium": 1, "high": 2, None: 3}


def _needs_attention(operation):
    if operation["confidence"] == "low":
        return True
    if operation.get("gate"):
        return True
    return operation["requires"] == ["external.call"]


def build_review(draft, warnings=None):
    warnings = warnings or []
    operations = list(draft["operations"])
    diagnostics = draft.get("diagnostics", {})

    ranked = sorted(
        operations,
        key=lambda o: (
            ATTENTION_ORDER.get(o["confidence"], 3),
            0 if o.get("gate") else 1,
            o["id"],
        ),
    )

    low = [o for o in operations if o["confidence"] == "low"]
    gated = [o for o in operations if o.get("gate")]
    placeholder = [o for o in operations if o["requires"] == ["external.call"]]

    lines = []
    lines.append("# Inventory review")
    lines.append("")
    source = draft.get("source") or {}
    lines.append(f"Source: `{source.get('url') or source.get('kind') or 'unknown'}`")
    if source.get("sha"):
        lines.append(f"Pinned: `{source['sha']}`")
    lines.append(
        f"Repo class: **{draft.get('repo_class')}** ({draft.get('repo_class_confidence')})"
    )
    lines.append(f"Status: **{draft.get('inventory_status')}**")
    lines.append(f"Operations: **{len(operations)}**")
    lines.append("")

    if diagnostics.get("class_evidence"):
        lines.append(
            "Class evidence: "
            + "; ".join(
                f"{src}: {detail}"
                for src, _, detail in [(e[0], e[1], e[2]) for e in diagnostics["class_evidence"]]
            )
        )
        lines.append("")

    if warnings:
        lines.append("## Warnings")
        lines.append("")
        for warning in warnings:
            lines.append(f"- {warning}")
        lines.append("")

    lines.append("## Needs attention")
    lines.append("")
    lines.append(f"- **{len(low)}** operation(s) at low confidence")
    lines.append(f"- **{len(gated)}** operation(s) carry gates")
    lines.append(
        f"- **{len(placeholder)}** operation(s) have no traced requirement "
        f"and hold `external.call` as a placeholder"
    )
    if diagnostics.get("unresolved_dependencies"):
        lines.append(
            f"- **{len(diagnostics['unresolved_dependencies'])}** dependency/ies "
            f"outside the catalog: "
            f"{', '.join(diagnostics['unresolved_dependencies'][:8])}"
        )
    lines.append("")

    lines.append("## Operations, most uncertain first")
    lines.append("")
    lines.append("| op | stage | effect | requires | gate | conf | evidence |")
    lines.append("|---|---|---|---|---|---|---|")
    for operation in ranked:
        gates = ", ".join(operation.get("gate") or []) or "-"
        requires = ", ".join(operation["requires"])
        sources = ", ".join(sorted({e["source"] for e in operation.get("evidence", [])}))
        lines.append(
            f"| `{operation['id']}` | {operation['stage']} | {operation['effect']} | "
            f"{requires} | {gates} | {operation['confidence']} | {sources} |"
        )
    lines.append("")

    lines.append("## How to confirm this inventory")
    lines.append("")
    lines.append(
        "Edit the draft JSON to produce `inventory.json`, then re-run the router "
        "against it. Confirmation is mandatory when the inventory contains any "
        "low-confidence operation, any `external.call` placeholder, or any "
        "unresolved dependency."
    )
    lines.append("")
    lines.append(
        "Re-extraction merges rather than clobbers: reviewed decisions win "
        "unless the underlying evidence changed."
    )
    return "\n".join(lines)


def _fingerprint(value):
    payload = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("ascii")).hexdigest()


def stamp_baseline(draft, root, scanned_root):
    """Keep an opaque source identity and hashes of the unedited extraction.

    Local source identity uses the directory, not a Git origin shared by several
    checkouts. Remote clones are temporary, so use their URL and requested package.
    Hashes are change detectors, not signatures or reviewer authentication.
    """
    source = draft["source"]
    resolved_root = Path(root).resolve()
    identity = source["url"] if source["kind"] == "git" else str(resolved_root)
    subdir = Path(scanned_root).resolve().relative_to(resolved_root).as_posix()
    draft["review_baseline"] = {
        "version": 1,
        "source_key": _fingerprint([source["kind"], identity, subdir]),
        "operations": {op["id"]: _fingerprint(op) for op in draft["operations"]},
    }


def merge_reviewed(draft, previous):
    """Carry forward human edits only when the source and extracted facts still match."""
    baseline = draft.get("review_baseline") or {}
    old = previous.get("review_baseline") or {}
    if (
        previous.get("inventory_status") != "reviewed"
        or not isinstance(old, dict)
        or old.get("version") != 1
        or not baseline.get("source_key")
        or old.get("source_key") != baseline["source_key"]
        or not isinstance(old.get("operations"), dict)
    ):
        return draft, ["No matching reviewed baseline; review this extraction from scratch."]

    previous_ops = {op["id"]: op for op in previous["operations"]}
    new_ids = set(baseline["operations"])
    changes = []
    merged = []
    for operation in draft["operations"]:
        key = operation["id"]
        if key in previous_ops and old["operations"].get(key) == baseline["operations"][key]:
            merged.append(previous_ops[key])
        else:
            merged.append(operation)
            changes.append(f"{'changed; review again' if key in previous_ops else 'new'}: {key}")
    changes.extend(f"removed: {key}" for key in sorted(previous_ops.keys() - new_ids))
    return {**draft, "inventory_status": "draft", "operations": merged}, changes
