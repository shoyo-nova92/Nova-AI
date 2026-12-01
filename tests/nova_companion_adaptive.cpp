#include "adaptive_runtime.hpp"
#include "runtime_control.hpp"

#include <cstdlib>
#include <fstream>
#include <iostream>
#include <string>

using nlohmann::json;

namespace {
constexpr auto origin = "http://127.0.0.1:18001";
constexpr auto element = "fixture-send";
constexpr auto ticket = "private-fixture-ticket";
constexpr auto outgoing = "Mock message appears in the outgoing list";

enum class CommitResult { VISIBLE_EFFECT, NO_EFFECT, LOST_REPLY };

LLMResponse decision(const json& value) {
    return {true, value.dump(), "mock planner"};
}

json step() {
    return {{"id", "goal"}, {"description", "Send the mock message"},
            {"depends_on", json::array()}, {"success_criteria", "The outgoing mock message is visible"}};
}

LLMResponse initialPlan(const std::string&, const std::string&) {
    return decision({{"steps", json::array({step()})}});
}

json operation(std::string name, json parameters = json::object()) {
    return {{"name", std::move(name)}, {"parameters", std::move(parameters)}};
}

LLMResponse choose(const json& action, bool bundled = false, bool forgedTicket = false) {
    json value = {{"status", bundled ? "revise_plan" : "operation"}, {"step_id", "goal"},
                  {"message", "Use the observed mock control"},
                  {"confidence", {{"score", 0.99}, {"needs_confirmation", false}, {"reason", "Mock page context"}}}};
    if (bundled) {
        value["steps"] = json::array({step()});
        value["reason"] = "Use the observed control after examining the mock page";
        value["next_operation"] = action;
    } else {
        value["operation"] = action;
    }
    if (forgedTicket) value["companion_ticket"] = "planner-made-ticket";
    return decision(value);
}

struct Fixture {
    unsigned plannerCalls = 0;
    unsigned prepares = 0;
    unsigned commits = 0;
    unsigned sideEffects = 0;
    bool bundled = false;
    bool forgedTicket = false;
    bool repeat = false;
    bool openFirst = false;
    bool searchFirst = false;
    bool exactTicket = true;
    bool ticketInPlannerContext = false;
    CommitResult result = CommitResult::VISIBLE_EFFECT;
    std::string journal;

    json page() const {
        return {{"session_mode", "companion"}, {"browser_ready", true},
                {"url", origin}, {"active_tab_id", "fixture-tab"},
                {"title", "Mock message board"}, {"auth_required", false},
                {"visible_text", sideEffects && result == CommitResult::VISIBLE_EFFECT ? outgoing : "Send draft"},
                {"elements", json::array({{{"id", element}, {"role", "button"},
                    {"text", "Send mock message"}, {"visible", true}, {"enabled", true}}})}};
    }

    LLMResponse plan(const std::string&, const std::string& context) {
        const auto state = json::parse(context);
        journal = state.at("session_journal").at("evidence_file").get<std::string>();
        ticketInPlannerContext |= context.find(ticket) != std::string::npos;
        ++plannerCalls;
        if (plannerCalls == 1) return choose(operation("browser.observe"));
        if (searchFirst && plannerCalls == 2) return choose(operation("browser.press",{{"element_id","search"},{"key","Enter"}}));
        if (openFirst && plannerCalls == 2) return choose(operation("browser.click",{{"element_id","already-open"}}));
        if (plannerCalls == (openFirst || searchFirst ? 3 : 2) || (repeat && plannerCalls == 3)) {
            return choose(operation("browser.click", {{"element_id", element}}), bundled, forgedTicket);
        }
        // Try claiming success using either visible evidence or the last read
        // observation after the user declined or the action was inconclusive.
        auto evidenceId = std::string("observation_1");
        if (result == CommitResult::VISIBLE_EFFECT && sideEffects) {
            for (const auto& evidence : state.at("recent_evidence")) {
                if (evidence.at("operation") == "browser.click") evidenceId = evidence.at("id").get<std::string>();
            }
        }
        return decision({{"status", "done"}, {"answer", "The mock message was sent."},
                         {"evidence_ids", json::array({evidenceId})}});
    }

    ExecutionResult execute(const PrimitiveOperation& op) {
        ExecutionResult execution{};
        execution.action = op.name;
        execution.status = ExecutionStatus::SUCCESS;
        if (op.name == "browser.observe") {
            execution.browserData = page().dump();
            return execution;
        }
        if (op.name == "browser.ocr") {
            execution.status = ExecutionStatus::FAILED;
            execution.failureCategory = "ocr_unavailable";
            return execution;
        }
        const bool opening=openFirst && op.parameters.elementId=="already-open";
        const bool search=searchFirst && op.name=="browser.press" && op.parameters.elementId=="search";
        if (!search && (op.name != "browser.click" || (op.parameters.elementId != element && !opening))) {
            throw std::runtime_error("Unexpected fixture operation: " + op.name);
        }
        if (op.companionPrepare) {
            ++prepares;
            exactTicket &= op.companionTicket.empty();
            execution.factsJson = json{{"ticket", ticket}, {"preview", {{"origin", origin},
                {"label", search?"Search":opening?"Open mock conversation":"Send mock message"},
                {"search_input", search}, {"context", "Mock conversation A"}}}}.dump();
            return execution;
        }
        ++commits;
        exactTicket &= op.companionTicket == ticket;
        if(opening || search){
            execution.browserData=json{{"success",true},{"session_mode","companion"},
                {"action_outcome","no_observed_change"},{"post_action_observation",page()}}.dump();
            return execution;
        }
        if (result == CommitResult::LOST_REPLY) {
            ++sideEffects;
            execution.status = ExecutionStatus::FAILED;
            execution.failureCategory = "action_unverified";
            execution.message = "The fixture lost the action response after dispatch.";
            return execution;
        }
        if (result == CommitResult::VISIBLE_EFFECT) ++sideEffects;
        execution.browserData = json{{"success", true}, {"session_mode", "companion"},
            {"action_outcome", result == CommitResult::VISIBLE_EFFECT ? "draft_text_observed" : "no_observed_change"},
            {"post_action_observation", page()}}.dump();
        return execution;
    }
};
}

int main() {
    _putenv_s("NOVA_BROWSER_MODE", "companion");
    unsigned failures = 0;
    const auto check = [&](const std::string& label, bool pass) {
        std::cout << label << ": " << (pass ? "PASS" : "FAIL") << '\n';
        if (!pass) ++failures;
    };

    for (const auto& scenario : {"ordinary", "bundled", "forged_ticket", "declined", "paused", "no_effect", "lost_reply"}) {
        const std::string name(scenario);
        RuntimeControl::clearPause();
        Fixture fixture;
        fixture.bundled = name == "bundled";
        fixture.forgedTicket = name == "forged_ticket";
        fixture.repeat = name == "lost_reply";
        if (name == "no_effect") fixture.result = CommitResult::NO_EFFECT;
        if (name == "lost_reply") fixture.result = CommitResult::LOST_REPLY;
        AdaptiveRuntime runtime(initialPlan,
            [&](const auto& system, const auto& context) { return fixture.plan(system, context); },
            [&](const auto& op) { return fixture.execute(op); });
        const auto initial = runtime.start("Send the mock message in conversation A");
        const auto pending = runtime.pending();
        check(name + "_requires_specific_confirmation", initial.outcome == RuntimeOutcome::NEEDS_USER
            && pending && pending->intent.find("Send mock message") != std::string::npos
            && pending->intent.find(origin) != std::string::npos
            && fixture.prepares == 1 && fixture.commits == 0);
        if (!pending) continue;

        if (name == "ordinary") {
            const auto ambiguous = runtime.answer(pending->questionId, "maybe");
            check("ordinary_ambiguous_answer_cannot_dispatch", ambiguous.outcome == RuntimeOutcome::NEEDS_USER
                && runtime.pending() && fixture.commits == 0);
        }
        if (name == "paused") {
            RuntimeControl::requestPause();
            const auto paused = runtime.resume();
            const auto pauseQuestion = runtime.pending();
            check("paused_prepared_mutation_cannot_dispatch", paused.outcome == RuntimeOutcome::NEEDS_USER
                && pauseQuestion && pauseQuestion->reason == "USER_PAUSE" && fixture.commits == 0);
            if (pauseQuestion) runtime.answer(pauseQuestion->questionId, "continue");
            check("paused_continue_does_not_approve_previous_question", fixture.commits == 0);
            runtime.abandon();
            continue;
        }

        const auto answer = runtime.answer(pending->questionId, name == "declined" ? "no" : "yes");
        if (name == "declined") {
            check("declined_does_not_commit_or_claim_success", fixture.commits == 0 && !answer.success);
        } else if (name == "no_effect") {
            check("unrelated_read_cannot_verify_an_unchanged_action", fixture.commits == 1 && fixture.sideEffects == 0 && !answer.success);
        } else if (name == "lost_reply") {
            check("lost_mutation_response_never_replays_or_claims_success", fixture.prepares == 1
                && fixture.commits == 1 && fixture.sideEffects == 1 && !answer.success);
        } else {
            check(name + "_approval_dispatches_exactly_once", answer.success && fixture.commits == 1
                && fixture.sideEffects == 1 && fixture.exactTicket);
            runtime.answer(pending->questionId, "yes");
            check(name + "_old_question_cannot_replay", fixture.commits == 1);
            std::ifstream evidenceFile(fixture.journal);
            const std::string evidence{std::istreambuf_iterator<char>(evidenceFile), {}};
            check(name + "_outcome_evidence_retained_without_action_ticket",
                evidence.find(outgoing) != std::string::npos && evidence.find(ticket) == std::string::npos
                    && !fixture.ticketInPlannerContext);
        }
    }
    {
        unsigned reads=0, captures=0;
        bool guidanceReachedPlanner=false;
        AdaptiveRuntime runtime(initialPlan,
            [&](const auto&,const auto& context){
                const json state=json::parse(context);
                guidanceReachedPlanner |= state.at("CURRENT_USER_REQUEST").value("latest_user_direction",std::string{})==
                    "Try the controls in the sidebar";
                if(state.at("current_browser_ocr").dump().find("Local visual clue")!=std::string::npos &&
                    state.at("current_browser_ocr").value("dom_evidence_id",std::string{})!="" &&
                    state.value("ORIGINAL_USER_GOAL",std::string{})=="Locate an unfamiliar page control.")
                    return decision({{"status","partial_answer"},{"answer","Visual clue found."}});
                return choose(operation("browser.observe",{{"query",reads==0?"first missing label":"second missing label"}}));
            },
            [&](const PrimitiveOperation& op){
                ExecutionResult result{};
                result.status=ExecutionStatus::SUCCESS;
                if(op.name=="browser.ocr"){
                    ++captures;
                    result.factsJson=json{{"lines",json::array({{{"text","Local visual clue"}}})}}.dump();
                }else{
                    ++reads;
                    result.browserData=json{{"session_mode","companion"},{"active_tab_id","fixture-tab"},
                        {"document_id","fixture-document"},{"matched_count",0},{"elements",json::array()}}.dump();
                }
                return result;
            });
        const auto stalled=runtime.start("Locate an unfamiliar page control.");
        check("first_dom_observation_pairs_ocr_and_original_goal_before_replanning",reads==1 && captures==1);
        const auto question=runtime.pending();
        check("browser_partial_asks_for_guidance",stalled.outcome==RuntimeOutcome::NEEDS_USER &&
            question && question->reason=="STRATEGY_GUIDANCE" && runtime.active());
        if(question){
            const auto readsBefore=reads;
            runtime.answer(question->questionId,"Try the controls in the sidebar");
            check("guidance_refreshes_browser_and_keeps_task_active",guidanceReachedPlanner && reads>readsBefore && runtime.active() &&
                runtime.pending() && runtime.pending()->questionId!=question->questionId);
        }
    }
    {
        unsigned reads=0, captures=0;
        AdaptiveRuntime runtime(initialPlan,
            [&](const auto&,const auto&){
                return choose(operation("browser.observe",{{"query","Save settings"}}));
            },
            [&](const PrimitiveOperation& op){
                ExecutionResult result{};
                if(op.name=="browser.ocr"){
                    ++captures;
                    result.status=ExecutionStatus::FAILED;
                    result.failureCategory="ocr_timeout";
                    result.message="Local OCR exceeded its time budget.";
                }else{
                    ++reads;
                    result.status=ExecutionStatus::SUCCESS;
                    result.browserData=json{{"session_mode","companion"},{"title","Settings"},
                        {"active_tab_id","fixture-tab"},{"observation_token",std::to_string(reads)},
                        {"elements",json::array()}}.dump();
                }
                return result;
            });
        const auto outcome=runtime.start("Find the Save settings control.");
        const auto question=runtime.pending();
        check("repeated_dom_reads_get_paired_ocr_and_stop_with_specific_guidance",
            reads==3 && captures==3 && outcome.outcome==RuntimeOutcome::NEEDS_USER &&
            question && question->intent.find("Find the Save settings control.")!=std::string::npos &&
            question->intent.find("Current Brave tab: Settings")!=std::string::npos &&
            question->intent.find("OCR: Local OCR exceeded its time budget.")!=std::string::npos);
    }
    _putenv_s("NOVA_COMPANION_AUTOMATIC","1");
    for(const auto outcome:{CommitResult::VISIBLE_EFFECT,CommitResult::LOST_REPLY}){
        RuntimeControl::clearPause();
        Fixture fixture;
        fixture.result=outcome;
        fixture.repeat=outcome==CommitResult::LOST_REPLY;
        AdaptiveRuntime runtime(initialPlan,
            [&](const auto& system,const auto& context){return fixture.plan(system,context);},
            [&](const auto& op){return fixture.execute(op);});
        const auto result=runtime.start("Send the mock message in conversation A");
        check(outcome==CommitResult::VISIBLE_EFFECT?"automatic_executes_without_a_question":"automatic_does_not_replay_a_lost_commit",
            result.success==(outcome==CommitResult::VISIBLE_EFFECT) &&
            (outcome==CommitResult::VISIBLE_EFFECT ? !runtime.pending() :
                runtime.pending() && runtime.pending()->reason=="STRATEGY_GUIDANCE") &&
            fixture.prepares==1 && fixture.commits==1 && fixture.sideEffects==1 && fixture.exactTicket);
    }
    {
        Fixture fixture;
        fixture.openFirst=true;
        AdaptiveRuntime runtime(initialPlan,
            [&](const auto& system,const auto& context){return fixture.plan(system,context);},
            [&](const auto& op){return fixture.execute(op);});
        const auto result=runtime.start("Open the mock chat and send its message.");
        check("automatic_opening_an_already_open_chat_does_not_block_the_send",
            result.success && !runtime.pending() && fixture.prepares==2 && fixture.commits==2 && fixture.sideEffects==1);
    }
    {
        Fixture fixture;
        fixture.searchFirst=true;
        AdaptiveRuntime runtime(initialPlan,
            [&](const auto& system,const auto& context){return fixture.plan(system,context);},
            [&](const auto& op){return fixture.execute(op);});
        const auto result=runtime.start("Use search results to open the mock conversation and send its message.");
        check("unverified_search_key_allows_a_distinct_observed_action",
            result.success && fixture.prepares==2 && fixture.commits==2 && fixture.sideEffects==1);
    }
    for(const auto source:{"user_report","omitted_resolution","observation","ocr","stale_observation"}){
        Fixture fixture;fixture.result=CommitResult::LOST_REPLY;fixture.repeat=true;
        bool resolved=false;
        AdaptiveRuntime runtime(initialPlan,
            [&](const auto& system,const auto& context){
                const json state=json::parse(context);
                if(system.find("NOVA_USER_REPORT")!=std::string::npos)
                    return decision({{"outcome","confirmed"},{"reason","The user explicitly reports the requested result succeeded."}});
                if(std::string(source)=="omitted_resolution" && !state.at("user_answers").empty()){
                    resolved=true;
                    json ids=json::array({"observation_1"});
                    for(const auto& item:state.at("recent_evidence"))if(item.at("operation")=="browser.effect_confirmed")ids.push_back(item.at("id"));
                    return decision({{"status","done"},{"answer","User confirmed success; continue."},{"evidence_ids",ids}});
                }
                if(std::string(source)=="user_report" && state.value("pending_browser_effect",json::object()).empty() && !state.at("user_answers").empty()){
                    resolved=true;
                    json ids=json::array({"observation_1"});
                    for(const auto& item:state.at("recent_evidence"))if(item.at("operation")=="browser.effect_confirmed")ids.push_back(item.at("id"));
                    return decision({{"status","done"},{"answer","Result confirmed."},{"evidence_ids",ids}});
                }
                const auto pending=state.value("pending_browser_effect",json::object());
                if(!pending.empty() && (std::string(source)!="user_report" && std::string(source)!="omitted_resolution")){
                    bool after=false,fresh=false;
                    for(const auto& item:state.at("recent_evidence")){
                        if(item.at("id")==pending.at("action_evidence_id")){after=true;continue;}
                        if(after && item.at("operation")=="browser.observe")fresh=true;
                    }
                    if(!fresh)return choose(operation("browser.observe"));
                }
                if(!pending.empty() && ((std::string(source)!="user_report" && std::string(source)!="omitted_resolution") || !state.at("user_answers").empty())){
                    json proof={{"action_evidence_id",pending.at("action_evidence_id")},{"source",std::string(source)=="user_report"?"user_report":"observation"},
                        {"reason","The requested result is present; continue without repeating the action."}};
                    if(std::string(source)=="user_report")proof["question_id"]=state.at("user_answers").back().at("question_id");
                    else {
                        for(const auto& item:state.at("recent_evidence"))
                            if(item.at("operation")== (std::string(source)=="ocr"?"browser.ocr":"browser.observe"))proof["evidence_ids"]=json::array({item.at("id")});
                    }
                    if(std::string(source)=="stale_observation")proof["evidence_ids"]=json::array({"observation_1"});
                    resolved=true;
                    return decision({{"status","done"},{"answer","Result confirmed."},{"effect_resolution",proof},
                        {"evidence_ids",json::array({"observation_1"})}});
                }
                return fixture.plan(system,context);
            },[&](const auto& op){
                auto result=fixture.execute(op);
                if((std::string(source)!="user_report" && std::string(source)!="omitted_resolution") && fixture.sideEffects){
                    if(op.name=="browser.ocr"){
                        result.status=ExecutionStatus::SUCCESS;result.failureCategory.clear();
                        result.factsJson=json{{"tab","fixture-tab"},{"lines",json::array({{{"text",outgoing}}})}}.dump();
                    }else if(op.name=="browser.observe"){
                        auto page=fixture.page();page["visible_text"]=outgoing;result.browserData=page.dump();
                    }
                }
                return result;
            });
        auto result=runtime.start("Perform the requested action once.");
        if((std::string(source)=="user_report" || std::string(source)=="omitted_resolution") && runtime.pending())
            result=runtime.answer(runtime.pending()->questionId,"it was added correctly to the cart. continue");
        check(std::string(source)+"_resolves_specific_effect_without_replay",resolved && result.success!=(std::string(source)=="stale_observation") && fixture.commits==1);
    }
    for(const auto reply:{"ok that totally worked. now continue and add my other prefference",
            "the last action was executed. and it is alreayd in the cart. now move on",
            "continue", "no, it did not work", "maybe it worked"}){
        const bool confirmed=std::string(reply).starts_with("ok ") || std::string(reply).starts_with("the last");
        Fixture fixture;fixture.result=CommitResult::LOST_REPLY;fixture.repeat=true;
        unsigned interpretations=0,followups=0;
        AdaptiveRuntime runtime(initialPlan,
            [&](const std::string& system,const std::string& context){
                const auto state=json::parse(context);
                if(system.find("NOVA_USER_REPORT")!=std::string::npos){
                    ++interpretations;
                    return decision({{"outcome",confirmed?"confirmed":"not_confirmed"},{"reason",confirmed?"User reports success":"User has not reported success"}});
                }
                if(!state.at("user_answers").empty()){
                    if(!followups)return choose(operation("browser.navigate",{{"url","http://127.0.0.1:18001/second"},{"ready_condition","domcontentloaded"}}));
                    json ids=json::array();
                    for(const auto& item:state.at("recent_evidence"))if(item.at("operation")=="browser.navigate")ids.push_back(item.at("id"));
                    return decision({{"status","done"},{"answer","Continued to the remaining item."},{"evidence_ids",ids}});
                }
                return fixture.plan(system,context);
            },[&](const PrimitiveOperation& op){
                if(op.name=="browser.navigate"){
                    ExecutionResult result{};result.status=ExecutionStatus::SUCCESS;
                    if(op.companionPrepare)result.factsJson=json{{"ticket",ticket},{"preview",{{"origin",origin},{"label","Next item"}}}}.dump();
                    else {++followups;result.browserData=json{{"success",true},{"action_outcome","navigation_observed"},{"post_action_observation",fixture.page()}}.dump();}
                    return result;
                }
                return fixture.execute(op);
            });
        runtime.start("Perform the first action and then open the remaining item.");
        const auto question=runtime.pending();
        auto result=question?runtime.answer(question->questionId,reply):Branch3RuntimeResult{};
        check(std::string("host_interprets_feedback_before_next_action: ")+reply,
            interpretations==1 && (followups==1)==confirmed && result.success==confirmed && fixture.commits==1);
    }
    _putenv_s("NOVA_COMPANION_AUTOMATIC","");
    RuntimeControl::clearPause();
    return failures == 0 ? 0 : 1;
}
