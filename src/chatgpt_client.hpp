#pragma once
#include <windows.h>
#include <filesystem>
#include <fstream>
#include "desktop_control_probe.hpp"
#include "llm_client.hpp"

namespace ChatGPT {
using DesktopControlProbe::Handle;
namespace fs = std::filesystem;
struct Exchange {
    fs::path dir;
    ~Exchange() { std::error_code ec; fs::remove_all(dir, ec); }
};
inline LLMResponse generate(const std::string& system, const std::string& user, const std::string& role) {
    LLMResponse result;
    result.failureCategory = LLMFailureCategory::PROVIDER_ERROR;
    try {
        wchar_t unique[MAX_PATH]{};
        if (!GetTempFileNameW(fs::temp_directory_path().c_str(), L"nvg", 0, unique)) return result;
        Exchange exchange{std::wstring(unique) + L".d"};
        DeleteFileW(unique);
        if (!fs::create_directory(exchange.dir)) return result;
        std::ofstream input(exchange.dir / "request.json", std::ios::binary);
        input << nlohmann::json{{"system", system}, {"user", user}, {"role", role}}.dump();
        input.close();
        if (!input) return result;
        auto python = fs::absolute(".venv-win/Scripts/python.exe").wstring();
        std::wstring command = L"\"" + python + L"\" -I python/chatgpt_brain.py \"" + exchange.dir.wstring() + L"\"";
        Handle job, child, thread;
        job.value = CreateJobObjectW(nullptr, nullptr);
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits{};
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if (!job.value || !SetInformationJobObject(job.value, JobObjectExtendedLimitInformation, &limits, sizeof(limits))) return result;
        STARTUPINFOW startup{sizeof(startup)};
        PROCESS_INFORMATION process{};
        if (!CreateProcessW(python.c_str(), command.data(), nullptr, nullptr, FALSE,
                            CREATE_NO_WINDOW | CREATE_SUSPENDED, nullptr, nullptr, &startup, &process)) return result;
        child.value = process.hProcess;
        thread.value = process.hThread;
        if (!AssignProcessToJobObject(job.value, child.value)) { TerminateProcess(child.value, 1); return result; }
        if (ResumeThread(thread.value) == DWORD(-1)) return result;
        const auto deadline = GetTickCount64() + 100000;
        while (WaitForSingleObject(child.value, 50) == WAIT_TIMEOUT) {
            if (RuntimeControl::isPauseRequested()) {
                result.failureCategory = LLMFailureCategory::CANCELLED;
                result.message = "Provider request paused.";
                return result;
            }
            if (GetTickCount64() >= deadline) { result.failureCategory = LLMFailureCategory::TIMEOUT; return result; }
        }
        std::ifstream reply(exchange.dir / "reply.json", std::ios::binary);
        auto data = nlohmann::json::parse(reply, nullptr, false);
        if (!data.is_object()) return result;
        result.content = data.value("content", std::string{});
        result.message = data.value("status", std::string{"unknown"});
        result.success = !result.content.empty();
        if (result.success) result.failureCategory = LLMFailureCategory::NONE;
    } catch (const std::exception&) { result.message = "ChatGPT helper failed."; }
    return result;
}
}
