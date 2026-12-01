#include "speech_output.hpp"
#include "voice_interrupt.hpp"
#include "utf8_text.hpp"
#include <nlohmann/json.hpp>
#include <iostream>
#include <iterator>
#include <thread>
#include <limits>
using nlohmann::json;
int main(int argc,char** argv){
    if(argc>1){auto options=SpeechOptions::fromEnvironment();const std::string mode=argv[1];
        if(mode=="--recognition-replay" && argc>2){
            unsigned interruptions=0;json diagnostics=json::array();
            try{
                const bool completed=VoiceInterrupt::replayWave(Utf8::toPath(argv[2]),[&]{++interruptions;},[&](const auto& message){diagnostics.push_back(json::parse(message));});
                std::cout<<json{{"completed",completed},{"interruptions",interruptions},{"diagnostics",diagnostics}}.dump()<<'\n';return completed?0:2;
            }catch(const std::exception& error){std::cout<<json{{"completed",false},{"error",error.what()}}.dump()<<'\n';return 2;}
        }
        if(mode=="--listener-probe"){
            VoiceInterrupt listener([]{},[](const auto& message){std::cout<<"MIC "<<message<<'\n';});listener.setEnabled(true);
            std::this_thread::sleep_for(std::chrono::seconds(2));listener.setEnabled(false);return 0;
        }
        if(mode=="--synthesize"){
            const std::string text((std::istreambuf_iterator<char>(std::cin)),{});const auto result=SpeechClient(options).synthesize(text);
            if(result.success && argc>2)SpeechOutput::saveWave(Utf8::toPath(argv[2]),result.audio);
            std::cout<<json{{"success",result.success},{"category",result.category},{"http_status",result.httpStatus},{"sample_rate",result.audio.sampleRate},{"bytes",result.audio.pcm.size()},{"retry_after",result.retryAfterSeconds}}.dump()<<'\n';return result.success?0:2;
        }
        SpeechOutput output(options,[](const auto& status){std::cout<<"STATUS "<<status<<'\n';});
        if(mode=="--queue-probe"){output.speak("Earlier progress",NarrationKind::PROGRESS);std::this_thread::sleep_for(std::chrono::milliseconds(100));output.speak("Obsolete progress",NarrationKind::PROGRESS);output.speak("Task complete. The requested work is done.",NarrationKind::REPLY);}
        else if(mode=="--interrupt-probe"){output.speak("Earlier progress",NarrationKind::PROGRESS);std::this_thread::sleep_for(std::chrono::milliseconds(150));output.interrupt();}
        else if(mode=="--cooldown-probe"){output.speak("First reply");output.waitUntilIdle(std::chrono::seconds(5));output.speak("Second reply");}
        else if(mode=="--progress-probe"){output.speak("Inspecting your connected page",NarrationKind::PROGRESS);output.waitUntilIdle(std::chrono::seconds(5));output.speak("Today's summary is ready",NarrationKind::REPLY);}
        else {const std::string text((std::istreambuf_iterator<char>(std::cin)),{});output.speak(text);}
        const bool idle=output.waitUntilIdle(std::chrono::seconds(mode=="--speak"?120:10));std::cout<<"IDLE="<<idle<<'\n';return idle?0:1;
    }
    unsigned failures=0;const auto check=[&](const char* name,bool pass){std::cout<<name<<": "<<(pass?"PASS":"FAIL")<<'\n';if(!pass)++failures;};
    check("interruptions_require_nova_address_and_explicit_command",VoiceInterrupt::isInterrupt("Nova, stop!") && VoiceInterrupt::isInterrupt("Hey Nova stop stop") && !VoiceInterrupt::isInterrupt("Stop, stop, stop!") && !VoiceInterrupt::isInterrupt("Hey Nova") && !VoiceInterrupt::isInterrupt("Open the bus stop map"));
    {
        unsigned pauses=0,diagnostics=0;bool privateTextLeaked=false;
        const auto pause=[&]{++pauses;};
        const auto diagnostic=[&](const std::string& message){++diagnostics;const auto record=json::parse(message);privateTextLeaked|=message.find("private background conversation")!=std::string::npos;privateTextLeaked|=record.value("source",std::string{})!="sapi_local_wake_name_gate";};
        for(const auto* background:{"Stop", "Pause", "Wait", "Hey hey", "Hey Nova", "Nova", "I told Nova to stop", "Nova stop by after work", "Anova stop", "Stop, stop, stop!", "private background conversation", "No va stop", "stop nova"})VoiceInterrupt::processRecognition(background,1,1,0.99f,pause,diagnostic);
        check("background_recognition_cannot_pause_or_log_private_transcripts",pauses==0 && diagnostics==13 && !privateTextLeaked);
        VoiceInterrupt::processRecognition("Nova stop",0,1,0.99f,pause,diagnostic);
        VoiceInterrupt::processRecognition("Nova stop",1,0,0.99f,pause,diagnostic);
        VoiceInterrupt::processRecognition("Hey Nova stop",-1,1,0.99f,pause,diagnostic);
        VoiceInterrupt::processRecognition("Nova stop",1,-1,0.99f,pause,diagnostic);
        check("low_confidence_phrase_or_wake_name_never_pauses",pauses==0);
        for(const auto* addressed:{"Nova, stop!", "HEY NOVA STOP", "Nova stop stop stop", "Nova please pause", "Hey Nova wait please"})VoiceInterrupt::processRecognition(addressed,1,1,0.8f,pause,diagnostic);
        check("genuine_addressed_barge_in_dispatches_once_per_recognition",pauses==5);
        const auto unknown=VoiceInterrupt::evaluateRecognition("Nova stop",1,1,std::numeric_limits<float>::quiet_NaN());
        const auto record=json::parse(VoiceInterrupt::diagnostic(unknown));
        check("voice_diagnostics_retain_canonical_trigger_and_uncalibrated_confidence",record["trigger"]=="nova stop" && record["confidence"]["phrase"]==1 && record["confidence"]["address"]==1 && record["confidence"]["engine"]==0);
    }
    {
        SpeechOptions grace;grace.playback=true;grace.graceBeforeMs=5000;grace.graceAfterMs=5000;grace.apiKey="unused";
        SpeechOutput output(grace);output.speak("Must be cancelled before synthesis.");std::this_thread::sleep_for(std::chrono::milliseconds(50));
        const bool busy=!output.waitUntilIdle(std::chrono::milliseconds(10));output.interrupt();
        check("five_second_speech_grace_can_be_cancelled_immediately",busy && output.waitUntilIdle(std::chrono::milliseconds(500)));
    }
    auto readable=SpeechOutput::readableText("**Hello Nova.** [Read this](https://example.test)\n```python\nsecret_code()\n```\nConfirm?\nProposed operation: {\"name\":\"internal.operation\"}");
    check("speech_keeps_human_message_and_omits_code_and_internal_json",readable.find("Hello Nova")!=std::string::npos && readable.find("Read this")!=std::string::npos && readable.find("secret_code")==std::string::npos && readable.find("internal.operation")==std::string::npos);
    std::string unicode;for(unsigned i=0;i<150;++i)unicode+="Hello नमस्ते 😀. ";const auto chunks=SpeechOutput::splitText(unicode,200);std::string joined;bool valid=true;
    for(const auto& chunk:chunks){try{Utf8::require(chunk,"speech-test");}catch(...){valid=false;}valid &= chunk.size()<=200;joined+=chunk;}
    check("long_unicode_speech_splits_without_loss_or_invalid_utf8",chunks.size()>1 && valid && joined==unicode);
    SpeechOptions options;options.apiKey="not-used";SpeechClient client(options);check("empty_text_is_rejected_before_network",client.synthesize("").category=="invalid_input");check("oversized_text_is_rejected_before_network",client.synthesize(std::string(5001,'a')).category=="invalid_input");
    auto cancelled=client.synthesize("Hello",[]{return true;});check("cancelled_speech_does_not_contact_provider",cancelled.cancelled);
    return failures?1:0;
}
