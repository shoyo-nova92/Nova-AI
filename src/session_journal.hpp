#pragma once
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#endif
#include <nlohmann/json.hpp>
#include <filesystem>
#include <fstream>
#include <chrono>
#include <ctime>
#include <iomanip>
#include <sstream>
#include <atomic>
#include <thread>

namespace SessionJournal {
inline std::string timestamp(bool filename=false) {
    const auto now=std::chrono::system_clock::now();
    const auto instant=std::chrono::system_clock::to_time_t(now);
    std::tm utc{};
#ifdef _WIN32
    gmtime_s(&utc,&instant);
#else
    gmtime_r(&instant,&utc);
#endif
    std::ostringstream out;out<<std::put_time(&utc,filename?"%Y-%m-%d_%H-%M-%S":"%Y-%m-%dT%H:%M:%S");
    out<<'.'<<std::setfill('0')<<std::setw(3)<<(std::chrono::duration_cast<std::chrono::milliseconds>(now.time_since_epoch()).count()%1000)<<'Z';
    return out.str();
}
inline std::filesystem::path create() {
    static std::atomic<unsigned> sequence{0};
    auto root=std::filesystem::absolute("logs/sessions");
    std::filesystem::create_directories(root);
    for(;;){auto path=root/(timestamp(true)+"-"+std::to_string(++sequence));if(std::filesystem::create_directory(path))return path;}
}
inline void append(const std::filesystem::path& file,const nlohmann::json& value) {
    std::ofstream out(file,std::ios::binary|std::ios::app);out<<value.dump()<<'\n';out.flush();
    if(!out)throw std::runtime_error("Cannot append session journal");
}
inline void snapshot(const std::filesystem::path& file,const nlohmann::json& value) {
    auto temp=file;temp+=".tmp";
    {std::ofstream out(temp,std::ios::binary|std::ios::trunc);out<<value.dump(2)<<'\n';out.flush();if(!out)throw std::runtime_error("Cannot write session snapshot");}
#ifdef _WIN32
    // Windows rename cannot replace an existing file. Keep the last snapshot
    // readable until its complete replacement is ready.
    DWORD error=0;
    for(unsigned attempt=0;attempt<100;++attempt){
        if(MoveFileExW(temp.c_str(),file.c_str(),MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH))return;
        error=GetLastError();if(error!=ERROR_SHARING_VIOLATION && error!=ERROR_LOCK_VIOLATION && error!=ERROR_ACCESS_DENIED)break;
        // Readers and antivirus can briefly deny delete-sharing on Windows.
        // Retain the previous complete snapshot while retrying the replacement.
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
    }
    throw std::runtime_error("Cannot replace session snapshot (Windows error "+std::to_string(error)+")");
#else
    std::filesystem::rename(temp,file);
#endif
}
}
