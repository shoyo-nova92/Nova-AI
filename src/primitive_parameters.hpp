#pragma once
#include <string>
using namespace std;

struct PrimitiveParameters {
    // Existing compatibility fields
    string name, location, application, target, content;
    // Filesystem-specific
    string source, destination, newName, recursive, overwrite;
    string query, maxResults, entryType, extension, modifiedWithinDays;
    // Keyboard-specific
    string key, modifiers, repeatCount;
    // Mouse-specific
    string x, y, endX, endY, button, clickCount, captureMode;
    // Browser automation
    string url, readyCondition, selector, timeoutMs;
    string role, text, elementId, submit, offset;
    string processId, windowHandle;
    string requestId, confirmation, refresh;
};
