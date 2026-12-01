#pragma once
#include <windows.h>
#include <nlohmann/json.hpp>
#include <chrono>
#include <filesystem>
#include <mutex>
#include <string>
#include <vector>
#include "runtime_control.hpp"
#include "utf8_text.hpp"

namespace NovaCompanion {
class Process {
    using json = nlohmann::json;
    using Clock = std::chrono::steady_clock;
    struct Handle {
        HANDLE value = nullptr;
        ~Handle() { reset(); }
        void reset(HANDLE next = nullptr) {
            if (value && value != INVALID_HANDLE_VALUE) CloseHandle(value);
            value = next;
        }
    };
    Handle child, writePipe, readPipe;
    std::mutex mutex;
    std::string buffer;
    unsigned sequence = 0;
    std::string problem;

    bool send(const json& value) {
        const std::string line = value.dump(-1,' ',true) + "\n";
        DWORD wrote = 0;
        return line.size() <= 64*1024 && WriteFile(writePipe.value,line.data(),
            static_cast<DWORD>(line.size()),&wrote,nullptr) && wrote == line.size();
    }
    bool next(json& out) {
        if (auto newline = buffer.find('\n'); newline != std::string::npos) {
            out = json::parse(buffer.substr(0,newline),nullptr,false);
            buffer.erase(0,newline+1);
            return true;
        }
        DWORD available = 0;
        if (!PeekNamedPipe(readPipe.value,nullptr,0,nullptr,&available,nullptr)) return false;
        if (available) {
            char chunk[8192];
            DWORD bytes = 0;
            if (!ReadFile(readPipe.value,chunk,std::min<DWORD>(available,sizeof chunk),&bytes,nullptr)) return false;
            buffer.append(chunk,bytes);
            if (buffer.size() > 1024*1024) { stop(); return false; }
            if (buffer.find('\n') != std::string::npos) return next(out);
        }
        return false;
    }
    void stop() {
        writePipe.reset();
        if (child.value && WaitForSingleObject(child.value,1000)==WAIT_TIMEOUT) TerminateProcess(child.value,1);
        child.reset(); readPipe.reset(); buffer.clear();
    }
    bool live() const {return child.value && WaitForSingleObject(child.value,0)==WAIT_TIMEOUT;}
    bool launch() {
        if (live()) return true;
        stop();
        wchar_t module[32768]{};
        const auto length = GetModuleFileNameW(nullptr,module,static_cast<DWORD>(std::size(module)));
        if (!length || length >= std::size(module)) {problem="Cannot locate Nova Companion files.";return false;}
        namespace fs = std::filesystem;
        const auto root = fs::path(std::wstring(module,length)).parent_path().parent_path();
        const auto python = root/".venv-win"/"Scripts"/"python.exe";
        const auto script = root/"python"/"nova_companion.py";
        const auto* overridePath = std::getenv("NOVA_COMPANION_PAIRING_FILE");
        const auto pairing = overridePath && *overridePath ? Utf8::toPath(overridePath) : root/"config"/"companion.local.json";
        std::error_code error;
        if (!fs::is_regular_file(pairing,error)) {
            problem="Nova Companion is not paired. Run tools/Setup-NovaCompanion.ps1 and connect the Brave extension.";
            return false;
        }
        if (!fs::is_regular_file(python,error) || !fs::is_regular_file(script,error)) {
            problem="Nova Companion files are missing. Run setup from this Nova checkout.";return false;
        }
        SECURITY_ATTRIBUTES inherit{sizeof(inherit),nullptr,TRUE};
        Handle childRead, childWrite, stderrNull;
        if (!CreatePipe(&childRead.value,&writePipe.value,&inherit,65536) ||
            !CreatePipe(&readPipe.value,&childWrite.value,&inherit,65536) ||
            !SetHandleInformation(writePipe.value,HANDLE_FLAG_INHERIT,0) ||
            !SetHandleInformation(readPipe.value,HANDLE_FLAG_INHERIT,0)) {
            problem="Could not open Nova Companion's private process pipes.";stop();return false;
        }
        stderrNull.value=CreateFileW(L"NUL",GENERIC_WRITE,FILE_SHARE_READ|FILE_SHARE_WRITE,&inherit,OPEN_EXISTING,0,nullptr);
        if (stderrNull.value==INVALID_HANDLE_VALUE) {problem="Could not initialize Nova Companion.";stop();return false;}
        STARTUPINFOEXW startup{};
        startup.StartupInfo.cb=sizeof(startup);
        startup.StartupInfo.dwFlags=STARTF_USESTDHANDLES;
        startup.StartupInfo.hStdInput=childRead.value;
        startup.StartupInfo.hStdOutput=childWrite.value;
        startup.StartupInfo.hStdError=stderrNull.value;
        SIZE_T size=0;
        InitializeProcThreadAttributeList(nullptr,1,0,&size);
        std::vector<unsigned char> memory(size);
        startup.lpAttributeList=reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(memory.data());
        if (!InitializeProcThreadAttributeList(startup.lpAttributeList,1,0,&size)) {
            problem="Could not secure Nova Companion process handles.";stop();return false;
        }
        HANDLE handles[]{childRead.value,childWrite.value,stderrNull.value};
        std::wstring command=L"\""+python.native()+L"\" -I -u \""+script.native()+L"\" --pairing-file \""+
            fs::absolute(pairing).native()+L"\"";
        PROCESS_INFORMATION process{};
        const bool launched=UpdateProcThreadAttribute(startup.lpAttributeList,0,PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
            handles,sizeof(handles),nullptr,nullptr) && CreateProcessW(python.c_str(),command.data(),nullptr,nullptr,TRUE,
            CREATE_NO_WINDOW|EXTENDED_STARTUPINFO_PRESENT,nullptr,root.c_str(),&startup.StartupInfo,&process);
        DeleteProcThreadAttributeList(startup.lpAttributeList);
        if (!launched) {problem="Could not start Nova Companion's local bridge.";stop();return false;}
        child.value=process.hProcess;
        CloseHandle(process.hThread);
        childRead.reset();childWrite.reset();stderrNull.reset();
        for (const auto deadline=Clock::now()+std::chrono::seconds(4);Clock::now()<deadline;) {
            json reply;
            if (next(reply)) {
                if (reply.is_object() && reply.value("ready",false)) return true;
                break;
            }
            if (!live()) break;
            Sleep(15);
        }
        stop();
        problem="Nova Companion could not listen on 127.0.0.1:47622. Check setup, dependencies and other Nova windows.";
        return false;
    }
public:
    ~Process() {stop();}
    std::string start() {
        std::lock_guard guard(mutex);
        return launch() ? "Bridge ready. Open the Brave extension popup to check the connection." : problem;
    }
    json request(json payload) {
        std::lock_guard guard(mutex);
        const bool committing=payload.value("command",std::string{})=="commit";
        const auto failure=[](const char* category,const std::string& message){
            return json{{"success",false},{"failure_category",category},{"error",message}};
        };
        if (RuntimeControl::isPauseRequested()) return failure("browser_interrupted","Paused before dispatch.");
        if (!launch()) return failure(committing?"stale_element":"browser_session_required",problem);
        const auto id=++sequence;
        payload["id"]=id;
        if (RuntimeControl::isPauseRequested()) return failure("browser_interrupted","Paused before dispatch.");
        if (!send(payload)) {
            stop();
            return failure(committing?"action_unverified":"browser_session_required","The private Companion connection closed.");
        }
        const bool ocr=payload.value("command",std::string{})=="ocr";
        auto deadline=Clock::now()+std::chrono::seconds(ocr?75:22);
        bool cancelled=false;
        while (Clock::now()<deadline) {
            if (!cancelled && RuntimeControl::isPauseRequested()) {
                cancelled=true;
                send({{"id",++sequence},{"command","cancel"},{"target",id}});
                deadline=Clock::now()+std::chrono::seconds(2);
            }
            json reply;
            while (next(reply)) {
                if (reply.is_object() && reply.value("id",0u)==id && reply.contains("result") && reply["result"].is_object())
                    return reply["result"];
            }
            if (!live()) break;
            Sleep(15);
        }
        stop();
        return failure(committing?"action_unverified":cancelled?"browser_interrupted":"browser_timeout",
            committing?"Brave did not return action evidence. Inspect the site before attempting anything again.":
                       "The local Companion operation was interrupted or did not respond.");
    }
};
inline Process& process() {static Process instance;return instance;}
}
