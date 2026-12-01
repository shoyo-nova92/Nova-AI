#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <sapi.h>
#include <sphelper.h>
#include "voice_interrupt.hpp"
#include <algorithm>
#include <atomic>
#include <condition_variable>
#include <mutex>
#include <thread>
#include <vector>
#include <sstream>
#include <cmath>
#include <chrono>
#include <nlohmann/json.hpp>

namespace {
// Assistant address and explicit command form one recognition rule. A name on
// its own never pauses work, and a bare command never bypasses the address.
const std::vector<std::wstring> commands=[] {
    std::vector<std::wstring> result;
    for(const auto* address:{L"nova",L"hey nova"})for(const auto* command:{L"stop",L"pause",L"wait"}){
        result.push_back(std::wstring(address)+L" "+command);
        result.push_back(std::wstring(address)+L" please "+command);
        result.push_back(std::wstring(address)+L" "+command+L" please");
    }
    for(const auto* address:{L"nova",L"hey nova"}){
        std::wstring repeated=std::wstring(address)+L" stop";
        for(unsigned count=2;count<=8;++count){repeated+=L" stop";result.push_back(repeated);}
    }
    return result;
}();
std::string canonical(const std::string& text){
    std::string value;for(unsigned char c:text){
        if(c<128 && std::isalnum(c))value+=static_cast<char>(std::tolower(c));
        else if(!value.empty() && value.back()!=' ')value+=' ';
    }
    if(!value.empty() && value.back()==' ')value.pop_back();return value;
}
template<class T>struct Release{void operator()(T* value)const{if(value)value->Release();}};
template<class T>using Com=std::unique_ptr<T,Release<T>>;
void require(HRESULT value){if(FAILED(value))throw std::runtime_error("Windows speech recognition unavailable (HRESULT "+std::to_string(static_cast<unsigned long>(value))+"). Install a Windows speech language/recognizer and check microphone access. Ctrl+Alt+P remains available.");}
Com<ISpObjectToken> defaultToken(const wchar_t* category){
    ISpObjectTokenCategory* rawCategory=nullptr;require(CoCreateInstance(CLSID_SpObjectTokenCategory,nullptr,CLSCTX_INPROC_SERVER,IID_ISpObjectTokenCategory,reinterpret_cast<void**>(&rawCategory)));Com<ISpObjectTokenCategory> tokens(rawCategory);require(tokens->SetId(category,FALSE));
    wchar_t* identity=nullptr;require(tokens->GetDefaultTokenId(&identity));
    ISpObjectToken* rawToken=nullptr;auto status=CoCreateInstance(CLSID_SpObjectToken,nullptr,CLSCTX_INPROC_SERVER,IID_ISpObjectToken,reinterpret_cast<void**>(&rawToken));Com<ISpObjectToken> token(rawToken);
    if(SUCCEEDED(status))status=token->SetId(nullptr,identity,FALSE);CoTaskMemFree(identity);require(status);return token;
}
struct RecognitionSession {
    Com<ISpRecognizer> recognizer;
    Com<ISpRecoContext> context;
    Com<ISpRecoGrammar> grammar;
    explicit RecognitionSession(IUnknown* input,ULONGLONG interests){
        ISpRecognizer* rawRecognizer=nullptr;require(CoCreateInstance(CLSID_SpInprocRecognizer,nullptr,CLSCTX_INPROC_SERVER,IID_ISpRecognizer,reinterpret_cast<void**>(&rawRecognizer)));recognizer.reset(rawRecognizer);
        auto token=defaultToken(SPCAT_RECOGNIZERS);require(recognizer->SetRecognizer(token.get()));require(recognizer->SetInput(input,TRUE));
        ISpRecoContext* rawContext=nullptr;require(recognizer->CreateRecoContext(&rawContext));context.reset(rawContext);
        require(context->SetNotifyWin32Event());require(context->SetInterest(interests,interests));
        ISpRecoGrammar* rawGrammar=nullptr;require(context->CreateGrammar(1,&rawGrammar));grammar.reset(rawGrammar);
        SPSTATEHANDLE rule=nullptr;require(grammar->GetRule(L"Interrupt",1,SPRAF_TopLevel|SPRAF_Active,TRUE,&rule));
        for(const auto& command:commands)require(grammar->AddWordTransition(rule,nullptr,command.c_str(),L" ",SPWT_LEXICAL,1,nullptr));
        require(grammar->Commit(0));require(grammar->SetRuleState(nullptr,nullptr,SPRS_ACTIVE));require(recognizer->SetRecoState(SPRST_ACTIVE_ALWAYS));
    }
    ~RecognitionSession(){if(recognizer){recognizer->SetRecoState(SPRST_INACTIVE_WITH_PURGE);recognizer->SetInput(nullptr,FALSE);}}
};
bool processResult(ISpRecoResult* result,const std::function<void()>& interrupted,const VoiceInterrupt::Sink& status){
    SPPHRASE* phrase=nullptr;
    if(!result || FAILED(result->GetPhrase(&phrase)) || !phrase)return false;
    const auto phraseConfidence=phrase->Rule.Confidence;
    const auto engineConfidence=phrase->Rule.SREngineConfidence;
    int addressConfidence=SP_LOW_CONFIDENCE;
    // Require high confidence in the actual address tokens, not merely the
    // whole phrase that happened to win the grammar.
    for(ULONG index=0;phrase->pElements && index<phrase->Rule.ulCountOfElements && index<2;++index){
        const auto& element=phrase->pElements[phrase->Rule.ulFirstElement+index];
        if(element.pszLexicalForm && _wcsicmp(element.pszLexicalForm,L"nova")==0){addressConfidence=element.ActualConfidence;break;}
        if(!element.pszLexicalForm || _wcsicmp(element.pszLexicalForm,L"hey")!=0 || element.ActualConfidence!=SP_HIGH_CONFIDENCE)break;
    }
    wchar_t* rawText=nullptr;const auto textStatus=result->GetText(0,SP_GETWHOLEPHRASE,FALSE,&rawText,nullptr);
    std::string text;
    if(SUCCEEDED(textStatus) && rawText){const int size=WideCharToMultiByte(CP_UTF8,0,rawText,-1,nullptr,0,nullptr,nullptr);if(size>1){text.resize(size);WideCharToMultiByte(CP_UTF8,0,rawText,-1,text.data(),size,nullptr,nullptr);text.resize(size-1);}}
    CoTaskMemFree(rawText);CoTaskMemFree(phrase);
    return VoiceInterrupt::processRecognition(text,phraseConfidence,addressConfidence,engineConfidence,interrupted,status);
}
}
bool VoiceInterrupt::isInterrupt(const std::string& text){
    const auto value=canonical(text);
    return std::any_of(commands.begin(),commands.end(),[&](const auto& command){return std::string(command.begin(),command.end())==value;});
}
VoiceInterrupt::Recognition VoiceInterrupt::evaluateRecognition(const std::string& text,int phraseConfidence,int addressConfidence,float engineConfidence){
    Recognition result;result.phraseConfidence=phraseConfidence;result.addressConfidence=addressConfidence;
    // SAPI engine confidence is engine-specific, not a calibrated probability.
    result.engineConfidence=std::isfinite(engineConfidence)?engineConfidence:0;
    if(!isInterrupt(text)){result.reason="unaddressed_or_unsupported";return result;}
    result.trigger=canonical(text);
    if(phraseConfidence!=SP_HIGH_CONFIDENCE){result.reason="phrase_confidence_not_high";return result;}
    if(addressConfidence!=SP_HIGH_CONFIDENCE){result.reason="address_confidence_not_high";return result;}
    result.accepted=true;result.reason="addressed_explicit_command";return result;
}
std::string VoiceInterrupt::diagnostic(const Recognition& recognition){
    return nlohmann::json{{"event","voice_interrupt_recognition"},{"source","sapi_local_wake_name_gate"},{"accepted",recognition.accepted},
        {"trigger",recognition.trigger.empty()?nlohmann::json(nullptr):nlohmann::json(recognition.trigger)},{"reason",recognition.reason},
        {"confidence",{{"phrase",recognition.phraseConfidence},{"address",recognition.addressConfidence},{"engine",recognition.engineConfidence},{"categorical_scale","SAPI low=-1 normal=0 high=1; engine score is uncalibrated"}}}}.dump();
}
bool VoiceInterrupt::processRecognition(const std::string& text,int phraseConfidence,int addressConfidence,float engineConfidence,const std::function<void()>& interrupted,const Sink& status){
    const auto recognition=evaluateRecognition(text,phraseConfidence,addressConfidence,engineConfidence);
    if(status)try{status(diagnostic(recognition));}catch(...){/* Diagnostics cannot authorize a pause. */}
    if(recognition.accepted && interrupted)interrupted();
    return recognition.accepted;
}
bool VoiceInterrupt::replayWave(const std::filesystem::path& path,const std::function<void()>& interrupted,const Sink& status,unsigned timeoutMs){
    const auto initialized=CoInitializeEx(nullptr,COINIT_APARTMENTTHREADED);require(initialized);
    struct Apartment{~Apartment(){CoUninitialize();}} apartment;
    ISpStream* rawStream=nullptr;require(CoCreateInstance(CLSID_SpStream,nullptr,CLSCTX_INPROC_SERVER,IID_ISpStream,reinterpret_cast<void**>(&rawStream)));Com<ISpStream> stream(rawStream);
    require(stream->BindToFile(path.c_str(),SPFM_OPEN_READONLY,nullptr,nullptr,0));
    RecognitionSession session(stream.get(),SPFEI(SPEI_RECOGNITION)|SPFEI(SPEI_END_SR_STREAM));
    const auto deadline=std::chrono::steady_clock::now()+std::chrono::milliseconds(timeoutMs);
    while(std::chrono::steady_clock::now()<deadline){
        if(WaitForSingleObject(session.context->GetNotifyEventHandle(),25)!=WAIT_OBJECT_0)continue;
        SPEVENT event{};ULONG fetched=0;
        while(session.context->GetEvents(1,&event,&fetched)==S_OK && fetched){
            if(event.eEventId==SPEI_RECOGNITION){Com<ISpRecoResult> result(reinterpret_cast<ISpRecoResult*>(event.lParam));processResult(result.get(),interrupted,status);}
            else if(event.eEventId==SPEI_END_SR_STREAM)return true;
        }
    }
    return false;
}
struct VoiceInterrupt::Impl {
    std::function<void()> interrupted;Sink status;std::mutex mutex;std::condition_variable changed;
    bool enabled=false,closing=false,released=true;std::thread worker;
    Impl(std::function<void()> callback,Sink sink):interrupted(std::move(callback)),status(std::move(sink)),worker([this]{run();}){}
    void report(const std::string& message){if(status)try{status(message);}catch(...){}}
    bool active(){std::lock_guard lock(mutex);return enabled && !closing;}
    void listen(){
        auto audioToken=defaultToken(SPCAT_AUDIOIN);ISpAudio* rawInput=nullptr;require(audioToken->CreateInstance(nullptr,CLSCTX_INPROC_SERVER,IID_ISpAudio,reinterpret_cast<void**>(&rawInput)));Com<ISpAudio> input(rawInput);
        RecognitionSession session(input.get(),SPFEI(SPEI_RECOGNITION));
        report("Interrupt listener ready. Address Nova with a command, for example 'Nova, stop'. Background speech and the name alone do not pause work.");
        while(active()){
            if(WaitForSingleObject(session.context->GetNotifyEventHandle(),25)!=WAIT_OBJECT_0)continue;
            SPEVENT event{};ULONG fetched=0;
            while(session.context->GetEvents(1,&event,&fetched)==S_OK && fetched){
                // SPEI_RECOGNITION transfers one COM reference to lParam.
                Com<ISpRecoResult> result(reinterpret_cast<ISpRecoResult*>(event.lParam));
                if(event.eEventId!=SPEI_RECOGNITION || !active())continue;
                processResult(result.get(),interrupted,[&](const auto& message){report(message);});
            }
        }
    }
    void run(){
        const auto initialized=CoInitializeEx(nullptr,COINIT_APARTMENTTHREADED);
        while(true){
            {std::unique_lock lock(mutex);changed.wait(lock,[&]{return enabled||closing;});if(closing)break;released=false;}
            try{require(initialized);listen();}catch(const std::exception& error){report(error.what());std::unique_lock lock(mutex);changed.wait(lock,[&]{return !enabled||closing;});}
            {std::lock_guard lock(mutex);released=true;changed.notify_all();}
        }
        if(SUCCEEDED(initialized))CoUninitialize();
    }
};
VoiceInterrupt::VoiceInterrupt(std::function<void()> callback,Sink status):impl_(std::make_unique<Impl>(std::move(callback),std::move(status))){}
VoiceInterrupt::~VoiceInterrupt(){{std::lock_guard lock(impl_->mutex);impl_->closing=true;impl_->enabled=false;impl_->changed.notify_all();}impl_->worker.join();}
void VoiceInterrupt::setEnabled(bool enabled){std::unique_lock lock(impl_->mutex);impl_->enabled=enabled;impl_->changed.notify_all();if(!enabled)impl_->changed.wait(lock,[&]{return impl_->released;});}
