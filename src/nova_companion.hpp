#pragma once

#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <string>

namespace NovaCompanion {
inline std::string mode() {
    const auto* configured = std::getenv("NOVA_BROWSER_MODE");
    std::string mode = configured ? configured : "";
    std::transform(mode.begin(),mode.end(),mode.begin(),[](unsigned char c){return std::tolower(c);});
    return mode;
}
inline bool legacy() {const auto chosen=mode();return chosen=="attach" || chosen=="managed";}
inline bool enabled() {return mode()!="off" && !legacy();}
inline bool automatic() {
    const auto* value=std::getenv("NOVA_COMPANION_AUTOMATIC");
    return enabled() && value && std::string(value)=="1";
}
inline bool requiresApproval(const std::string& operation) {
    return operation=="browser.click" || operation=="browser.type" || operation=="browser.press" ||
           operation=="browser.navigate" || operation=="browser.hover" || operation=="browser.scroll";
}
std::string start();
}
