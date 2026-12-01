# Windows quick overlay and dictation

Use a small native Win32 tool window in the existing Windows app, with a UI message loop independent of blocking voice or terminal input. Put it on the active window's monitor, clamped to the work area and scaled for its DPI. Use two simple eyes, a focused multiline textbox, and a mic toggle in a compact dark panel inspired by the screenshot. Enter submits, Shift+Enter adds a line, and Escape hides the panel. Preserve an unsubmitted draft when reopened. Keep response text available in the panel, with a compact state for work in progress or a pending question.

## Keyboard and focus

- The selected default is bare `N N` with best-effort typing protection. Use a low-level keyboard hook that watches for two physical N presses separated by release within an initial 300 ms window. Ignore injected keystrokes, held-key repeat, modifier combinations, and sequences interrupted by another key or foreground change. Keep the hook callback short and post the open request to the UI thread. [Microsoft low-level keyboard hook](https://learn.microsoft.com/en-us/windows/win32/winmsg/lowlevelkeyboardproc)
- Let ordinary N presses pass through. Suppress overlay activation when the focused control is detectably editable, and allow users to switch to a modifier shortcut through the same global hotkey pattern as [global_pause_hotkey.hpp](../src/global_pause_hotkey.hpp). Bare N presses may reach an app whose editable field Windows cannot identify. Keep keystroke handling local and store only the short-lived gesture state. [Microsoft RegisterHotKey](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-registerhotkey)
- Bring the panel forward on the user's gesture and focus its textbox. Restore the previous window on dismiss or task submission when possible. Test actual keyboard focus separately from topmost placement because Windows can deny foreground activation. Provide a tray entry if focus cannot be taken. Scope “anywhere” to the normal interactive desktop. [Microsoft SetForegroundWindow](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setforegroundwindow)

## Input and dictation

Route Enter through the existing request path via [InputEvent](../src/input_event.hpp) and [InputCoordinator](../src/input_coordinator.cpp). When a question is pending, show the question and make explicit whether the textbox is answering it or starting a new request. If a task is running, keep new text as a draft until the user can submit without starting a second conflicting session.

Click mic to start dictation into the Nova textbox. Show a listening state and keep the draft editable. Reuse the Whisper model in [part_a_runtime.py](../python/part_a_runtime.py), whose normal path currently transcribes collected audio after capture. Start with pause-delimited chunks in a warm worker. Render provisional words separately from committed text if incremental transcription meets latency targets. Commit each chunk once, preserve user edits, flush on mic-off, and require Enter to submit. Avoid sending text to the previously focused app.

Use a shared microphone owner for dictation, wakeword and voice interrupt. Dictation gets the mic while enabled and releases it on stop, dismissal, or failure. Keep the existing keyboard pause available when dictation owns the mic. Handle disconnects and permission failures while preserving typed text.

## Acceptance

Test rapid and slow double taps, held N, simulated input, typing in common native and browser editors, switching foreground apps, mixed-DPI monitors, and Escape focus restoration. Verify editable dictation while typing, final words after mic-off, no automatic send, and no double capture with wakeword or interruption.

ONLY quick NN should wok. i know i wont be mistakenly typing nn togheter fast while typing in my case so it is quiet safe to go wtih NN.
