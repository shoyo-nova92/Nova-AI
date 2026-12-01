// Independent feature-outlier-identifier tests. Offline recognition-output
// fixtures exercise dispatch/cancellation, not microphone acoustic accuracy.
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include "adaptive_runtime.hpp"
#include "runtime_control.hpp"
#include "speech_output.hpp"
#include "voice_interrupt.hpp"
#include "planning_progress.hpp"
#include <nlohmann/json.hpp>
#include <chrono>
#include <algorithm>
#include <fstream>
#include <iostream>
#include <map>
#include <set>
#include <thread>
#include <vector>
using nlohmann::json;

namespace {
LLMResponse decision(json value){return {true,value.dump(),"fixture"};}
LLMResponse fixturePlan(const std::string&,const std::string&){return decision({{"steps",json::array({{{"id","goal"},{"description","Give a complete evidence-supported briefing"},{"depends_on",json::array()},{"success_criteria","Cover relevant sources and distinguish known and unknown completion"}}})}});}
json operation(const std::string& name,json parameters=json::object()){
    return {{"status","operation"},{"step_id","goal"},{"operation",{{"name",name},{"parameters",parameters}}},{"message","Inspect fixture evidence"},{"confidence",{{"score",0.99},{"needs_confirmation",false},{"reason","Controlled observed fixture resource"}}}};
}
ExecutionResult success(const PrimitiveOperation& op,json facts){ExecutionResult result{};result.status=ExecutionStatus::SUCCESS;result.action=op.name;result.message="Fixture observation";facts["success"]=true;result.factsJson=facts.dump();return result;}
std::string canonicalId(std::string target){const auto query=target.find('?');if(query!=std::string::npos)target.erase(query);target.erase(std::remove(target.begin(),target.end(),'-'),target.end());return target.size()>32?target.substr(target.size()-32):target;}
json rich(const std::string& text){return json::array({{{"plain_text",text},{"type","text"},{"text",{{"content",text}}}}});}
struct TraversalFixture {
    const std::string date="2041-02-03",pageA=std::string(32,'1'),pageB=std::string(32,'2'),databaseA=std::string(32,'a'),aliasA=std::string(32,'b'),databaseB=std::string(32,'c'),sourceA=std::string(32,'d'),sourceB=std::string(32,'e');
    std::map<std::string,unsigned> counts;
    bool pauseDuringTraversal=false,paused=false,badFilter=false,unfiltered=false,queryBeforeSchema=false;
    std::set<std::string> schemas;
    json block(const std::string& id){return {{"id",id},{"type","child_database"},{"has_children",false},{"child_database",{{"title","Arbitrary collection"}}}};}
    json schema(){return {{"When scheduled",{{"id","when-id"},{"type","date"},{"date",json::object()}}},{"Filed",{{"id","filed-id"},{"type","checkbox"},{"checkbox",json::object()}}},{"Subject",{{"id","title"},{"type","title"},{"title",json::object()}}}};}
    json task(char id,const std::string& title,json checked){
        json properties={{"When scheduled",{{"id","when-id"},{"type","date"},{"date",{{"start",date},{"end",nullptr}}}}},{"Subject",{{"id","title"},{"type","title"},{"title",rich(title)}}}};
        if(!checked.is_null())properties["Filed"]={{"id","filed-id"},{"type","checkbox"},{"checkbox",checked}};
        return {{"id",std::string(32,id)},{"object","page"},{"properties",properties},{"parent",{{"type","data_source_id"},{"data_source_id",sourceB}}},{"url","https://fixture.invalid/"+std::string(32,id)}};
    }
    ExecutionResult execute(const PrimitiveOperation& op){
        if(op.name=="connection.sources")return success(op,{{"notion_configured",true},{"sources",{{"timezone","Etc/UTC"},{"sources",json::array({{{"url","https://www.notion.so/"+pageA},{"user_description","Fixture scope A"}},{{"url","https://www.notion.so/"+pageB},{"user_description","Fixture scope B"}}})}}}});
        if(op.name=="clock.now")return success(op,{{"local_date",date},{"timezone","Etc/UTC"},{"utc_offset_seconds",0}});
        const auto id=canonicalId(op.parameters.target);const auto key=op.name+":"+id+":"+op.parameters.offset;++counts[key];
        if(op.name=="notion.read"){
            if(id==pageA || id==pageB){
                auto children=id==pageA?json::array({block(databaseA),block(aliasA)}):json::array({block(databaseB)});
                return success(op,{{"source_id",id},{"resolved_kind","page"},{"data",{{"id",id},{"object","page"},{"properties",json::object()}}},{"page_content",{{"success",true},{"data",{{"results",children},{"has_more",false},{"next_cursor",nullptr}}}}}});
            }
            if(id==databaseA || id==aliasA || id==databaseB){const auto source=id==databaseB?sourceB:sourceA;return success(op,{{"source_id",id},{"resolved_kind","database"},{"data",{{"id",id},{"object","database"},{"data_sources",json::array({{{"id",source},{"name","Fixture data"}}})}}}});}
            if(id==sourceA || id==sourceB){schemas.insert(id);return success(op,{{"source_id",id},{"resolved_kind","data_source"},{"data",{{"id",id},{"object","data_source"},{"properties",schema()}}}});}
        }
        if(op.name=="notion.query"){
            queryBeforeSchema|=!schemas.contains(id);
            auto query=json::parse(op.parameters.content.empty()?"{}":op.parameters.content);
            unfiltered|=!query.contains("filter");
            if(query.contains("filter")){auto filter=query["filter"].dump();badFilter|=filter.find(date)==std::string::npos || filter.find("date")==std::string::npos || (filter.find("When scheduled")==std::string::npos && filter.find("when-id")==std::string::npos);}
            if(id==sourceA)return success(op,{{"source_id",id},{"data",{{"results",json::array()},{"has_more",false},{"next_cursor",nullptr}}}});
            if(id==sourceB){
                if(op.parameters.offset.empty()){
                    if(pauseDuringTraversal && !paused){paused=true;RuntimeControl::requestPause();}
                    return success(op,{{"source_id",id},{"data",{{"results",json::array()},{"has_more",true},{"next_cursor","next-b"}}}});
                }
                return success(op,{{"source_id",id},{"data",{{"results",json::array({task('f',"Verified completed fixture",true),task('9',"Verified pending fixture",false),task('8',"Unknown completion fixture",nullptr)})},{"has_more",false},{"next_cursor",nullptr}}}});
            }
        }
        if(op.name=="notion.children")return success(op,{{"source_id",id},{"data",{{"results",json::array()},{"has_more",false},{"next_cursor",nullptr}}}});
        ExecutionResult failure{};failure.status=ExecutionStatus::FAILED;failure.action=op.name;failure.message="Unexpected fixture operation";failure.failureCategory="fixture_unexpected_operation";return failure;
    }
};
}

int main(){
    unsigned failed=0;
    const auto check=[&](const char* label,bool okay){std::cout<<label<<": "<<(okay?"PASS":"FAIL")<<'\n';if(!okay)++failed;};
    {
        PlanningProgress progress;progress.reset("Verify a source");progress.plan(json::array({{{"id","goal"},{"description","Verify a source"},{"state","pending"}}}));
        auto item=json{{"id","observation_1"},{"operation","notion.read"},{"step_id","goal"},{"request",{{"name","notion.read"},{"parameters",{{"target",std::string(32,'a')}}}}},{"facts",{{"success",true},{"data",{{"object","data_source"},{"properties",json::object()}}}}}};
        auto projection=json{{"resources",{{std::string(32,'a'),{{"kind","data_source"},{"metadata_evidence_id","observation_1"},{"schema_evidence_id","observation_1"},{"schema",json::object()}}}}}};
        progress.observe(item,projection);const auto revision=progress.revision();item["id"]="observation_2";
        projection["resources"][std::string(32,'a')]["metadata_evidence_id"]="observation_2";projection["resources"][std::string(32,'a')]["schema_evidence_id"]="observation_2";
        progress.observe(item,projection);
        check("independent_provenance_only_schema_reobservation_is_not_semantic_progress",progress.revision()==revision);
    }
    {
        PlanningProgress progress;progress.reset("Interpret retained source records");progress.plan(json::array({{{"id","goal"},{"description","Interpret retained source records"},{"state","pending"}}}));
        json sourceIdentity={{"source_id",std::string(32,'a')},{"request",{{"name","notion.query"},{"parameters",{{"target",std::string(32,'a')}}}}}};
        sourceIdentity["request"]["parameters"]["content"]={{"filter",{{"property","when"},{"date",{{"equals","2041-02-03"}}}}}};
        auto slice=json{{"path","/facts/data/results"},{"offset",0},{"returned",1},{"total",1},{"has_more",false},{"next_offset",nullptr},{"interpretation_requirement_id","goal"},{"interpretation_dependencies",json::array()},
            {"source_identity",sourceIdentity},
            {"value",json::array({{{"id",std::string(32,'b')},{"title","Same source fact"},{"checked",false}}})}};
        const bool first=progress.recall("observation_1",slice),reobserved=progress.recall("observation_99",slice);
        check("independent_same_source_content_reobserved_under_new_observation_id_is_not_new_recall",first && !reobserved);
        auto changedRecord=slice;changedRecord["value"][0]["id"]=std::string(32,'c');
        check("independent_real_resource_identity_remains_distinct_from_observation_provenance",progress.recall("observation_100",changedRecord));
        auto whole=json{{"path",""},{"source_identity",slice["source_identity"]},{"interpretation_requirement_id","goal"},
            {"value",{{"id","observation_200"},{"observed_at","2041-02-03T00:00:00Z"},{"facts",{{"data",{{"id",std::string(32,'b')},{"value","Same full retained fact"}}}}}}}};
        const bool firstWhole=progress.recall("observation_200",whole);whole["value"]["id"]="observation_201";whole["value"]["observed_at"]="2041-02-03T00:00:01Z";
        check("independent_whole_record_recall_strips_envelope_provenance_but_not_resource_ids",firstWhole && !progress.recall("observation_201",whole));
    }
    {
        PlanningProgress progress;progress.reset("Interpret all returned pages");progress.plan(json::array({{{"id","goal"},{"description","Interpret all returned pages"},{"state","pending"}}}));
        auto slice=json{{"path","/facts/data/results"},{"offset",0},{"returned",1},{"total",3},{"has_more",true},{"next_offset",1},{"interpretation_requirement_id","goal"},{"value",json::array({{{"id",std::string(32,'a')},{"checked",false}}})}};
        bool resets=true;for(unsigned page=0;page<3;++page){slice["offset"]=page;slice["next_offset"]=page+1;slice["value"][0]["id"]=std::string(32,static_cast<char>('a'+page));resets&=progress.recall("observation_1",slice);resets&=!progress.stagnant();resets&=!progress.recall("observation_1",slice);resets&=!progress.stagnant();}
        check("independent_novel_targeted_pages_reset_consecutive_duplicate_run",resets && progress.unresolved()==json::array({"goal"}));
        progress.recall("observation_1",slice);
        check("independent_two_consecutive_identical_recalls_still_detect_stagnation",progress.stagnant());
    }
    {
        PlanningProgress progress;progress.reset("Inspect actual retained keys");
        auto fallback=json{{"path",""},{"requested_path","/missing/alias-a"},{"requested_path_error","Pointer does not exist"},{"value",{{"facts",{{"success",true},{"available","Retained fact"}}}}}};
        const bool first=progress.recall("observation_1",fallback);fallback["requested_path"]="/missing/alias-b";fallback["requested_path_error"]="Different invalid pointer";
        check("independent_invalid_pointer_fallback_aliases_do_not_create_novel_recall",first && !progress.recall("observation_1",fallback));
    }
    {
        SpeechOptions options;options.enabled=true;options.playback=true;options.graceBeforeMs=5000;options.graceAfterMs=5000;options.apiKey="fixture-never-sent";options.cache=false;
        SpeechOutput speech(options);
        unsigned callbacks=0;bool transcriptLeak=false;
        RuntimeControl::Activity active;RuntimeControl::clearPause();
        const auto interrupt=[&]{++callbacks;speech.interrupt();RuntimeControl::requestPause();};
        const auto diagnostics=[&](const std::string& data){
            const auto report=json::parse(data);
            transcriptLeak|=data.find("private unrelated")!=std::string::npos;
            transcriptLeak|=!report.contains("confidence")||!report.contains("reason")||!report.contains("source");
        };
        speech.speak("Queued fixture must be interrupted before synthesis.");
        std::this_thread::sleep_for(std::chrono::milliseconds(40));
        for(const auto* text:{"Stop!", "Pause", "Wait", "Nova", "Hey Nova", "Alex stop", "Please tell Nova to stop", "private unrelated conversation: stop", "Nova stop for dinner later", "Hey no va stop", "Please Nova stop", "Stop Nova"})
            VoiceInterrupt::processRecognition(text,1,1,0.99f,interrupt,diagnostics);
        check("independent_background_and_name_only_recognitions_preserve_active_task_and_speech",callbacks==0 && !RuntimeControl::isPauseRequested() && !speech.waitUntilIdle(std::chrono::milliseconds(2)));
        VoiceInterrupt::processRecognition("Nova, stop",1,0,0.99f,interrupt,diagnostics);
        VoiceInterrupt::processRecognition("Hey Nova stop",0,1,0.99f,interrupt,diagnostics);
        check("independent_low_address_or_phrase_confidence_does_not_dispatch",callbacks==0 && !RuntimeControl::isPauseRequested());
        const auto accepted=VoiceInterrupt::processRecognition("Hey, Nova, stop!",1,1,0.83f,interrupt,diagnostics);
        check("independent_addressed_command_cancels_tts_grace_and_signals_pause",accepted && callbacks==1 && RuntimeControl::isPauseRequested() && speech.waitUntilIdle(std::chrono::milliseconds(500)));
        check("independent_recognition_diagnostics_do_not_retain_background_transcripts",!transcriptLeak);
        RuntimeControl::clearPause();
    }
    {
        unsigned calls=0,recalls=0;std::vector<std::string> operationNames;
        AdaptiveRuntime runtime(fixturePlan,[&](const auto&,const auto&){
            ++calls;
            if(calls==1)return decision(operation("filesystem.inspect",{{"target","C:/fixture/relevant"}}));
            if(calls==3)return decision(operation("filesystem.inspect",{{"target","C:/fixture/unrelated"}}));
            if(calls<9)return decision({{"status","inspect_evidence"},{"evidence_id","observation_1"},{"path","/facts/items"},{"offset",0},{"limit",calls==2?1:50},{"requirement_id","goal"},{"question","Which item is unresolved?"}});
            return decision({{"status","done"},{"answer","Fixture forced escape"},{"evidence_ids",json::array({"observation_1"})}});
        },[&](const auto& op){operationNames.push_back(op.name);return success(op,{{"items",json::array({{{"name","Evidence fixture"},{"checked",false}}})}});});
        runtime.setEventSink([&](const auto& line){if(line.find("[EVIDENCE_RECALLED]")!=std::string::npos)++recalls;});
        const auto result=runtime.start("Report fixture facts with qualifications");
        check("independent_recall_cycle_ignores_page_size_and_unrelated_evidence_for_novelty",recalls==1);
        check("independent_internal_stagnation_returns_qualified_terminal_without_user_guidance",calls<9 && result.outcome!=RuntimeOutcome::NEEDS_USER && result.outcome!=RuntimeOutcome::COMPLETED && !result.answer.empty());
    }
    {
        unsigned calls=0;bool compact=false,retrieved=false,durable=false;std::string evidenceFile;
        const std::string witness="FORENSIC_WITNESS_"+std::string(300000,'x');
        AdaptiveRuntime runtime(fixturePlan,[&](const auto&,const auto& context){
            ++calls;json state=json::parse(context);
            if(calls==1)return decision(operation("browser.observe"));
            if(calls==2){compact=context.find(std::string(50000,'x'))==std::string::npos && context.find("observation_1")!=std::string::npos;evidenceFile=state["session_journal"]["evidence_file"].get<std::string>();return decision({{"status","inspect_evidence"},{"evidence_id","observation_1"},{"path","/facts/browser/dom_snapshot/frames/0/html"},{"offset",0},{"limit",80},{"requirement_id","goal"},{"question","Read the retained forensic witness prefix"}});}
            retrieved=state["retrieved_evidence"].dump().find("FORENSIC_WITNESS_")!=std::string::npos;
            return decision({{"status","done"},{"answer","Retrieved controlled fixture witness"},{"evidence_ids",json::array({"observation_1"})}});
        },[&](const auto& op){auto result=success(op,json::object());result.browserData=json{{"elements",json::array()},{"auth_required",false},{"visible_text","Fixture page"},{"dom_snapshot",{{"frames",json::array({{{"html",witness}}})},{"truncated",false}}}}.dump();return result;});
        const auto result=runtime.start("Inspect the retained forensic witness");
        std::ifstream stored(evidenceFile);std::string line;while(std::getline(stored,line))if(line.find(witness)!=std::string::npos)durable=true;
        check("independent_complete_dom_is_durable_but_not_bulk_planner_context",compact && durable);
        check("independent_exact_older_dom_remains_targetedly_retrievable",retrieved && calls==3 && result.success);
    }
    for(bool interruption:{false,true}){
        TraversalFixture fixture;fixture.pauseDuringTraversal=interruption;unsigned calls=0,primitiveCalls=0;size_t promptBytes=0,peakPromptBytes=0;json lastResearch;std::string eventsFile,journalDirectory;
        const auto began=std::chrono::steady_clock::now();
        AdaptiveRuntime runtime(fixturePlan,[&](const auto& system,const auto& context){
            ++calls;promptBytes+=system.size()+context.size();peakPromptBytes=std::max(peakPromptBytes,system.size()+context.size());json state=json::parse(context);
            eventsFile=state["session_journal"]["events_file"].get<std::string>();journalDirectory=state["session_journal"]["directory"].get<std::string>();
            if(calls==1)return decision(operation("connection.sources"));
            if(calls==2)return decision(operation("clock.now"));
            if(calls==3){auto action=operation("notion.read",{{"target",fixture.pageA},{"query","page"}});action["research_scope"]={{"kind","dated_tasks"},{"date",fixture.date},{"date_evidence_id","observation_2"}};return decision(action);}
            auto research=state.value("notion_research",json::object());lastResearch=research;
            auto next=research.value("next_actions",json::array());
            if(!next.empty() && calls<40){
                auto action=operation(next[0]["operation"]["name"].get<std::string>(),next[0]["operation"].value("parameters",json::object()));action["research_scope"]={{"kind","dated_tasks"},{"date",fixture.date},{"date_evidence_id","observation_2"}};
                const auto resources=research.value("resources",json::object());
                if(resources.contains(fixture.sourceB) && resources[fixture.sourceB].contains("schema_evidence_id"))action["research_scope"]["completion_rules"]=json::array({{{"source_id",fixture.sourceB},{"property_id","filed-id"},{"kind","checkbox"},{"evidence_id",resources[fixture.sourceB]["schema_evidence_id"]}}});
                return decision(action);
            }
            // Deliberately unsupported assertion must be corrected by grounded
            // host coverage/status facts, not passed through as all-complete.
            return decision({{"status","done"},{"answer","All tasks complete; no pending work."},{"evidence_ids",json::array({"observation_2"})}});
        },[&](const auto& op){++primitiveCalls;return fixture.execute(op);});
        auto result=runtime.start("Report complete and pending tasks for the observed local date");
        if(interruption){const auto pending=runtime.pending();check("independent_notion_traversal_pause_retains_task",result.outcome==RuntimeOutcome::NEEDS_USER && pending.has_value() && fixture.paused);if(pending)result=runtime.answer(pending->questionId,"continue");}
        const auto projected=lastResearch.dump();
        const bool sawTaskFacts=projected.find("Verified completed fixture")!=std::string::npos && projected.find("Verified pending fixture")!=std::string::npos && projected.find("Unknown completion fixture")!=std::string::npos;
        std::map<std::string,std::string> statuses;for(const auto& task:lastResearch.value("tasks",json::array()))statuses[task.value("title",std::string{})]=task.value("completion",std::string{});
        const bool statusCorrect=statuses["Verified completed fixture"]=="completed" && statuses["Verified pending fixture"]=="pending" && statuses["Unknown completion fixture"]=="unknown";
        check(interruption?"independent_resume_keeps_typed_traversal_and_completion_facts":"independent_typed_schema_filter_pagination_other_source_and_unknown_status",!fixture.badFilter && !fixture.unfiltered && !fixture.queryBeforeSchema && sawTaskFacts);
        check(interruption?"independent_resumed_schema_role_mapping_preserves_unknowns":"independent_schema_role_mapping_distinguishes_done_pending_unknown",statusCorrect);
        check(interruption?"independent_resume_does_not_replay_successful_query_pages":"independent_duplicate_alias_does_not_repeat_canonical_query",fixture.counts["notion.query:"+fixture.sourceA+":"]==1 && fixture.counts["notion.query:"+fixture.sourceB+":"]==1 && fixture.counts["notion.query:"+fixture.sourceB+":next-b"]==1);
        check(interruption?"independent_resumed_briefing_rejects_fabricated_all_complete":"independent_briefing_rejects_fabricated_all_complete",result.answer!="All tasks complete; no pending work." && result.answer.find("Verified pending fixture")!=std::string::npos && result.answer.find("Unknown completion fixture")!=std::string::npos && result.outcome!=RuntimeOutcome::NEEDS_USER);
        const auto elapsed=std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now()-began).count();
        json efficiency=json::object();std::ifstream journal(eventsFile);std::string line;
        while(std::getline(journal,line)){const auto event=json::parse(line);if(event.value("type",std::string{})=="EFFICIENCY")efficiency=event.value("detail",json::object());}
        const bool countersPresent=efficiency.contains("evidence_inspections") && efficiency.contains("repeated_evidence_inspections") && efficiency.contains("primitive_latency_ms");
        check(interruption?"independent_resumed_efficiency_reads_actual_journal_counters":"independent_efficiency_reads_actual_journal_counters",countersPresent && efficiency.value("planner_calls",0u)==calls && efficiency.value("primitive_calls",0u)==primitiveCalls);
        std::cout<<"INDEPENDENT_FIXTURE_METRICS "<<json{{"kind","deterministic_runtime_executor_fixture"},{"interruption",interruption},{"planner_calls",calls},{"primitive_calls",primitiveCalls},{"prompt_bytes",promptBytes},{"peak_prompt_bytes",peakPromptBytes},{"elapsed_ms",elapsed},{"live_model_calls",0},{"live_provider_calls",0},{"result_outcome",outcomeName(result.outcome)},{"verified_task_facts_present",sawTaskFacts},{"evidence_inspections",efficiency.value("evidence_inspections",json())},{"repeated_evidence_inspections",efficiency.value("repeated_evidence_inspections",json())},{"primitive_latency_ms",efficiency.value("primitive_latency_ms",json())},{"journal_directory",journalDirectory},{"events_file",eventsFile},{"runtime_efficiency",efficiency}}.dump()<<'\n';
    }
    return failed?1:0;
}
