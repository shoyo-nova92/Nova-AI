#pragma once

#include <cctype>
#include <string>
#include <string_view>

namespace SessionCommands {
inline std::string_view trim(std::string_view value) {
    const auto start = value.find_first_not_of(" \t\r\n");
    if (start == value.npos) return {};
    return value.substr(start, value.find_last_not_of(" \t\r\n") - start + 1);
}

inline std::string_view phoneText(std::string_view text) {
    text = trim(text);
    const auto line = text.find('\n');
    if (line != text.npos && trim(text.substr(0, line)) == "[Twring message]")
        return trim(text.substr(line + 1));
    return text;
}

inline std::string words(std::string_view text) {
    std::string out;
    bool separator = false;
    for (unsigned char c : text) {
        if (std::isspace(c) || c == '.' || c == ',' || c == '!' || c == '?' || c == ':') {
            separator = !out.empty();
        } else {
            if (separator) out += ' ';
            separator = false;
            out += static_cast<char>(std::tolower(c));
        }
    }
    return out;
}

struct Reset {
    bool requested = false;
    std::string nextGoal;
};

inline Reset reset(std::string_view text) {
    text = trim(text);
    if (text == ":reset") return {true, {}};
    if (const auto split = text.find_first_of(".:,\n"); split != text.npos) {
        const auto prefix = words(text.substr(0, split));
        if (prefix == "new goal" || prefix == "new request")
            return {true, std::string(trim(text.substr(split + 1)))};
    }
    const auto command = words(text);
    if (command == "new goal" || command == "new request" || command == "start over" ||
        command == "reset session" || command == "stop" || command == "exit" || command == "stop exit" ||
        command == "stop and start new instance" || command == "stop and start a new instance" ||
        command == "stop the old process start new instance" || command == "stop the old process start a new instance")
        return {true, {}};
    return {};
}
}
