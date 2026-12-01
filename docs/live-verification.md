# Live verification on Windows

1. Quit any older Nova instance. Open PowerShell in the checkout and run the commands below. The existing release build includes overlay support. On a fresh checkout, run the build script first.

   ~~~powershell
   cd C:\Users\shour\Desktop\Nova
   .\tools\Start-Nova.ps1 -Overlay
   ~~~

2. In Brave, open brave://extensions, reload the unpacked Nova Companion extension and refresh the page you will use. Open its popup, connect it to this Nova instance and grant access to the test site. Enable visual OCR if you want OCR. Keep the launcher running for the entire test.

3. In the Nova panel, press Escape. Click an empty desktop area, tap N twice within 300 ms and type a sentence. Expect the panel to come forward with the caret in its textbox. Escape and reopen it to check draft retention. Try typing “running” in a native text field. Editable-field detection is best effort. Ctrl+Alt+N explicitly opens the panel while typing. Shift+Enter inserts a newline.

4. Click Dictate, say “Compare the two options,” then pause. Wait for the words to appear. Click Stop, edit the draft and press Enter to submit. Mic-off flushes the last chunk. First use may download the Whisper large-v3 weights. If voice dependencies are missing install them with the command below. Overlay mode dedicates the microphone to dictation. Ctrl+Alt+P remains available to pause active work.

   ~~~powershell
   .\.venv-win\Scripts\python.exe -m pip install -r python\requirements-voice.txt
   ~~~

5. Ask “Search Google for Amazon Nova Act pricing and tell me whether prototyping is free.” Expect a short spoken finding including the relevant qualification. In the terminal look for planner and conversation LLM entries, and listen for a single final answer. Reopen the panel to read the result. When Nova asks a question, Send answers the pending question. New request starts over with the current draft.

6. On a harmless Brave page, ask Nova to click a visible button, such as expanding a collapsed FAQ. Watch for the white arrow at the control and its brief pulse. Direct navigation and tab listing have no click point. For the desktop path, open a blank Notepad window, identify safe screen coordinates inside the blank editing area and ask Nova to move the desktop cursor there and click once. Expect the desktop pointer animation and click ring. Repeat on a second monitor if available.

7. Configure the shared OpenRouter key in .env. Multiple keys are optional and can be added to OPENROUTER_API_KEYS as a comma-separated list. Edit the matching model and voice together for speech. Restart Nova after changes. For failover verification use a legitimately exhausted key followed by a usable one with independent available quota. A text role should log LLM_KEY_FAILOVER and then complete with the same model. For TTS, verify audio delivery and the credential usage in the provider dashboard. A shared account-wide limit may affect every key. Keep actual keys out of screenshots and logs.

8. Close the Nova panel with its window close button. Escape only hides it. To launch the existing wake-word or terminal workflow, use Start-Nova.ps1 or Start-Nova.ps1 -Text respectively.

## Virtual desktops

Launch Nova on one desktop, enter a draft, and hide the overlay with Escape. Switch to another desktop using Win+Ctrl+Right or Win+Ctrl+Left. Focus a non-editable area in an app on that desktop and press N twice. The panel should open there with its draft intact. Repeat in the other direction. Ctrl+Alt+N bypasses the typing guard. If Windows cannot identify the desktop from the foreground window, use Task View and choose **Show this window on all desktops** on the Nova panel.
