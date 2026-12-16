#pragma once
#include <string>
#include <vector>
#include "llm_client.hpp"
#include "effect_assurance.hpp"

enum class RuntimeOutcome { COMPLETED, PARTIAL_SUCCESS, RETRYABLE, NEEDS_USER, EXTERNAL_UNAVAILABLE, FAILED, CANCELLED };
enum class RuntimeCause { NONE, LLM_TIMEOUT, LLM_RATE_LIMIT, LLM_AUTH_ERROR, LLM_PROVIDER_ERROR,
    LLM_INVALID_RESPONSE, LLM_CONNECTION_ERROR, LLM_CONFIGURATION_ERROR, UNSUPPORTED_CAPABILITY, BROWSER_TIMEOUT, STALE_ELEMENT, NO_STATE_CHANGE, AUTH_REQUIRED,
    TARGET_NOT_FOUND, ALREADY_EXISTS, ACCESS_DENIED, VALIDATION_ERROR, ITERATION_LIMIT, EVIDENCE_UNAVAILABLE, INVALID_PLAN, INVALID_UTF8, TARGET_AMBIGUOUS, TARGET_CONFIRMATION, EFFECT_CONFIRMATION, MISSING_INFORMATION, STRATEGY_GUIDANCE, USER_ACTION_REQUIRED, AUTHENTICATION_REQUIRED, UNSUPPORTED_VERIFICATION, UNKNOWN };
inline const char* outcomeName(RuntimeOutcome value) {
    switch (value) {
#define OUTCOME_CASE(v) case RuntimeOutcome::v: return #v;
        OUTCOME_CASE(COMPLETED) OUTCOME_CASE(PARTIAL_SUCCESS) OUTCOME_CASE(RETRYABLE)
        OUTCOME_CASE(NEEDS_USER) OUTCOME_CASE(EXTERNAL_UNAVAILABLE) OUTCOME_CASE(FAILED) OUTCOME_CASE(CANCELLED)
#undef OUTCOME_CASE
    }
    return "FAILED";
}
inline const char* causeName(RuntimeCause value) {
    switch (value) {
#define CAUSE_CASE(v) case RuntimeCause::v: return #v;
        CAUSE_CASE(NONE) CAUSE_CASE(LLM_TIMEOUT) CAUSE_CASE(LLM_RATE_LIMIT) CAUSE_CASE(LLM_AUTH_ERROR)
        CAUSE_CASE(LLM_PROVIDER_ERROR) CAUSE_CASE(LLM_INVALID_RESPONSE) CAUSE_CASE(BROWSER_TIMEOUT)
        CAUSE_CASE(STALE_ELEMENT) CAUSE_CASE(NO_STATE_CHANGE) CAUSE_CASE(AUTH_REQUIRED)
        CAUSE_CASE(TARGET_NOT_FOUND) CAUSE_CASE(ALREADY_EXISTS) CAUSE_CASE(ACCESS_DENIED)
        CAUSE_CASE(VALIDATION_ERROR) CAUSE_CASE(ITERATION_LIMIT) CAUSE_CASE(INVALID_PLAN) CAUSE_CASE(UNKNOWN)
        CAUSE_CASE(INVALID_UTF8)
        CAUSE_CASE(EVIDENCE_UNAVAILABLE) CAUSE_CASE(TARGET_AMBIGUOUS) CAUSE_CASE(TARGET_CONFIRMATION) CAUSE_CASE(EFFECT_CONFIRMATION) CAUSE_CASE(MISSING_INFORMATION) CAUSE_CASE(STRATEGY_GUIDANCE) CAUSE_CASE(USER_ACTION_REQUIRED) CAUSE_CASE(AUTHENTICATION_REQUIRED) CAUSE_CASE(UNSUPPORTED_VERIFICATION)
        CAUSE_CASE(LLM_CONNECTION_ERROR) CAUSE_CASE(LLM_CONFIGURATION_ERROR) CAUSE_CASE(UNSUPPORTED_CAPABILITY)
#undef CAUSE_CASE
    }
    return "UNKNOWN";
}
struct TaskResult {
    RuntimeOutcome outcome = RuntimeOutcome::FAILED;
    bool conversational = false;
    RuntimeCause cause = RuntimeCause::UNKNOWN;
    std::string message;
    std::vector<std::string> verifiedProgress;
    std::string blockedStage;
    std::string lastExecutionIssue;
    std::string recovery;
    std::string answer;
    std::string spokenAnswer;
    std::string savedDraftPath;
    EffectAssurance effectAssurance=EffectAssurance::UNAVAILABLE;
    std::vector<EffectReport> effects;
};
inline RuntimeCause dependencyCause(LLMFailureCategory category) {
    switch (category) {
        case LLMFailureCategory::CANCELLED: return RuntimeCause::USER_ACTION_REQUIRED;
        case LLMFailureCategory::TIMEOUT: return RuntimeCause::LLM_TIMEOUT;
        case LLMFailureCategory::RATE_LIMIT: return RuntimeCause::LLM_RATE_LIMIT;
        case LLMFailureCategory::AUTH_ERROR: return RuntimeCause::LLM_AUTH_ERROR;
        case LLMFailureCategory::INVALID_RESPONSE: return RuntimeCause::LLM_INVALID_RESPONSE;
        case LLMFailureCategory::INVALID_UTF8: return RuntimeCause::INVALID_UTF8;
        case LLMFailureCategory::CONNECTION_ERROR: return RuntimeCause::LLM_CONNECTION_ERROR;
        case LLMFailureCategory::CONFIGURATION_ERROR: return RuntimeCause::LLM_CONFIGURATION_ERROR;
        default: return RuntimeCause::LLM_PROVIDER_ERROR;
    }
}
