#pragma once
#include <functional>
#include <memory>
#include <string>
#include <filesystem>

// Local Windows speech grammar; no provider requests or audio files.
// Owns the microphone only while enabled, including TTS and its grace periods.
class VoiceInterrupt {
public:
    struct Recognition {
        bool accepted=false;
        // Only a supported canonical command is retained; arbitrary background
        // recognition text/audio must never be copied into logs.
        std::string trigger,reason;
        int phraseConfidence=-1,addressConfidence=-1;
        float engineConfidence=0;
    };
    using Sink=std::function<void(const std::string&)>;
    VoiceInterrupt(std::function<void()> interrupted,Sink status={});
    ~VoiceInterrupt();
    void setEnabled(bool enabled);
    static bool isInterrupt(const std::string& text);
    static Recognition evaluateRecognition(const std::string& text,int phraseConfidence,int addressConfidence,float engineConfidence=0);
    static std::string diagnostic(const Recognition& recognition);
    static bool processRecognition(const std::string& text,int phraseConfidence,int addressConfidence,float engineConfidence,const std::function<void()>& interrupted,const Sink& status={});
    // Offline acceptance seam: replay a local WAV through the same Windows
    // recognizer/grammar/result gate. Never opens a mic or speaker.
    static bool replayWave(const std::filesystem::path& path,const std::function<void()>& interrupted,const Sink& status={},unsigned timeoutMs=30000);
private:
    struct Impl;std::unique_ptr<Impl> impl_;
};
