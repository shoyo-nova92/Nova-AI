# Browser search completion

## Scope update

The user confirmed that Brave did the search as expected. Treat this file as historical analysis. Browser execution, retries, and verification changes are out of scope for the voice work. The active requirement is for Nova to tell the user what it found. See the [voice plan](voice-and-conversation-plan.md).

## What happened on November 20

The local [session evidence](../logs/sessions/2026-11-20_16-48-55.932Z-1/evidence.jsonl), [planner replies](../logs/sessions/2026-11-20_16-48-55.932Z-1/planner), pasted terminal output, and Brave screenshot describe the same run, from 10:18:55 to 10:20:44 p.m. IST.

- Observation 1 failed because Nova Companion was disconnected. After the first retry, observation 3 listed tabs. Planner replies 3 and 4 both selected the same tab handle and observations 4 and 6 rejected it as stale. After another retry, observation 9 refreshed the list and planner reply 6 used a different session prefix for the same underlying tab ID. Selection succeeded. The journal establishes the handle mismatch at recovery, while the trigger for the earlier invalidation still needs reproduction.
- Observation 13 recorded Google navigation with `navigation_observed`. Observation 14 saw the Brave page titled “Amazon Nova Act API pricing free - Google Search.” Observation 15 captured readable text from the same page. Screenshot 3 shows a Google AI Overview and an AWS pricing result. The run did not open the AWS pricing page to verify directly.
- Planner reply 8 produced a substantive answer and cited observations 14 and 15. The runtime returned `NEEDS_USER` and printed an earlier tab error as the last issue. The run took about 109 seconds across eight planner calls and 16 actions. Planner time was about 58 seconds, with the last request about 100 KB on the wire.

## Why the answer was withheld

In [adaptive_runtime.cpp](../src/adaptive_runtime.cpp), the operation handler records a successful Companion effect in `companionEffect`. The final gate requires usable Companion evidence and an explicit citation of that effect ID when set. The successful navigation supplied observation 13. The planner cited the later DOM and OCR for the answer and omitted the navigation receipt. The unfinished provisional step produced a separate advisory. This is a completion-contract mismatch for a read-only research task with both navigation proof and answer evidence already available.

## Proposed changes

1. Replay this journal as a regression fixture. Add structured diagnostic reasons for failures of the evidence gate so future incidents identify the exact unmet requirement.
2. For read-only tasks, resolve navigation proof from trusted runtime state. Require the cited, successful DOM or OCR evidence to match the requested tab/document and follow the observed navigation. Preserve both the navigation receipt and content citations in the outcome. Keep existing verification for edits, submissions, and other external side effects.
3. Give the planner one targeted repair opportunity when usable answer evidence exists and the missing link can be repaired. For genuine evidence gaps, surface any supported finding with its source and uncertainty. Verify against the primary source when a claim such as pricing warrants it, or attribute the finding to the search result.
4. On stale tab selection, refresh the tab list once and rebind only when the intended tab is unambiguous. Repeated failures should expose the current blocker, with prior errors retained in the journal. Prefer a direct Google search when the requested outcome can be reached without inspecting an unrelated tab. Bound prompt growth by retaining a compact current state plus references to retrievable evidence.
5. for simple answersqeustions do close web after u got the answer and the specific "TAB" was not requested to be left opened or in use somehow. but answer u achived using ocr. it was good that nova go to browser to get the actual current information, but then it should reply with answer to the question proper way using new voice and conversation plan and hence close any stale memory eating things once not in use.

## Acceptance

Replay the original run and get an attributed answer without a third guidance prompt. Exercise reconnect, stale and ambiguous tabs, missing or mismatched content evidence, and a dispatched edit whose effect is unverified. Check that recovered failures disappear from the current user-facing status and remain available in the journal.
