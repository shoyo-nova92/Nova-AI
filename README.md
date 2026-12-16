<div align="center">

# NOVA

**A Windows desktop assistant for natural-language tasks.**

C++20 runtime · Python browser and voice helpers · OpenRouter

[Setup](#setup) · [Requirements](#requirements) · [Voice input](#optional-voice-input) · [Configuration](#configuration) · [Troubleshooting](#troubleshooting)

</div>

---

NOVA turns typed or spoken requests into desktop actions. It can work with local files, launch and control applications, and interact with websites through an existing connected browser session. An OpenRouter language model interprets requests and plans actions; the Windows runtime executes them and reports the result.

## What you can do

- Create, find, move, and edit local files and folders.
- Launch applications and perform keyboard and mouse actions.
- Interact with granted websites in your everyday Brave profile with [Nova Companion](docs/nova-companion.md).
- Enter requests in the console, or use the included **“Hey Nova”** wakeword model with optional GPU speech recognition.
- Enable spoken replies, read shared Notion pages, or schedule reminders with optional Twring calls.

NOVA is a source-built Windows application. Model availability, website behavior, and local permissions affect which requests succeed. Review actions before using it with important files or signed-in services.

## Requirements

For the initial **text-input setup**:

- **64-bit Windows 10 or Windows 11.** Linux and macOS are not supported by this runtime.
- **Git for Windows** and an internet connection.
- **MSYS2 UCRT64**, with GCC supporting C++20, CMake 3.20+, Ninja, libcurl, and nlohmann/json. Installation commands are below.
- **64-bit CPython 3.13**, the Python version used by the current environment. Use the Windows Python installer, rather than MSYS2 Python, for `.venv-win`.
- **An OpenRouter API key**, with access to the model you choose. Provider limits and charges depend on your account and model.
- **Brave with Nova Companion** for everyday browser tasks. DevTools attachment and a separate persistent profile remain explicit alternatives.

Voice input additionally requires a microphone, an NVIDIA GPU with enough available VRAM for Whisper **large-v3**, a compatible NVIDIA driver, and the CUDA 12/cuDNN 9 runtime libraries listed in the voice requirements. The current voice helper uses CUDA and float16; it has no CPU fallback. Text input does not require a GPU or the voice dependencies.

## Setup

### 1. Install the build tools

Install [Git for Windows](https://git-scm.com/downloads/win), [Python for Windows](https://www.python.org/downloads/windows/), and [MSYS2](https://www.msys2.org/).

Open **MSYS2 UCRT64** from the Start menu. Update its packages:

```bash
pacman -Syu
```

If the update closes the terminal, reopen **MSYS2 UCRT64** and run the update again. Then install the native Windows build dependencies:

```bash
pacman -S --needed mingw-w64-ucrt-x86_64-gcc mingw-w64-ucrt-x86_64-cmake mingw-w64-ucrt-x86_64-ninja mingw-w64-ucrt-x86_64-curl mingw-w64-ucrt-x86_64-nlohmann-json
```

Use packages from the same UCRT64 environment. See the [MSYS2 CMake guide](https://www.msys2.org/docs/cmake/) for details.

### 2. Clone NOVA and install Python requirements

Open **PowerShell**. All remaining commands run there, from the repository root:

```powershell
git clone https://github.com/shoyo-nova92/Nova-AI.git
Set-Location Nova-AI
py -3.13 -m venv .venv-win
.\.venv-win\Scripts\python.exe -m pip install --upgrade pip
.\.venv-win\Scripts\python.exe -m pip install -r python\requirements.txt
```

The `.venv-win` name is required by the runtime. Environment activation is unnecessary because the commands use its Python executable directly. The core requirements install the Nova Companion bridge, Playwright for the optional legacy browser modes, and timezone data.

### 3. Configure your credentials

For a fresh clone, copy the examples:

```powershell
Copy-Item .env.example .env
Copy-Item config\personal_sources.example.json config\personal_sources.json
notepad .env
```

Set your own key in `.env`:

```dotenv
OPENROUTER_API_KEY=your_openrouter_api_key
NOVA_TTS_ENABLED=0
```

The key shown above is a placeholder. Get your actual key from [OpenRouter](https://openrouter.ai/settings/keys). If needed, set `NOVA_MODEL` to an available model ID from the [OpenRouter model catalog](https://openrouter.ai/models). The built-in default is defined in `src/llm_client.cpp`; access to free models is subject to provider availability and rate limits.

Keep existing configuration when updating an installation. Both `.env` and `config/personal_sources.json` are ignored by Git. Environment variables already set in your shell take precedence over `.env` values.

### 4. Build

From the repository root, build the current source with one command:

```powershell
.\tools\Build-Nova.ps1
```

Say **Hey Nova** to bring the desktop window forward and start a hands-free conversation. After Nova's greeting, speak your request. Nova sends it when you finish speaking, reads the reply aloud, and listens for a follow-up. Say **stop listening**, click the active mic, or hide Nova to end the exchange. Double-**N** still opens the window, and you can use the mic beside Send for manual dictation. Completed tasks trigger a Windows notification and chime. Wake-word detection and dictation use the optional voice dependencies below.

The desktop prepares short HeyGen cues once and plays them from its local cache. Replies and progress updates use the configured OpenRouter speech keys and HeyGen voice. Desktop speech skips the console's before-and-after grace periods. Hands-free chat warms Whisper Small on CUDA when the model is already installed. Manual dictation uses Whisper Large-v3. The current HeyGen Turbo endpoint bills by character.

For version 0.1.2, `.\tools\Build-Nova.ps1 -Run` builds and opens the Nova chat window. Add `-Text` for the text console or `-Voice` for the wakeword console. Browser outcome recovery accepts semantic confirmation from fresh DOM/OCR or the user's own report, retaining the source in the session journal. No special confirmation prefix is required. A focused semantic interpretation runs once when you answer an uncertain-action question, so an omitted field in the general planner response cannot cause the same question to repeat. Bare continuation does not assert that an action succeeded.

The script configures a Release build and builds only NOVA in `build-release`, with four parallel jobs and developer tests excluded. Repeating it incrementally rebuilds changed source; it never chooses an executable by folder timestamp. Add `-Run` to build and launch, or `-Run -Text` for text input. Set `NOVA_MSYS2_BIN` if MSYS2's UCRT64 tools are installed outside `C:\msys64\ucrt64\bin`. A failed build stops without launching an older executable.

### 5. Run with text input

Launch from the **repository root**, so Python helpers and configuration paths resolve correctly:

```powershell
.\tools\Start-Nova.ps1 -Text
```

Run `.\tools\Start-Nova.ps1` with no arguments to open Nova’s chat window. It shows local and Twring messages in the same conversation. **Start fresh** clears the active task while keeping the chat visible.

**Task time** runs from submission to the task's terminal result, including time spent waiting for clarification. The usage meter compares the displayed task's planner requests to the average across saved terminal task sessions. The model list below shows activity for the current app launch. Local and phone requests share the model list and keep independent task timers.

**Work receipts** appear below applicable results. They show observed files or pages and distinguish an accepted dispatch, a verified effect, and a direct user report. **Activity** shows the latest observed target and verified step. For a desktop task, use **Pause** or **Take over**, then **Resume** to refresh observations and continue the retained task.

To review a Markdown draft, ask Nova to draft notes, show the draft, and save it as a new `.md` file. Nova shows the exact contents, destination, and sources. **Approve & save** creates the file and verifies it by reading it back. **Decline** leaves the destination untouched. If you first asked over the phone, make the request again in the desktop window to review and save it.

Click the orb to toggle cursor tracking. See the [animation file instructions](assets/README.md) for the editable After Effects preview and optional GIF override.

Start with a small request such as `Create a folder named NovaDemo on my desktop`. Read the console output and any clarification prompts. Type `q` or `quit` at the request prompt to exit.

## Phone input with Twring

Run `tools/Start-NovaTwring.ps1` once to pair **Nova PC** with the Twring phone app. Close the pairing window after linking. Set `NOVA_TWRING_ENABLED=1` in `.env`, then start Nova normally. Nova brings the connector online in the chat window and both console modes. It takes the connector offline when it exits.

Call **Nova** and say a question or task. Nova uses the same planner, desktop tools, browser connection and confirmations as a request at the PC. Answer a follow-up on the call. Say **A** to ask Nova to prompt for guidance, **C** to continue a paused task, or **stop and start a new instance** to clear the retained task. Say **new goal: open Steam** to clear the current task and submit the new one together. Phone and local tasks retain their own follow-ups and run one at a time. Keep the PC awake and Windows signed in. Set `NOVA_TWRING_ENABLED=0` to turn off phone input.

## One-time reminders in Beta Nova

Open **Start Nova ChatGPT.cmd** after rebuilding Nova. Type or say these commands in the desktop chat when it is ready for a new request.

- “Remind me in 20 minutes to call Alex” creates a desktop reminder.
- “Call me tomorrow at 9 AM to remind me to leave” adds a Twring call to your paired phone. The reminder text appears in the phone notification. Keep it under 131 characters.
- “Show my reminders” lists active IDs, times, and call outcomes. “Cancel reminder 3” removes a pending reminder. Dismiss clears a due alert. An already dispatched call may still ring.

Use Windows local time with AM/PM or a 24-hour time like 18:30. The chat checks every five seconds and keeps reminders in `local/reminders.sqlite3` across restarts. Keep the PC awake with the chat running. Overdue reminders appear on reopening and queued calls are attempted when the runtime starts. Each call is attempted once. An interrupted dispatch can leave its outcome unknown.

Twring pairing is tied to the checkout folder. For a separate Beta Nova clone, pair once from its root with `./tools/Start-NovaTwring.ps1 -ProfileDirectory local/twring-beta -Name "Beta Nova"`. In the beta checkout's `.env`, set `CORD_CONNECT_CONFIG_DIR=local/twring-beta` and `NOVA_TWRING_ENABLED=1`. The connector must support `ring --wait`. The default reminder stays on your PC.

## Optional voice input

Complete the text setup first, then install the voice dependencies in the same environment:

```powershell
.\.venv-win\Scripts\python.exe -m pip install -r python\requirements-voice.txt
.\.venv-win\Scripts\python.exe -c "from openwakeword.utils import download_models; download_models()"
```

The second command downloads openWakeWord's supporting models. NOVA's custom wakeword classifier is already included at `models/wakeword/hey_nova.onnx`. Whisper downloads the large-v3 speech-recognition weights on first use; allow extra disk space and time for that download. A compatible NVIDIA driver must be installed separately. The voice requirements supply CUDA runtime DLLs in the virtual environment; they do not install a graphics driver.

Enable microphone access in Windows settings, select the intended default input device, and run:

```powershell
.\tools\Start-Nova.ps1 -Voice
```

Say **“Hey Nova”**, wait for the listening prompt, then speak your request. Press **V** while waiting for voice input to switch to typing, or **Q** to quit. Wakeword detection and transcription run locally; the resulting request is sent to the configured language-model provider for planning.

For speech-model compatibility details, see [faster-whisper](https://github.com/SYSTRAN/faster-whisper#gpu) and [openWakeWord](https://github.com/dscripka/openWakeWord). Wakeword limitations and model attribution are documented in [models/wakeword/README.md](models/wakeword/README.md).

## Configuration

Use `.env.example` as the starting point. Restart NOVA after changing configuration.

- `OPENROUTER_API_KEY`: primary OpenRouter key and the key used for OpenRouter speech.
- `OPENROUTER_API_KEYS`: optional comma-separated backup keys for language-model requests, for example `OPENROUTER_API_KEYS=sk-or-v1-backup-one,sk-or-v1-backup-two`. On HTTP 429 or a provider-reported key spending limit, Nova tries the next distinct configured key and keeps using the one that succeeds until another limit or restart. Keys on the same account share the account's free-model quota. Restart Nova after editing `.env`.
- `NOVA_MODEL`: optional OpenRouter model ID override. `NOVA_FALLBACK_MODEL` selects an optional fallback. Set `NOVA_PLANNER_FALLBACK_MODEL` to override it for the planner. Nova tries the alternate model on transport, timeout, rate-limit, or provider failure and prefers the working model for that role for the rest of the session. `NOVA_LLM_TIMEOUT_SECONDS` sets the deadline per request (default 90).
- `NOVA_PLANNER_MODEL`: optional model override for the main planner, including a paid model. The planner handles intent and decomposition directly by default, saving two model calls per request. Set `NOVA_SEPARATE_ROUTER=1` or `NOVA_SEPARATE_DECOMPOSER=1` to restore either separate stage.
- `NOVA_TTS_ENABLED`: set to `1` for spoken replies or `0` for silence. Spoken output is separate from voice input.
- `NOVA_TTS_MODEL` and `NOVA_TTS_VOICE`: optional cloud speech overrides. The current defaults are in `src/speech_output.hpp`; Windows speech is the default fallback when cloud synthesis fails.
- Progress is spoken at the first action and after each five further actions using the installed Windows female voice. `NOVA_TTS_CLOUD_PROGRESS=1` opts into cloud progress speech; `NOVA_TTS_NARRATE_PROGRESS=0` disables progress narration. Final answers and questions use cloud speech with Windows fallback. Provider failures trigger cooldowns to preserve quota.
- `NOVA_TIMEZONE`: optional IANA timezone, such as `Europe/London`; overrides the timezone in your local sources file.
- `NOTION_API_KEY`: optional Notion integration token. Share the desired pages with that integration, then add their links to your local sources file. Notion access is read-only.

The sources example starts with UTC and an empty list. Edit your local `config/personal_sources.json` to choose your timezone and optional sources:

```json
{
  "timezone": "Europe/London",
  "sources": [
    {
      "url": "YOUR_SHARED_NOTION_PAGE_URL",
      "user_description": "Tasks and deadlines"
    }
  ]
}
```

Leave `sources` empty if you do not use Notion. Optional integrations are unnecessary for ordinary desktop and browser tasks.

For upcoming task lists, you can give sources a `name` and mark one as `"primary_todo": true`. If that database has multiple dates or checkboxes, set `due_property` and `completion_property` to the exact Notion property names. Nova checks both against the API schema. Calendar requests for upcoming tasks this week and next week use the current local date through Sunday of next week. Naming another configured source, such as a daily journal, selects that source instead of the default task database.

For example: **“Check my everyday logging page and tell me my dues today.”** Nova selects the relevant configured source, observes your local date, and follows the page body, daily-log records and relevant nested task databases. Property names and completion states are interpreted from the observed schema rather than fixed task/date labels. Share nested databases with the integration too. A page read includes its first body-block page; additional children and provider cursors are followed when needed.

Each activation creates a UTC timestamped directory under `logs/sessions/`, beginning at the wake word (or typed request). `events.jsonl` is flushed as decisions, actions, results and user corrections occur. `evidence.jsonl` preserves exact observations. `state.json` is replaced atomically after each event and before every planner request, including the complete ordered action timeline, plan dependencies, completed steps, known facts, current browser state and freshly enumerated desktop windows/process identities. Earlier session directories remain on disk; Nova does not automatically replay an older session after restarting.

Every planning turn receives a compact semantic projection: goals, unresolved requirements, dependencies, observed fact references, attempted approaches, blockers and the effect of the latest action. Exact observations and the full timeline stay in the journal; `planner/<n>.request.json` and `.response.json` preserve exact future planner input/output, failures, bytes and latency. Older facts remain indexed and can be retrieved with a targeted JSON Pointer, requirement ID and concrete question. Identical effective slices are not new information merely because page size, wording, timestamps or unrelated observation count changed. Recall pins accumulate; repeated no-progress decisions produce a qualified partial answer rather than asking the user to solve an internal loop. Legitimate new pages, resources and dependencies have no global action cap. Known clock/source facts remain pinned even when old evidence leaves the recent window. Duplicate clock requests reuse same-day evidence for up to five minutes; `clock.now` with `refresh:true` forces a fresh precise reading. Interruption/resume retains successful clock/source facts, source/schema/query/body coverage and cursor dependencies; explicit freshness requests can refresh the clock. Non-browser bulk API evidence still uses explicit bounded previews, with exact observations available through JSON Pointer and UTF-8 text paging. Repeated invalid decisions stop after two repair attempts; use **R** to retry with completed work retained. HTTP 429 pauses immediately instead of automatically replaying actions.

Nova Companion returns bounded visible text and controls from granted documents. The explicit Playwright modes can capture a fuller DOM of loaded frame documents and open shadow roots. Password/hidden/OTP/payment values, credential attributes and script bodies are redacted from the copy. Capture errors and coverage are explicit: closed shadow roots, unloaded records and virtualized rows are not magically available. Interactive controls remain queryable/pageable independently of the full DOM. Navigation and actions return fresh observations to the evidence store; planning uses a current-page projection with an explicit link to the complete stored DOM. Sign-in/edit-access barriers pause for user interaction before further planning.

The microphone stays available during work, speech and cancellable five-second pauses before/after speech. A local Windows SAPI wake-name gate accepts explicit addressed commands such as `Nova, stop`, `Hey Nova, stop` or `Nova, pause`. Bare stop/pause/wait, unrelated conversation, a mere Nova mention and low-confidence address/phrase recognition do not pause. This uses the local Windows recognizer, separately from the Part A ONNX Hey Nova model. Canonical triggers, phrase/address confidence, decision reason and source are stored in `logs/voice-interrupt.jsonl`; arbitrary background transcripts/audio are not retained. Session pause events distinguish voice, hotkey and provider cancellation. This cancels queued/current speech and requests a task pause; an already-dispatched external action must settle. Type the correction or continue at the retained-task prompt. The listener releases the mic when wakeword/request capture owns it, and takes over during the wake greeting. A Windows speech recognizer/language and microphone permission are required; unavailable recognition is reported explicitly. `NOVA_SPEECH_GRACE_BEFORE_MS` and `NOVA_SPEECH_GRACE_AFTER_MS` override the pauses. Recognition/echo behavior still needs testing with your microphone and speakers. Strategy changes are explained once before dispatch, for example: “The Notion API isn't connected. I'll try the browser.”

Notion briefing discovery tracks configured roots, canonical data-source aliases, actual schemas, exact typed date queries, pagination and matched record bodies separately. Schema retrieval never substitutes an unfiltered historical query. An empty result proves only that source/filter has no matching rows after its cursor chain finishes. Completion mappings identify observed schema properties/options; unmapped statuses stay unknown. Missing or ambiguous scope, access errors and unchecked sources remain visible. Dated briefings can finish with `PARTIAL_SUCCESS` and verified findings. This follows separate [schema retrieval](https://developers.notion.com/reference/retrieve-a-data-source) and [record query](https://developers.notion.com/reference/query-a-data-source) contracts.

Each completion or pause logs an `EFFICIENCY` summary with planner-call count, action count, repair count, model latency and peak prompt size. This checker runs locally and makes no extra model requests. Full DOM and history remain stored; projections mark omitted bulk and retain targeted retrieval. Efficiency includes actual planner/primitive calls, prompt bytes, planner/primitive/wall time, evidence inspections and repeated inspections. Continuing execution is supported in the running process; disk journals provide inspection/audit, not automatic crash recovery.

### Connect an existing browser

[Install Nova Companion](docs/nova-companion.md) to use your normal Brave tabs and sign-ins. Open the extension popup to connect, grant the sites you want Nova to use, and check connection status. Nova discovers only granted tabs. Page actions are staged for confirmation in Nova and checked against fresh page evidence after dispatch.

Explicit alternatives: set `NOVA_BROWSER_MODE=attach` for Playwright attachment to an accessible local DevTools session (select one with `NOVA_BROWSER_CDP_URL`), or `NOVA_BROWSER_MODE=managed` to reuse Nova's separate persistent profile for the configured browser. Neither mode is used as a fallback. Set `NOVA_BROWSER_MODE=off` to disable browser control.

### Developer checks

```powershell
$env:Path = "C:\msys64\ucrt64\bin;" + $env:Path
cmake -S . -B build-tests -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=ON
cmake --build build-tests --parallel 4
ctest --test-dir build-tests --output-on-failure
.\.venv-win\Scripts\python.exe tests\speech_transport.py build-tests\SpeechRegression.exe
```

The speech transport checks use a local Node.js fixture with synthetic audio and no real provider requests.

## Privacy and local data

Your requests and task context needed for planning are sent to OpenRouter and the selected model provider. Browser observations and file contents used by a task can become part of that context. Enabling cloud speech output also sends reply text to the speech provider. Optional integrations contact their respective services.

NOVA writes runtime logs/session journals under `logs/` and recordings or generated audio under `audio_output/`. These can contain personal content and are ignored by Git. Existing-session browser automation uses the selected connected browser's sign-ins. The explicit managed alternative stores its persistent profile under `%LOCALAPPDATA%\Nova\BrowserProfile`. Keep credentials, logs, recordings, and personal source links out of commits and issue attachments.

## Troubleshooting

- **CMake, GCC, or a dependency is missing:** install the UCRT64 packages above and add `C:\msys64\ucrt64\bin` to the current PowerShell `PATH`. Avoid mixing MSYS, MINGW64, and UCRT64 libraries.
- **CMake reports a different generator or old paths:** use a new build directory, for example `cmake -S . -B build-fresh -G Ninja -DCMAKE_BUILD_TYPE=Release`, then build and run from that directory.
- **A DLL is missing when NOVA starts:** run from a PowerShell session with the UCRT64 `bin` directory on `PATH`.
- **The API key is missing or requests fail:** check `.env` in the project root, model access, account quota, and network connectivity. Check whether a shell environment variable overrides your file.
- **The Python helper cannot start:** keep the virtual environment named `.venv-win` and launch NOVA from the repository root.
- **Brave connection fails:** check the Nova Companion popup and the [setup and recovery instructions](docs/nova-companion.md). DevTools is only needed in explicit attach mode.
- **Voice model files are missing:** run the openWakeWord download command above. Keep the bundled wakeword model and JSON settings together.
- **CUDA, cuDNN, or GPU memory errors:** check the NVIDIA driver and voice dependency installation, close other GPU-heavy programs, or run `Nova.exe --text`.
- **Date/time lookup fails:** install the core requirements and set a valid IANA timezone in the local configuration.

## Project layout

```text
src/                 Windows C++ runtime and action execution
python/              Browser, clock, and voice helpers; dependency lists
models/wakeword/     Hey Nova classifier, settings, and attribution
config/              Safe configuration example
.env.example         Credential and integration template
CMakeLists.txt       Application build definition
```

## License and third-party assets

This repository currently has no project-wide license file. Public source availability alone does not grant a general redistribution license. Dependencies and bundled model assets have their own terms; see the [wakeword attribution](models/wakeword/README.md#sources-and-attribution) before redistributing or using those assets commercially.
## Local folders

- `build-release/Nova.exe` is the desktop entry point. `companion/` is the Brave extension folder selected in Brave.
- `.venv-win/` runs Nova's UI and helpers. `.venv-ocr/` supports detailed Brave OCR.
- `local/api-testing/postman/` contains local API contracts, mocks and simulations. Run references to these files from the repository root.
- `local/archives/repo-cleanup/` stores the previous cleanup archive and its recovery files.
