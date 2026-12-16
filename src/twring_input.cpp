#include "twring_input.hpp"

#include "runtime_control.hpp"
#include "utf8_text.hpp"
#include <objbase.h>
#include <sddl.h>
#include <nlohmann/json.hpp>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <future>
#include <iostream>
#include <optional>
#include <thread>
#include <vector>
#include <algorithm>

namespace {
using namespace std::chrono_literals;
using nlohmann::json;
constexpr std::size_t maxRequest = 64 * 1024;

class PhonePauseScope {
public:
    PhonePauseScope() { RuntimeControl::clearPause(); }
    ~PhonePauseScope() {
        if (wasPaused_) RuntimeControl::requestPause(source_);
        else RuntimeControl::clearPause();
    }
private:
    const bool wasPaused_ = RuntimeControl::isPauseRequested();
    const RuntimeControl::PauseSource source_ = RuntimeControl::requestedBy.load();
};

bool pairedForNova(const std::filesystem::path& file, const std::filesystem::path& root) {
    std::ifstream input(file, std::ios::binary);
    if (!input) return false;
    const auto config = json::parse(input, nullptr, false);
    if (!config.is_object() || !config.contains("agents")) return false;
    const auto& agents = config.at("agents");
    if (!agents.is_array() || agents.size() != 1) return false;
    const auto& agent = agents.front();
    if (!agent.is_object() || !agent.contains("cwd") || !agent.at("cwd").is_string() ||
        !agent.contains("id") || agent.at("id") != "custom" ||
        !agent.contains("kind") || agent.at("kind") != "command" ||
        !agent.contains("command") || agent.at("command") != "node" || !agent.contains("args")) return false;
    if (agent.at("args") != json::array({"tools/nova-twring-command.mjs"}) &&
        agent.at("args") != json::array({"tools/nova-twring-status.mjs"})) return false;
    std::error_code error;
    return std::filesystem::equivalent(Utf8::toPath(agent.at("cwd").get<std::string>()), root, error);
}

HANDLE openPipe(const std::wstring& name) {
    HANDLE token = nullptr;
    if (!OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &token)) return INVALID_HANDLE_VALUE;
    DWORD size = 0;
    GetTokenInformation(token, TokenUser, nullptr, 0, &size);
    std::vector<unsigned char> buffer(size);
    const bool read = GetTokenInformation(token, TokenUser, buffer.data(), size, &size);
    CloseHandle(token);
    if (!read) return INVALID_HANDLE_VALUE;

    LPWSTR sid = nullptr;
    if (!ConvertSidToStringSidW(reinterpret_cast<const TOKEN_USER*>(buffer.data())->User.Sid, &sid))
        return INVALID_HANDLE_VALUE;
    const auto acl = std::wstring(L"D:P(A;;GA;;;") + sid + L")";
    LocalFree(sid);
    PSECURITY_DESCRIPTOR descriptor = nullptr;
    if (!ConvertStringSecurityDescriptorToSecurityDescriptorW(acl.c_str(), SDDL_REVISION_1, &descriptor, nullptr))
        return INVALID_HANDLE_VALUE;
    SECURITY_ATTRIBUTES attributes{sizeof(attributes), descriptor, FALSE};
    const HANDLE pipe = CreateNamedPipeW(name.c_str(), PIPE_ACCESS_DUPLEX | FILE_FLAG_FIRST_PIPE_INSTANCE,
        PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_NOWAIT | PIPE_REJECT_REMOTE_CLIENTS,
        1, 64 * 1024, 64 * 1024, 0, &attributes);
    LocalFree(descriptor);
    return pipe;
}

std::vector<wchar_t> connectorEnvironment(const std::wstring& pipe, const std::filesystem::path& profile) {
    std::vector<wchar_t> environment;
    const auto add = [&](const std::wstring& name, const std::wstring& value) {
        const std::wstring entry = name + L"=" + value;
        environment.insert(environment.end(), entry.begin(), entry.end());
        environment.push_back(L'\0');
    };
    // The connector needs Windows and Node settings, not Nova's model or tool keys.
    for (const wchar_t* name : {L"APPDATA", L"COMSPEC", L"HOMEDRIVE", L"HOMEPATH",
                               L"LOCALAPPDATA", L"PATH", L"SystemRoot", L"TEMP", L"TMP"}) {
        if (const auto* value = _wgetenv(name); value && *value) add(name, value);
    }
    add(L"NOVA_TWRING_PIPE", pipe);
    add(L"CORD_CONNECT_CONFIG_DIR", profile.native());
    if (const auto* profile = _wgetenv(L"USERPROFILE"); profile && *profile) add(L"USERPROFILE", profile);
    environment.push_back(L'\0');
    return environment;
}
}

TwringInput::~TwringInput() {
    if (job_) CloseHandle(job_);
    if (connector_) CloseHandle(connector_);
    if (pipe_ != INVALID_HANDLE_VALUE) CloseHandle(pipe_);
}

bool TwringInput::start() {
    const auto* enabled = std::getenv("NOVA_TWRING_ENABLED");
    if (!enabled || std::string_view(enabled) != "1") return false;

    namespace fs = std::filesystem;
    wchar_t module[32768]{};
    const auto length = GetModuleFileNameW(nullptr, module, static_cast<DWORD>(std::size(module)));
    if (!length || length >= std::size(module)) return false;
    const auto root = fs::path(std::wstring(module, length)).parent_path().parent_path();
    const auto connector = root / "logs" / "twring" / "twring-connect.mjs";
    const auto* appData = _wgetenv(L"APPDATA");
    const auto* configuredProfile = _wgetenv(L"CORD_CONNECT_CONFIG_DIR");
    fs::path profile;
    if (configuredProfile && *configuredProfile) profile = root / configuredProfile;
    else if (appData && *appData) profile = fs::path(appData) / "cord-connect";
    std::error_code error;
    if (profile.empty() || !pairedForNova(profile / "config.json", root) ||
        !fs::is_regular_file(connector, error)) {
        std::cerr << "[TWRING] Run tools/Start-NovaTwring.ps1 to set up and pair Twring.\n";
        return false;
    }

    wchar_t node[32768]{};
    const auto nodeLength = SearchPathW(nullptr, L"node.exe", nullptr, static_cast<DWORD>(std::size(node)), node, nullptr);
    if (!nodeLength || nodeLength >= std::size(node)) {
        std::cerr << "[TWRING] Node.js was not found on PATH.\n";
        return false;
    }

    GUID guid{};
    wchar_t identifier[40]{};
    if (FAILED(CoCreateGuid(&guid)) || !StringFromGUID2(guid, identifier, static_cast<int>(std::size(identifier)))) return false;
    const std::wstring name = std::wstring(L"\\\\.\\pipe\\NovaTwring-") + identifier;
    pipe_ = openPipe(name);
    if (pipe_ == INVALID_HANDLE_VALUE) return false;

    // Close the connector and its command children when Nova exits.
    job_ = CreateJobObjectW(nullptr, nullptr);
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION limits{};
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if (!job_ || !SetInformationJobObject(job_, JobObjectExtendedLimitInformation, &limits, sizeof(limits))) return false;

    auto environment = connectorEnvironment(name, profile);
    std::wstring command = L"\"" + std::wstring(node) + L"\" \"" + connector.native() + L"\"";
    STARTUPINFOW startup{};
    startup.cb = sizeof(startup);
    PROCESS_INFORMATION process{};
    if (!CreateProcessW(node, command.data(), nullptr, nullptr, FALSE,
            CREATE_NO_WINDOW | CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT,
            environment.data(), root.c_str(), &startup, &process)) return false;
    if (!AssignProcessToJobObject(job_, process.hProcess) || ResumeThread(process.hThread) == DWORD(-1)) {
        TerminateProcess(process.hProcess, 1);
        CloseHandle(process.hThread);
        CloseHandle(process.hProcess);
        return false;
    }

    CloseHandle(process.hThread);
    connector_ = process.hProcess;
    std::cout << "[TWRING] Connector started. Call Nova from Twring once it shows online.\n";
    return true;
}

void TwringInput::disconnect() {
    DisconnectNamedPipe(pipe_);
    input_.clear();
    connected_ = false;
}

void TwringInput::poll(const Reply& reply) {
    if (!enabled()) return;
    if (!connected_) {
        if (!ConnectNamedPipe(pipe_, nullptr)) {
            const auto error = GetLastError();
            if (error == ERROR_NO_DATA) disconnect();
            if (error != ERROR_PIPE_CONNECTED) return;
        }
        connected_ = true;
    }
    DWORD available = 0;
    if (!PeekNamedPipe(pipe_, nullptr, 0, nullptr, &available, nullptr)) {
        disconnect();
        return;
    }
    if (!available) return;
    char bytes[4096];
    DWORD read = 0;
    if (!ReadFile(pipe_, bytes, std::min<DWORD>(available, sizeof bytes), &read, nullptr)) {
        disconnect();
        return;
    }
    input_.append(bytes, read);
    const auto newline = input_.find('\n');
    if (newline == std::string::npos && input_.size() <= maxRequest) return;

    std::string answer = "I could not read that request. Please try again in a shorter turn.";
    try {
        if (newline != std::string::npos && newline == input_.size() - 1 && newline <= maxRequest) {
            const auto request = json::parse(input_.begin(), input_.begin() + newline, nullptr, false);
            if (request.is_string() && !request.get_ref<const std::string&>().empty()) {
                // Twring terminates its command on hangup or barge-in. Preserve
                // Nova's normal pause behavior when the other end disconnects.
                PhonePauseScope pause;
                std::jthread watch([&](std::stop_token stop) {
                    while (!stop.stop_requested()) {
                        DWORD pending = 0;
                        if (!PeekNamedPipe(pipe_, nullptr, 0, nullptr, &pending, nullptr)) {
                            if (RuntimeControl::active())
                                RuntimeControl::requestPause(RuntimeControl::PauseSource::PROVIDER_CANCELLATION);
                        }
                        std::this_thread::sleep_for(25ms);
                    }
                });
                answer = reply(request.get_ref<const std::string&>());
            }
        }
        answer = Utf8::truncate(answer, 8 * 1024);
    } catch (const std::exception& error) {
        std::cerr << "[TWRING] " << error.what() << '\n';
        answer = "Nova hit an error handling that turn. Check the Nova window for details.";
    }
    // The client closes after receiving the frame. Let the next poll observe
    // that close so DisconnectNamedPipe cannot discard an unread reply.
    const std::string frame = json(answer).dump() + '\n';
    DWORD written = 0;
    if (!WriteFile(pipe_, frame.data(), static_cast<DWORD>(frame.size()), &written, nullptr) ||
        written != frame.size()) disconnect();
    input_.clear();
}

TwringConsoleInput::int_type TwringConsoleInput::underflow() {
    // Called only when the normal console is actively asking for a line.
    auto read = std::async(std::launch::async, []() -> std::optional<std::string> {
        std::string line;
        if (!std::getline(std::cin, line)) return std::nullopt;
        return line + '\n';
    });
    while (read.wait_for(50ms) == std::future_status::timeout) poll_();
    auto line = read.get();
    if (!line) return traits_type::eof();
    line_ = std::move(*line);
    setg(line_.data(), line_.data(), line_.data() + line_.size());
    return traits_type::to_int_type(*gptr());
}
