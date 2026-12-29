# Conversion workflow audit

Scope: local and pinned Git inputs, reviewer handoff, profile routing, installed
CLI, and generated packages. This is a source and fixture audit, not a third-party
security certification or a claim that arbitrary project functionality transfers.

## Purpose and trust boundaries

The end user is a developer moving a repository's *capabilities*, not its entire
codebase, into an agent harness. A second user reviews what is inferred. The
package needs to say which operations the selected harness can perform, which
are degraded substitutes, and which must stop for a human. A generated
description is not proof of capability or authorization to act.

- **Observe:** source adapters and a bounded static snapshot feed manifests,
  declaration extractors, Python effect analysis, documentation signals and
  the bundled provider catalog. The source tree is data; no analyzed code needs
  to run. Absence of a trace is not proof of absence of an effect.
- **Decide:** draft JSON plus a review report let a person correct those
  observations. Routing is separate; it resolves a reviewed operation against
  a specific profile. The invariant checks ensure declared gates survive
  routing, not that the original observations were correct.
- **Deliver:** preview and emission share one writer and one set of checks.
  The machine-readable preview describes the exact bytes. Emission publishes
  a checked staging directory locally by rename. Stand-in execution and the
  MCP wrapper are separate, opt-in consumers; neither is part of preview.

## Findings and changes

| Workflow | Earlier failure | Design and evidence |
|---|---|---|
| Pin and refresh | Git checkout put the revision after the path separator; unpinned clones recorded no actual revision. A persistent clone blocked a second extraction in the same output directory. | Check out a verified commit on the revision side, record actual HEAD, clean the temporary clone. An offline two-commit Git test covers old full SHA, unpinned HEAD, resolvable short SHA, and repeated runs. A local directory cannot be relabelled as an arbitrary SHA. |
| Incremental review | Source identity and review status were not compared. Identical evidence *locations* could restore stale requirements or gates even when behavior changed at the same line. Artifacts beneath a source tree could themselves become evidence. | Scope decisions to source and subdirectory, fingerprint the initial machine observation per operation, reuse edits only for identical observed facts, exclude the output subtree. Tests cover revised requirements, gates and details at fixed locations, unrelated/legacy sources and untouched reviewer input. Fingerprints detect change; they are not signatures. |
| Compare harnesses | Multiple profiles repeatedly overwrote one JSON path. | A per-profile reports directory retains a complete input for each downstream consumer. An ambiguous single output path is rejected before a write. |
| Scale and inspect | A large, valid inventory failed emission because the main instructions repeated every operation. References could say “no evidence” even when evidence existed; gate confidence did not reach the renderers. | Use a compact main skill when the full view exceeds its budget; keep complete evidence, enforced/deferred gates and blocked questions in linked references. The stress test checks all 600 reference rows and all 600 human stops. Source-derived evidence remains quoted data. |
| Install | Validation after writing left a failed package where a harness could discover it. Existing files also make package comparisons ambiguous. | Stage the bytes privately and validate before rename. Preview computes the same file digests, without installing or executing operations. Tests compare every byte, preserve occupied destinations and reject a synthetic credential marker without printing the marker. |

## Verification and remaining limits

Run the entire unit suite plus the five-layer eval. The latter covers gate
survival, behavioral cases, emitted credential-pattern scans, format checks,
and determinism. Build a wheel and use its installed entry point outside the
checkout; an editable source install alone does not prove package data ships.

Relevant standards: [Git checkout](https://git-scm.com/docs/git-checkout)
distinguishes a commit selection from path selection. The [Agent Skills
specification](https://agentskills.io/specification) requires the metadata and
folder-name relationship and recommends progressive disclosure; the line/token
thresholds and stricter directory conventions here are r2s product checks.
[JSON](https://www.rfc-editor.org/rfc/rfc8259) strings allow a quoted,
single-line representation of evidence independent of Markdown interpretation.

A reviewer still has to inspect semantics, especially for non-Python languages.
Stable observations do not detect behavior that static extraction misses. A
local working tree may differ from HEAD, and moving a local checkout causes a
fresh review. Historical abbreviated SHAs not available in the shallow clone
need a full commit ID. References for very large inventories can still be large;
gates must be consulted before action, not treated as automatic enforcement.
Known-pattern secret detection is not a general credential guarantee.
