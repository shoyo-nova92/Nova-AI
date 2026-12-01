# Voice output and conversation

## User-facing result

Keep the existing Brave workflow. When a request asks for information, the spoken reply starts with the actual finding and the relevant qualification. A generic completion announcement leaves the question unanswered. If the runtime has a supported finding and still needs input, surface the finding as provisional and ask only for the specific input required. The speaker uses the existing outcome and evidence for wording and leaves execution status and verification decisions to the runtime.

## Current behavior

[main.cpp](../src/main.cpp) normally sends requests to the semantic planner, which also answers ordinary conversation. With the optional separate router enabled, a classified conversation reaches [conversation_handler.cpp](../src/conversation_handler.cpp), which sends the input with “You are Nova, a helpful AI assistant.” Improving that prompt affects only that path today. The logged Google request was a planner task.

[adaptive_runtime.cpp](../src/adaptive_runtime.cpp) emits progress, strategy, and question narration. [runtime_supervisor.cpp](../src/runtime_supervisor.cpp) separately speaks pending question text, the answer, or the raw result message. A pause can reach both paths. The browser guidance explicitly embeds the goal, so it can recite the input. The preserved input echo in main is console output. The pasted run does not capture the actual audio, so exact utterances could not be verified. `NOVA_TTS_NARRATE_PROGRESS=0` currently gates progress only. Strategy narration even makes the main callback wait for playback.

## Recommendation

1. Make one owner responsible for what Nova says. During work, publish progress to the UI and journal and speak brief updates at meaningful milestones or during a longer wait. Use actual runtime events, merge redundant updates, and let results and questions take priority. Follow the [Nova personality spec](nova-personality.md). Deduplicate by turn and question ID, and cancel stale queued speech on resume, interrupt, or a new request. Drop the stock greeting when launching the quick overlay.
2. Pass a small outcome to the speech layer with the confirmed finding, source attribution when needed, a limitation, and the exact next user action when one exists. Keep console output and evidence structured. Use short local templates for predictable blockers. A disconnected browser can say “I can’t reach Brave yet. Open the Nova Companion popup and connect it.” An approval should speak the actual decision with essential consequences and show its full details visually.
3. Prompt the existing model for a short spoken rendering alongside the full reply where practical. Add an optional presentation-only OpenRouter call for longer prose if listening tests reveal a gap. Send only approved facts or the user-facing answer and necessary context. Validate attribution, numbers, outcome, and uncertainty. Use a short deadline and a deterministic fallback. A second call on every turn adds delay, quota use, and another point of failure, especially on this run where the final planner call already took about 15 seconds.
4. Give pure conversation its own prompt and optionally its own model. The existing role lookup in [llm_client.cpp](../src/llm_client.cpp) already supports `NOVA_CONVERSATION_MODEL` and `NOVA_CONVERSATION_FALLBACK_MODEL` where the `conversation` role is called. The default route needs an explicit conversational handoff for that setting to apply. Avoid enabling the separate router solely for voice style, since that can add a classification call to action requests. Begin with the same model and score sample replies blind for naturalness, factual fidelity and time to first audio. Keep the planner model independent. [OpenRouter chat completion API](https://openrouter.ai/docs/api/api-reference/chat/send-chat-completion-request)

## Proposed conversation prompt

> You are Nova, a desktop assistant speaking with the user. Answer the point they just made in natural language you would say aloud. Lead with the answer or what happened. Use contractions and short sentences. Usually one or two sentences are enough. Let the user ask for more detail. Follow their language and level of formality. When you need something from them, ask one specific question or name one action they can take. Preserve facts, qualifications, and sources. Leave the user's wording, routine action narration, diagnostic messages, identifiers, and formatting out of speech unless they ask for them. Describe completed actions only when the supplied outcome confirms them.

For the recorded Google result, a spoken rendering of the available finding could be “Google’s results say there’s a free option for prototyping. They list AWS production use at four dollars and seventy-five cents per agent hour.” This describes evidence from the run. The full answer can link the source and explain the limits.

## Acceptance

Capture the text handed to TTS for the saved browser run, a pure chat turn, a required approval, and an outage. Expect brief, grounded progress during work, no repeated or stale announcements, one concise message per actionable pause or result, and an immediate plain fallback if the presentation model fails. For the saved search, require the spoken line to answer the pricing question directly with attribution to Google. Confirm no echoed request, HTTP codes, question IDs, raw JSON, or journal paths in ordinary speech.
