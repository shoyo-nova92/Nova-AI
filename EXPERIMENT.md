# Nova ChatGPT experiment

Double-click **Start Nova ChatGPT.cmd** for the text console. For the desktop overlay, run `powershell -ExecutionPolicy Bypass -File tools/Start-Nova.ps1` in this folder.

This checkout uses the ChatGPT account signed into the local Codex CLI. If the login expires, use `codex login` and choose ChatGPT. The account's Codex usage limits apply. Nova sends its role prompt, current input and selected journal excerpts to GPT. The local CLI runs in an empty temporary directory with read-only permissions and shell, apps and plugins disabled. Nova executes the returned decision through its normal runtime. A missing CLI, timeout, empty answer or malformed planner JSON triggers the existing OpenRouter client using Nemotron. The routing applies to each text model role, including conversation. Speech synthesis keeps its existing configuration.

## Memory

The local SQLite index includes readable text in the active logs, copied build logs and archived log directories and ZIPs. It extracts requests and outcomes into searchable session records. Nova refreshes changed files before each GPT call. Retrieved excerpts and the GPT-generated lessons are historical evidence. Nova's existing planner still receives the current live state. This memory belongs to this copy of Nova and persists between launches.

To rebuild the aggregate lessons after more sessions, run these two commands in this folder. The second uses your ChatGPT subscription.

```powershell
.\.venv-win\Scripts\python.exe -I python/chatgpt_brain.py --index
.\.venv-win\Scripts\python.exe python/study_nova_logs.py
```

## Compare the brains

```powershell
.\tools\Compare-NovaBrains.ps1 -Task Folder
.\tools\Compare-NovaBrains.ps1 -Task Read
```

Each arm gets a fresh random path. Folder tests verify that the requested empty directory exists. Read tests verify that the final completion contains the random code in the input file. Results and transcripts are stored in a new directory under local. The harness records elapsed wall time, runtime actions, model attempts and fallback count. To reverse the order, pass `-Arms nemotron,chatgpt`. For an interactive Nemotron-only baseline, set `$env:NOVA_EXPERIMENT_ARM='nemotron'` in the launching shell.

## Isolation

The project, logs, model files, credentials configuration and environments are local copies. For a separate phone entry, set `CORD_CONNECT_CONFIG_DIR=local/twring` and `NOVA_TWRING_ENABLED=1` in this checkout's `.env`. Pair it with `.\tools\Start-NovaTwring.ps1 -ProfileDirectory local/twring -Name "Nova ChatGPT"`, then close the pairing window and open Nova ChatGPT.exe. The Companion bridge starts normally, with approval enabled for browser interactions. The folder provides project isolation. Nova's own desktop and filesystem actions still have the Windows user's normal access. Keep experiment commands pointed at this folder when testing file changes.
