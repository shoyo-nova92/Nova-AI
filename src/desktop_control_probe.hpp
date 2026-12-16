#pragma once

#include <windows.h>
#include <nlohmann/json.hpp>
#include <algorithm>
#include <array>
#include <string>
#include <vector>
#include <utility>
#include "runtime_control.hpp"

namespace DesktopControlProbe {
struct Handle {
    HANDLE value=nullptr;
    Handle()=default;
    Handle(const Handle&)=delete;
    Handle& operator=(const Handle&)=delete;
    ~Handle(){close();}
    void close(){if(value && value!=INVALID_HANDLE_VALUE)CloseHandle(value);value=nullptr;}
};

struct Result {
    std::string status="unavailable";
    nlohmann::json controls=nlohmann::json::array();
};

inline Result read(const std::string& window,bool ocr){
    if(RuntimeControl::isPauseRequested())return {"cancelled"};
    wchar_t systemDirectory[MAX_PATH]{};
    const UINT systemLength=GetSystemDirectoryW(systemDirectory,MAX_PATH);
    if(!systemLength || systemLength>=MAX_PATH)return {};
    const std::wstring powershell=std::wstring(systemDirectory,systemLength)+L"\\WindowsPowerShell\\v1.0\\powershell.exe";
    SECURITY_ATTRIBUTES inherit{sizeof(inherit),nullptr,TRUE};
    Handle output,childOutput,nul,child;
    if(!CreatePipe(&output.value,&childOutput.value,&inherit,0) ||
       !SetHandleInformation(output.value,HANDLE_FLAG_INHERIT,0))return {};
    nul.value=CreateFileW(L"NUL",GENERIC_READ|GENERIC_WRITE,FILE_SHARE_READ|FILE_SHARE_WRITE,&inherit,OPEN_EXISTING,0,nullptr);
    if(nul.value==INVALID_HANDLE_VALUE)return {};

    STARTUPINFOEXW startup{};
    startup.StartupInfo.cb=sizeof(startup);
    startup.StartupInfo.dwFlags=STARTF_USESTDHANDLES;
    startup.StartupInfo.hStdInput=nul.value;
    startup.StartupInfo.hStdOutput=childOutput.value;
    startup.StartupInfo.hStdError=nul.value;
    SIZE_T attributeSize=0;
    InitializeProcThreadAttributeList(nullptr,1,0,&attributeSize);
    std::vector<unsigned char> attributes(attributeSize);
    startup.lpAttributeList=reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(attributes.data());
    if(!InitializeProcThreadAttributeList(startup.lpAttributeList,1,0,&attributeSize))return {};
    HANDLE inherited[]{nul.value,childOutput.value};
    std::wstring command=L"\""+powershell+L"\" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File tools/Find-NovaDesktopControl.ps1 -Window ";
    command.append(window.begin(),window.end());
    if(ocr)command+=L" -Ocr";
    PROCESS_INFORMATION process{};
    const bool started=UpdateProcThreadAttribute(startup.lpAttributeList,0,PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
        inherited,sizeof(inherited),nullptr,nullptr) && CreateProcessW(powershell.c_str(),command.data(),nullptr,nullptr,TRUE,
        CREATE_NO_WINDOW|EXTENDED_STARTUPINFO_PRESENT,nullptr,nullptr,&startup.StartupInfo,&process);
    DeleteProcThreadAttributeList(startup.lpAttributeList);
    if(!started)return {};
    child.value=process.hProcess;
    CloseHandle(process.hThread);
    childOutput.close();

    const auto deadline=GetTickCount64()+6000;
    std::array<char,4096> buffer{};
    std::string data;
    for(;;){
        if(RuntimeControl::isPauseRequested() || GetTickCount64()>=deadline){
            TerminateProcess(child.value,1);
            return {RuntimeControl::isPauseRequested()?"cancelled":"timeout"};
        }
        DWORD available=0;
        if(PeekNamedPipe(output.value,nullptr,0,nullptr,&available,nullptr) && available){
            DWORD received=0;
            if(!ReadFile(output.value,buffer.data(),(std::min)(available,static_cast<DWORD>(buffer.size())),&received,nullptr)){
                TerminateProcess(child.value,1);
                return {};
            }
            data.append(buffer.data(),received);
            if(data.size()>1024*1024){TerminateProcess(child.value,1);return {"output_limit"};}
            continue;
        }
        if(WaitForSingleObject(child.value,15)==WAIT_OBJECT_0){
            if(PeekNamedPipe(output.value,nullptr,0,nullptr,&available,nullptr) && available)continue;
            break;
        }
    }
    DWORD code=0;
    if(!GetExitCodeProcess(child.value,&code) || code!=0)return {};
    auto controls=nlohmann::json::parse(data,nullptr,false);
    if(!controls.is_array())return {"invalid_output"};
    return {controls.empty()?"no_visible_text":"ok",std::move(controls)};
}
}
