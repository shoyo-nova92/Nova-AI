# Nova Companion for Brave on Windows

Nova Companion connects Nova to the Brave profile where the extension is installed. It can use open tabs and existing sign-ins on sites you explicitly grant. You do not need a second browser window or profile, a DevTools port, or another sign-in.

## Install

From the Nova repository in PowerShell, with the normal Nova Windows build tools and `.venv-win` already set up:

```powershell
.\tools\Build-Nova.ps1
.\tools\Setup-NovaCompanion.ps1
```

If PowerShell blocks the local scripts, use `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tools\Setup-NovaCompanion.ps1` for that invocation. The setup script installs the bridge dependency, creates a Windows-user-restricted pairing file under `config`, and prints its pairing code. Keep that code private. If your existing `.env` explicitly selects `attach` or `managed`, change it to `NOVA_BROWSER_MODE=companion` or remove that setting. Companion is the default.

1. In your everyday Brave profile, open `brave://extensions`. Turn on **Developer mode**, click **Load unpacked**, and choose the repository’s `companion` folder. Keep that folder in place. Pin **Nova Companion** to the toolbar if helpful.
2. In the **Nova Companion** popup, paste the setup code and click **Connect**. Under **Sites Nova can use**, enter a site origin (for example, `https://web.whatsapp.com`), click **Grant site access**, and approve Brave's prompt. Grant another origin only when a task needs it. A site used inside an iframe needs its own grant if it has a different origin.
3. Quit any old Nova with **Q**. From the repository root, run `.\tools\Start-Nova.ps1`. Add `-Text` for typed requests. Once paired, the popup should show **Connected** and the toolbar icon should show **ON**. **Waiting for Nova** means the bridge is unavailable or reconnecting. **Pairing rejected** means you should re-enter the current code.
4. Leave your signed-in site open. Ask Nova for a task. For a first read-only check, try “Find my open WhatsApp Web tab and tell me whether it appears signed in.” Nova should discover the existing tab. If you later ask it to send a message, it asks before actions such as selecting an in-page contact, entering text and submitting. The submission approval shows the control, available page context and the draft Nova entered. Check the recipient and text in Brave and answer **yes** only when they match. **No** declines the action.

The bridge starts with Nova and ends with it. An enabled, paired extension reconnects when Nova or Brave restarts. Reconnection clears the selected tab, old element IDs and approvals; a previous action is never replayed. If you pause while an action is already in flight, inspect the site before trying again. If it was only prepared, a fresh approval is needed after resuming.

To execute explicitly requested browser actions without approval prompts, set `NOVA_COMPANION_AUTOMATIC=1` in Nova's local `.env` and restart. Nova still checks that the tab and target match, and stops rather than replaying a possible submission when the result is unknown. Set the value to `0` to restore per-action approval.

To give Nova permanent access to ordinary websites in this Brave profile, open **Access options** in the popup, click **Allow all websites**, and approve Brave's host-permission prompt. The popup displays **Access: all HTTP and HTTPS websites**. This setting is saved in the profile and applies to new sites without individual grants. To update an already loaded unpacked extension, use its **Reload** button on `brave://extensions` to preserve its local settings. **Turn off all-site access** returns to individual grants. If Brave removes the broader permission, Nova immediately falls back to the narrower grants still available.

## Disable or remove

- **Disconnect** in the popup stops the connection and automatic reconnect until you click **Connect** again. **Revoke selected site** removes that site's grant.
- For full removal, remove the extension from `brave://extensions`, quit Nova and delete `config\companion.local.json`. Set `NOVA_BROWSER_MODE=off` in `.env` to disable Nova browser control entirely. Reinstalling or rotating the code requires pairing again. To rotate it, quit Nova, run `Setup-NovaCompanion.ps1 -Rotate`, restart Nova, and paste the new code into the popup.
- Existing browser modes remain explicit: `NOVA_BROWSER_MODE=attach` uses the Playwright/CDP connection you configure; `NOVA_BROWSER_MODE=managed` uses Nova’s separate persistent browser profile. Changing modes requires restarting Nova.

## Visual OCR and background tabs

Run `./tools/Setup-NovaOCR.ps1` once to install and verify PP-OCRv6 Medium in its own Python environment. Reload Companion at `brave://extensions` and accept the extension's debugger permission if prompted. Open **Access options** in the popup and select **Enable visual OCR**. Chromium requires this permission in the extension manifest. Nova can use `browser.ocr` when the DOM leaves a target ambiguous. The extension attaches only to the selected granted tab for its viewport capture and detaches afterward. Brave may display its debugging notice. Screenshots stay in memory on your machine. Recognized text may enter Nova's journal and its planning model context.

Selecting a tab in Nova now leaves your current Brave tab in front. DOM actions and OCR can operate on an inactive loaded tab. Leave the target tab open and avoid editing the same page while Nova is acting on it. Brave can suspend or discard a tab, and some sites require native foreground input. OCR returns visible text and positions. Nova still needs a matching DOM control to act.

## What the browser can verify

- Only permitted HTTP(S) origins in this regular Brave profile are discoverable, whether granted individually or through all-site access. URL query strings, fragments and paths are not returned to Nova; tab IDs, origins and bounded titles are. Browser settings pages, other extensions, private tabs, inaccessible frames, browser dialogs and closed shadow roots are unavailable.
- Nova reads a bounded set of visible page text and controls. It can query loaded controls and observe again after dynamic changes; it cannot see unloaded or virtualized content before it appears. Scrolling targets the page, so nested scrolling panes may need manual scrolling. Sign-in, CAPTCHA, credential entry, payment fields, browser downloads, file pickers and sites requiring trusted physical input may need manual work. Companion supports DOM, load and visible-selector waits; network-idle and arbitrary keyboard shortcuts are unavailable.
- An action can be dispatched while the site gives no reliable indication of its result. Nova reports uncertainty and does not retry it automatically. When the exact prepared text newly appears and the draft clears, that is visible page evidence; it does not independently prove server acceptance, recipient delivery or a read receipt.
- No cloud relay, cookie API, browsing-history API, credential stores or arbitrary page script execution are used by the bridge. It listens only on `127.0.0.1:47622`, checks the extension origin and mutually authenticates with fresh challenges. Nova talks to the helper over private child process pipes. Webpages have no extension messaging endpoint. Pairing does not defend against malware running with access to your Windows account or Brave profile.
- Visible content you grant can be written to Nova's session journal and sent to Nova's configured planning model. The extension excludes form values from observations and filters recognizable secrets, but a website can render sensitive text as ordinary content. Grant only sites whose visible content you are comfortable sharing with Nova's planner.

## Repeat the local checks

```powershell
cmake -S . -B build-tests -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=ON
cmake --build build-tests --parallel 4
ctest --test-dir build-tests --output-on-failure
.\.venv-win\Scripts\python.exe tests\nova_companion_browser.py --nova build-release\Nova.exe
```

The Brave suite uses a temporary browser profile, local mock websites and a local model fixture. It does not use your normal Brave profile or send a real message. See the test's command options if the Brave executable or Nova build is in a custom location.

The Windows release build passed all 13 CTest suites. The two Brave tests also passed: one covers permissions, tab discovery, frames, interruption, authentication and reconnection; the other drives the built Nova.exe through the planner, confirmation and journal. Declining the mock send wrote nothing. Approving the same Unicode draft wrote exactly one message and produced matching page evidence. Headless Brave pre-grants the loopback host permission so the native permission dialog remains a manual setup check. The live planning model and WhatsApp Web were not tested.
