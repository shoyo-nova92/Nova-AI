# Action pointer for Brave and Windows

Show a small Nova pointer that moves to the target and pulses when Nova dispatches a click, following the role of the pointer in screenshots 1 and 2. Use a distinct cursor and compact action label. The real mouse remains under the user's control for browser actions.

## Brave first

[companion/page.js](../companion/page.js) resolves the element and dispatches browser input. [companion/worker.js](../companion/worker.js) checks the current tab, document and authorization, then gathers observed effects. Render the pointer through an isolated, click-through DOM layer in the executing frame. Use the live hit point or bounding rectangle after scroll and target validation. Tie animation to the same action ID and document as execution.

Show approach when an actual target is ready. Pulse at dispatch using its real coordinates. For instant dispatch, a short animation can follow the event without delaying execution or moving the click. Show a subdued failure state for a blocked operation. Distinguish dispatched input from a verified effect. Use a text status for navigation, tab selection, and headless actions with no visible hit point. Purge stale animations on cancellation, document replacement, tab switches, timeouts, and disconnects. Exclude the indicator from DOM snapshots, hit-testing, and OCR evidence, for example by hiding it before capture.

## Windows desktop next

Reuse the pointer design in a separate transparent, non-activating, click-through window. Unlike the input panel, this layer never takes keyboard focus. Listen to action lifecycle events at the existing desktop dispatch points in [primitive_execution_engine.cpp](../src/primitive_execution_engine.cpp). Carry action ID, target window and screen coordinates, phase, and verification status. Sample real screen position where appropriate and handle DPI mapping and monitor changes. Render a click pulse only on input dispatch. If dispatch fails or the target window changes, remove the marker. Keep rendering asynchronous so it cannot add input events or delay dispatch. Suppress or hide the marker when the active surface cannot be observed accurately.

## Acceptance

Verify the pointer location and click pulse for a browser click after scrolling, a supported iframe, and a Windows click on a secondary monitor. Test stale targets, rejected actions, navigation mid-animation, fast sequential clicks, interruption and browser disconnect. Verify that users can interact through the layer, the indicator does not enter captured evidence, and no pulse appears for actions that never dispatched.
