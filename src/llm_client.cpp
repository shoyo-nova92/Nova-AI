#include "chatgpt_client.hpp"
#include "openrouter_keys.hpp"
#include <curl/curl.h>
#include "llm_client.hpp"
#include "runtime_control.hpp"
#include "utf8_text.hpp"
#include <nlohmann/json.hpp>
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cctype>
#include <cstdlib>
#include <iostream>
#include <map>
#include <mutex>
#include <vector>
using nlohmann::json;
namespace {
size_t writeCallback(void* data, size_t size, size_t count, void* target) {
    const size_t bytes = size * count;
    auto& out = *static_cast<string*>(target);
    if (out.size() + bytes > 8 * 1024 * 1024) return 0;
    out.append(static_cast<char*>(data), bytes);
    return bytes;
}
string setting(const string& name, const string& fallback = "") {
    const auto* value = getenv(name.c_str());
    return value && *value ? value : fallback;
}
long boundedSetting(const string& name, long fallback, long minimum, long maximum) {
    try { const auto text=setting(name); size_t used=0; const long n=stol(text,&used); return used==text.size() && n>=minimum && n<=maximum ? n : fallback; }
    catch (...) { return fallback; }
}
std::atomic<size_t> activeKeyIndex{0};
std::mutex modelMutex;
std::map<string,string> successfulModels;

string rateLimitSource(const string& response) {
    const auto parsed = json::parse(response, nullptr, false);
    if (!parsed.is_object() || !parsed.contains("error") || !parsed["error"].is_object()) return {};
    const auto& error = parsed["error"];
    if (!error.contains("metadata") || !error["metadata"].is_object()) return {};
    const auto& metadata = error["metadata"];
    if (!metadata.contains("limit_source") || !metadata["limit_source"].is_string()) return {};
    return metadata["limit_source"].get<string>();
}
bool fallbackEligible(LLMFailureCategory category) {
    return category==LLMFailureCategory::TIMEOUT || category==LLMFailureCategory::CONNECTION_ERROR ||
        category==LLMFailureCategory::PROVIDER_ERROR || category==LLMFailureCategory::RATE_LIMIT;
}
}
LLMFailureCategory classifyLLMFailure(int curlCode, long status) {
    if(curlCode==CURLE_ABORTED_BY_CALLBACK)return LLMFailureCategory::CANCELLED;
    if (curlCode == CURLE_OPERATION_TIMEDOUT) return LLMFailureCategory::TIMEOUT;
    if (curlCode != CURLE_OK) return LLMFailureCategory::CONNECTION_ERROR;
    if (status == 401 || status == 403) return LLMFailureCategory::AUTH_ERROR;
    if (status == 429) return LLMFailureCategory::RATE_LIMIT;
    if (status < 200 || status >= 300) return LLMFailureCategory::PROVIDER_ERROR;
    return LLMFailureCategory::NONE;
}
LLMResponse LLMClient::generate(const string& prompt) {
    return generate("You are Nova, a helpful AI assistant.", prompt);
}
LLMResponse LLMClient::generate(const string& systemPrompt, const string& userPrompt, const string& role) {
    LLMResponse result{};
    try {
        Utf8::require(systemPrompt, "llm."+role+".system_prompt");
        Utf8::require(userPrompt, "llm."+role+".user_prompt");
    } catch (const Utf8::Error& error) {
        result.failureCategory=LLMFailureCategory::INVALID_UTF8; result.message=error.what(); return result;
    }
    const bool experiment = setting("NOVA_CHATGPT_EXPERIMENT") == "1";
    if (experiment && setting("NOVA_EXPERIMENT_ARM") != "nemotron") {
        const auto began = chrono::steady_clock::now();
        auto primary = ChatGPT::generate(systemPrompt, userPrompt, role);
        cout << "[LLM] role=" << role << " model=chatgpt latency_ms="
             << chrono::duration_cast<chrono::milliseconds>(chrono::steady_clock::now()-began).count()
             << " status=" << primary.message << " category=" << llmFailureName(primary.failureCategory) << '\n';
        if (primary.success || primary.failureCategory == LLMFailureCategory::CANCELLED) return primary;
        cout << "[LLM_MODEL_FAILOVER] role=" << role << " from=chatgpt to=nemotron\n";
    }
    string roleKey=role;
    transform(roleKey.begin(),roleKey.end(),roleKey.begin(),[](unsigned char c){return static_cast<char>(toupper(c));});
    const auto keys = openRouterKeys(roleKey);
    if (keys.empty()) {
        result.failureCategory=LLMFailureCategory::CONFIGURATION_ERROR;
        result.message="Configure OPENROUTER_API_KEY or OPENROUTER_API_KEYS.";
        return result;
    }
    const auto firstKey = activeKeyIndex.load() % keys.size();
    const string model=experiment ? setting("NOVA_EXPERIMENT_NEMOTRON","nvidia/nemotron-3-ultra-550b-a55b:free") : setting("NOVA_"+roleKey+"_MODEL",role=="conversation" ? "google/gemma-4-26b-a4b-it:free" : setting("NOVA_MODEL","nvidia/nemotron-3-ultra-550b-a55b:free"));
    vector<string> models{model};
    const string fallback=setting("NOVA_"+roleKey+"_FALLBACK_MODEL",setting("NOVA_FALLBACK_MODEL"));
    if (!experiment && !fallback.empty() && fallback!=model) models.push_back(fallback);
    if (models.size() > 1) {
        const std::scoped_lock lock(modelMutex);
        const auto last = successfulModels.find(roleKey);
        if (last != successfulModels.end() && last->second == fallback)
            std::swap(models.front(), models.back());
    }
    for (size_t modelIndex = 0; modelIndex < models.size(); ++modelIndex) {
        const auto& selected = models[modelIndex];
        for (size_t attempt = 0; attempt < keys.size(); ++attempt) {
            if (RuntimeControl::isPauseRequested()) {
                result = {};
                result.failureCategory = LLMFailureCategory::CANCELLED;
                result.message = "Provider request paused.";
                return result;
            }
            const auto keyIndex = (firstKey + attempt) % keys.size();
            const auto& key = keys[keyIndex];
            CURL* curl=curl_easy_init();
            if (!curl) { result.failureCategory=LLMFailureCategory::CONFIGURATION_ERROR; result.message="Could not initialize HTTP transport."; return result; }
            json body={{"model",selected},{"messages",json::array({{{"role","system"},{"content",systemPrompt}},{{"role","user"},{"content",userPrompt}}})},
                {"temperature",0},{"max_tokens",boundedSetting("NOVA_MAX_OUTPUT_TOKENS",8192,256,65536)}};
            if(role=="planner" || role=="decomposer" || role=="router")body["response_format"]={{"type","json_object"}};
            string request;
            try { request=Utf8::dump(body,"llm_request"); }
            catch (const Utf8::Error& error) { curl_easy_cleanup(curl); result.failureCategory=LLMFailureCategory::INVALID_UTF8; result.message=error.what(); return result; }
            string response;
            curl_slist* headers=nullptr;
            headers=curl_slist_append(headers,"Content-Type: application/json; charset=utf-8");
            headers=curl_slist_append(headers,("Authorization: Bearer "+key).c_str());
            const auto endpoint=setting("NOVA_LLM_ENDPOINT","https://openrouter.ai/api/v1/chat/completions");
            curl_easy_setopt(curl,CURLOPT_URL,endpoint.c_str());
            curl_easy_setopt(curl,CURLOPT_HTTPHEADER,headers);
            curl_easy_setopt(curl,CURLOPT_POST,1L);
            curl_easy_setopt(curl,CURLOPT_POSTFIELDS,request.c_str());
            curl_easy_setopt(curl,CURLOPT_POSTFIELDSIZE,static_cast<long>(request.size()));
            curl_easy_setopt(curl,CURLOPT_WRITEFUNCTION,writeCallback);
            curl_easy_setopt(curl,CURLOPT_WRITEDATA,&response);
            curl_easy_setopt(curl,CURLOPT_NOPROGRESS,0L);
            curl_easy_setopt(curl,CURLOPT_XFERINFOFUNCTION,+[](void*,curl_off_t,curl_off_t,curl_off_t,curl_off_t)->int{return RuntimeControl::isPauseRequested()?1:0;});
            curl_easy_setopt(curl,CURLOPT_CONNECTTIMEOUT,boundedSetting("NOVA_LLM_CONNECT_TIMEOUT_SECONDS",10,1,120));
            curl_easy_setopt(curl,CURLOPT_TIMEOUT,boundedSetting("NOVA_LLM_TIMEOUT_SECONDS",90,5,300));
            const auto began=chrono::steady_clock::now();
            const auto code=curl_easy_perform(curl);
            long http=0; curl_easy_getinfo(curl,CURLINFO_RESPONSE_CODE,&http);
            const auto elapsed=chrono::duration_cast<chrono::milliseconds>(chrono::steady_clock::now()-began).count();
            curl_slist_free_all(headers); curl_easy_cleanup(curl);
            result={}; result.httpStatus=http; result.failureCategory=classifyLLMFailure(code,http);
            if (code!=CURLE_OK) result.message="Provider request failed: "+string(curl_easy_strerror(code));
            else if (http<200 || http>=300) {
                result.message="Provider returned HTTP "+to_string(http)+". Check quota/provider availability; retry later.";
                const auto limit = (http == 429 || http == 402) ? rateLimitSource(response) : string{};
                if (http == 429 || http == 402) {
                    result.failureCategory = LLMFailureCategory::RATE_LIMIT;
                    result.message = limit == "openrouter_free_tier_daily"
                        ? "OpenRouter's daily free-model quota is exhausted."
                        : "OpenRouter reported a rate or key spending limit (HTTP " + to_string(http) + ").";
                    result.message += " No configured key returned a completion for this model. Wait for the limit to reset or configure NOVA_PLANNER_FALLBACK_MODEL with a funded model.";
                }
            }
            else {
                string invalidResponse = "Provider returned a response body that was not valid JSON.";
                try {
                    const auto parsed=json::parse(response);
                    invalidResponse = "Provider response did not contain a completion choice.";
                    const auto& choice=parsed.at("choices").at(0);
                    invalidResponse = "Provider returned an invalid completion choice.";
                    if (!choice.is_object()) throw runtime_error(invalidResponse);
                    if(choice.contains("finish_reason") && choice["finish_reason"]=="length"){
                        invalidResponse = "Provider stopped at its output token limit before completing the response.";
                        throw runtime_error(invalidResponse);
                    }
                    invalidResponse = "Provider completion did not contain usable message text.";
                    const auto& content=choice.at("message").at("content");
                    if (!content.is_string() || content.get_ref<const string&>().find_first_not_of(" \t\r\n")==string::npos)
                        throw runtime_error(invalidResponse);
                    result.content=content.get<string>();
                    Utf8::require(result.content,"llm_response."+role);
                    result.success=true; result.message="LLM response received."; result.failureCategory=LLMFailureCategory::NONE;
                } catch (const Utf8::Error& error) { result.failureCategory=LLMFailureCategory::INVALID_UTF8; result.message=error.what(); }
                catch (const exception&) { result.failureCategory=LLMFailureCategory::INVALID_RESPONSE; result.message=invalidResponse; }
            }
            // Metadata only: never emit credentials, prompts, page text or provider identifiers.
            cout << "[LLM] role=" << role << " model=" << selected << " request_bytes=" << request.size()
                 << " response_bytes=" << response.size() << " latency_ms=" << elapsed << " http=" << http
                 << " category=" << llmFailureName(result.failureCategory) << '\n';
            if (result.success) {
                activeKeyIndex.store(keyIndex);
                if (models.size() > 1) {
                    const std::scoped_lock lock(modelMutex);
                    successfulModels[roleKey] = selected;
                }
                return result;
            }
            if (result.failureCategory != LLMFailureCategory::RATE_LIMIT) break;
            if (rateLimitSource(response) == "upstream_provider_shared_pool") {
                cout << "[LLM_PROVIDER_LIMIT] Shared provider quota exhausted for " << selected << "; switching models if configured.\n";
                break;
            }
            if (attempt + 1 < keys.size())
                cout << "[LLM_KEY_FAILOVER] Retrying the same model with the next configured key.\n";
        }
        if (!fallbackEligible(result.failureCategory)) return result;
        if (modelIndex + 1 < models.size())
            cout << "[LLM_MODEL_FAILOVER] role=" << role << " from=" << selected << " to=" << models[modelIndex+1]
                 << " category=" << llmFailureName(result.failureCategory) << '\n';
    }
    if (result.failureCategory == LLMFailureCategory::TIMEOUT) {
        result.message += " Request deadline: " + to_string(boundedSetting("NOVA_LLM_TIMEOUT_SECONDS",90,5,300)) + " seconds.";
        result.message += models.size() == 1 ? " No alternate model configured for this role." :
            " No configured model returned a completion in this attempt.";
    }
    return result;
}
