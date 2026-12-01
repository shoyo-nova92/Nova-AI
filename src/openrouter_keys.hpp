#pragma once
#include <algorithm>
#include <cstdlib>
#include <string>
#include <vector>

inline std::vector<std::string> openRouterKeys(const std::string& role) {
    std::vector<std::string> keys;
    auto append = [&](const char* name) {
        const char* value = std::getenv(name);
        if (!value) return;
        std::string list(value);
        size_t start = 0;
        while (start < list.size()) {
            auto end = list.find(',', start);
            auto key = list.substr(start, end - start);
            auto first = key.find_first_not_of(" \t");
            if (first != std::string::npos) {
                key = key.substr(first, key.find_last_not_of(" \t") - first + 1);
                if (std::find(keys.begin(), keys.end(), key) == keys.end()) keys.push_back(key);
            }
            if (end == std::string::npos) break;
            start = end + 1;
        }
    };
    append(("NOVA_" + role + "_API_KEYS").c_str());
    if (keys.empty()) {
        append("OPENROUTER_API_KEY");
        append("OPENROUTER_API_KEYS");
    }
    return keys;
}
