# Nova feature quality handoffs

This document records the handoff process defined by the four native role files
in `.cursor/agents/`. Those files remain the authority for each role.

1. **feature-adder** establishes observable outcomes, constraints, dependencies
   and acceptance evidence; implements a vertical slice and meaningful fixtures.
   Hand implementation, reproduction commands and unknowns to the identifier.
2. **feature-outlier-identifier** independently tests the public
   planner/executor boundary, records outliers and preserves failed/unknown/not-run
   results. Hand cases and raw evidence references to the resolver planner.
3. **feature-outlier-resolver-planner** traces first lost facts, distinguishes
   recovered historical failures from current risks, owns the triage ledger and
   writes a dependency-ordered resolution plan. Hand it to the implementer.
4. **feature-outlier-resolver-implementer** reproduces each planned issue, applies
   the smallest general repair, builds the executable and hands results back to
   the independent identifier. A planned fix is not resolved until independent
   rerun; triage disposition remains owned by the planner.

Use `logs/feature-quality/<feature>/` for the acceptance contract, `cases.jsonl`,
`log.md`, `resolution-plan.md`, a separate triage ledger, measured results and
`handoff.md`. Keep original session events/evidence immutable. Redact secrets and
avoid unrelated personal content. Existing reports are not overwritten to hide
failures; later results identify the repaired revision and reproduction command.

Separate deterministic replay, local HTTP provider fixtures, offline recognizer
audio, live model/provider tests and real hardware acceptance. Finite offline
samples do not establish universal model or microphone correctness. Never place
real calls, send messages or make consequential edits as a test. Preserve user
work and report executable locks and external configuration requirements.
