#include "session_journal.hpp"
#include "adaptive_runtime.hpp"
#include "runtime_control.hpp"
#include "utf8_text.hpp"
#include <iostream>
#include <fstream>
using nlohmann::json;
namespace {
LLMResponse reply(json value){return {true,value.dump(),""};}
LLMResponse plan(const std::string&,const std::string&){return reply({{"steps",json::array({{{"id","read"},{"description","Read requested content"},{"depends_on",json::array()}}})}});}
json operation(unsigned n){return {{"status","operation"},{"step_id","read"},{"operation",{{"name","filesystem.inspect"},{"parameters",{{"target","C:/fixture/"+std::to_string(n)}}}}},{"confidence",{{"score",0.95},{"needs_confirmation",false},{"reason","Observed target"}}},{"message","Inspecting requested evidence"}};}
ExecutionResult okay(const PrimitiveOperation& op){ExecutionResult r{};r.status=ExecutionStatus::SUCCESS;r.action=op.name;return r;}
}
int main(){
 int failures=0;auto check=[&](const char* name,bool pass){std::cout<<name<<": "<<(pass?"PASS":"FAIL")<<'\n';failures+=!pass;};
 {
  auto directory=SessionJournal::create();auto state=directory/"state.json";SessionJournal::snapshot(state,{{"generation",1}});
  auto reader=CreateFileW(state.c_str(),GENERIC_READ,FILE_SHARE_READ,nullptr,OPEN_EXISTING,FILE_ATTRIBUTE_NORMAL,nullptr);
  std::thread release([&]{std::this_thread::sleep_for(std::chrono::milliseconds(100));CloseHandle(reader);});
  SessionJournal::snapshot(state,{{"generation",2}});release.join();std::ifstream input(state);json saved;input>>saved;
  check("atomic_journal_replacement_survives_temporary_windows_reader_lock",saved["generation"]==2);
 }
 {
  unsigned actions=0,calls=0;
  AdaptiveRuntime runtime(plan,[&](const auto&,const auto&){++calls;return reply({{"status","reply"},{"answer","Hello. How can I help?"}});},[&](const auto& op){++actions;return okay(op);});
  const auto result=runtime.start("Hello Nova");
  check("shared_planner_handles_conversation_without_tool_or_extra_model_turn",result.success && actions==0 && calls==1 && result.answer=="Hello. How can I help?");
 }
 {
  unsigned calls=0,actions=0;
  AdaptiveRuntime runtime(plan,[&](const auto&,const auto&){
   if(++calls==1)return reply(operation(1));
   if(calls<=3){
    LLMResponse failed{};
    failed.httpStatus=200;
    failed.failureCategory=LLMFailureCategory::INVALID_RESPONSE;
    failed.message="Provider completion did not contain usable message text.";
    return failed;
   }
   return reply({{"status","done"},{"answer","Read"}});
  },[&](const auto& op){++actions;return okay(op);});
  const auto result=runtime.start("Read requested evidence");
  check("unusable_provider_responses_retry_without_replaying_actions",result.success && calls==4 && actions==1);
 }
 {
  unsigned calls=0;
  AdaptiveRuntime runtime(plan,[&](const auto&,const auto&){
   ++calls;
   LLMResponse failed{};
   failed.httpStatus=200;
   failed.failureCategory=LLMFailureCategory::INVALID_RESPONSE;
   return failed;
  },okay);
  const auto result=runtime.start("Read requested evidence");
  check("persistent_unusable_response_stops_after_three_attempts",calls==3 &&
    result.cause==RuntimeCause::LLM_INVALID_RESPONSE && runtime.controls().retry);
 }
 {
  unsigned calls=0,actions=0;
  AdaptiveRuntime runtime(plan,[&](const auto&,const auto&){++calls;if(calls==1)return reply(operation(1));if(calls<=4)return reply({{"answer","Missing decision discriminator"}});return reply({{"status","done"},{"answer","Wrongly escaped repair loop"}});},[&](const auto& op){++actions;return okay(op);});
  const auto result=runtime.start("Read evidence and report it");
  check("malformed_decisions_stop_after_two_repairs_with_evidence_retained",calls==4 && actions==1 && result.outcome==RuntimeOutcome::EXTERNAL_UNAVAILABLE && result.cause==RuntimeCause::LLM_INVALID_RESPONSE && runtime.controls().retry);
  const auto resumed=runtime.resume();
  check("dependency_retry_does_not_replay_successful_actions",resumed.success && actions==1);
 }
 {
  unsigned calls=0,spoken=0;
  AdaptiveRuntime runtime(plan,[&](const auto&,const auto&){if(++calls<=12)return reply(operation(calls));return reply({{"status","done"},{"answer","All inspected"}});},okay);
  runtime.setNarrationSink([&](const auto&,NarrationKind kind){if(kind==NarrationKind::PROGRESS)++spoken;});
  const auto result=runtime.start("Inspect requested evidence");
  check("progress_speech_is_first_then_every_five_actions",result.success && spoken==3);
 }
 {
  unsigned calls=0;bool recovered=false;
  AdaptiveRuntime runtime(plan,[&](const auto&,const auto& context){++calls;if(calls==1)return reply(operation(1));if(calls==2)return reply({{"status","inspect_evidence"},{"evidence_id","observation_1"},{"path","/facts/data"}});const auto c=json::parse(context);recovered=c["retrieved_evidence"].dump().find("2026-11-09")!=std::string::npos;return reply({{"status","done"},{"answer","Read"}});},[](const auto& op){auto r=okay(op);r.factsJson=json{{"local_date","2026-11-09"}}.dump();return r;});
  const auto result=runtime.start("Use the observed local date");
  check("invalid_subtree_request_returns_available_record_without_repair_call",result.success && calls==3 && recovered);
 }
 {
  unsigned calls=0;size_t contextBytes=0;
  AdaptiveRuntime runtime(plan,[&](const auto&,const auto& context){if(++calls==1)return reply(operation(1));contextBytes=context.size();return reply({{"status","done"},{"answer","Read"}});},[](const auto& op){auto result=okay(op);result.factsJson=json{{"data",{{"results",json::array({{{"properties",{{"Notes",std::string(300000,'x')}}}}})}}}}.dump();return result;});
  const auto result=runtime.start("Read requested data");
  check("large_evidence_does_not_bloat_each_planner_request",result.success && contextBytes<100000);
 }
 {
  unsigned calls=0;bool retained=false,durable=false;
  AdaptiveRuntime runtime(plan,[&](const auto&,const auto& context){json c=json::parse(context);++calls;
   if(calls<=25)return reply(operation(calls));
   retained=c.contains("session_log") && c["session_log"].dump().find("C:/fixture/1\"")!=std::string::npos;
   if(c.contains("session_journal")){std::ifstream input(c["session_journal"]["state_file"].get<std::string>());json saved;input>>saved;durable=saved["session_log"].is_array() && saved["session_log"].size()>c["recent_history"].size() && saved["semantic_progress"]==c["semantic_progress"] && saved["steps"]==c["steps"];}
   return reply({{"status","done"},{"answer","Read"}});
  },okay);
  auto result=runtime.start("Retain every step");check("complete_session_timeline_is_durable_while_compact_planner_retains_older_action_facts",result.success && retained && durable);
 }
 {
  unsigned calls=0,clocks=0;
  AdaptiveRuntime runtime(plan,[&](const auto&,const auto&){++calls;if(calls<=2){auto d=operation(1);d["operation"]={{"name","clock.now"},{"parameters",json::object()}};return reply(d);}return reply({{"status","done"},{"answer","Read"}});},[&](const auto& op){++clocks;auto r=okay(op);r.factsJson=json{{"local_date","2026-11-10"},{"timezone","Asia/Kolkata"}}.dump();return r;});
  auto result=runtime.start("Use today's date");check("duplicate_clock_uses_retained_observation_without_backend_or_user_question",result.success && clocks==1);
 }
 {
  unsigned calls=0,clicks=0;
  AdaptiveRuntime runtime(plan,[&](const auto&,const auto&){if(++calls==1){auto d=operation(1);d["operation"]={{"name","browser.observe"},{"parameters",json::object()}};return reply(d);}return reply({{"status","done"},{"answer","Wrongly completed"}});},[&](const auto& op){auto r=okay(op);r.browserData=json{{"auth_required",true},{"url","https://example.test/shared"},{"elements",json::array()}}.dump();return r;});
  auto result=runtime.start("Edit this page");check("observed_authentication_barrier_pauses_before_any_next_planner_action",result.outcome==RuntimeOutcome::NEEDS_USER && calls==1 && runtime.pending().has_value());
 }
 {
  unsigned calls=0,actions=0;bool inventory=false;
  AdaptiveRuntime runtime(plan,[&](const auto&,const auto& context){if(++calls==1){auto d=operation(1);d["operation"]={{"name","browser.tabs"},{"parameters",json::object()}};return reply(d);}json c=json::parse(context);inventory=c["current_browser_tabs"]["tabs"][0]["title"]=="Existing WhatsApp";return reply({{"status","done"},{"answer","Read"}});},[&](const auto& op){++actions;auto r=okay(op);r.browserData=json{{"tabs",json::array({{{"id","real-tab"},{"title","Existing WhatsApp"},{"url","https://web.whatsapp.com"}}})}}.dump();return r;});
  auto result=runtime.start("Use my open WhatsApp");check("tab_inventory_reaches_planner_without_observing_or_opening_a_different_tab",result.success && actions==1 && inventory);
 }
 {
  unsigned calls=0,actions=0;
  AdaptiveRuntime runtime(plan,[&](const auto&,const auto&){if(++calls<=2){auto d=operation(1);d["operation"]={{"name","clock.now"},{"parameters",calls==2?json{{"refresh",true}}:json::object()}};return reply(d);}return reply({{"status","done"},{"answer","Read"}});},[&](const auto& op){++actions;auto r=okay(op);r.factsJson=json{{"local_date","2026-11-10"}}.dump();return r;});
  auto result=runtime.start("Get precise fresh time");check("explicit_clock_refresh_bypasses_cache_without_repeat_strategy_block",result.success && actions==2);
 }
 {
  unsigned calls=0,actions=0;bool spoken=false;
  AdaptiveRuntime runtime(plan,[&](const auto&,const auto&){++calls;auto d=operation(1);d["strategy_change"]="That failed. I'll try another method.";return reply(d);},[&](const auto& op){++actions;return okay(op);});
  runtime.setNarrationSink([&](const auto&,NarrationKind kind){if(kind==NarrationKind::STRATEGY){spoken=true;RuntimeControl::requestPause();}});
  auto result=runtime.start("Let me interrupt a method change");check("voice_pause_during_strategy_narration_prevents_unsent_action",spoken && calls==1 && actions==0 && result.outcome==RuntimeOutcome::NEEDS_USER);RuntimeControl::clearPause();
 }
 {
  unsigned calls=0,actions=0;bool graph=false;
  AdaptiveRuntime runtime(plan,[&](const auto&,const auto& context){if(++calls==1){auto d=operation(1);d["status"]="revise_plan";d["reason"]="Keep observed reading before dependent edits";d["steps"]=json::array({{{"id","read"},{"description","Read requested content"},{"depends_on",json::array()}},{{"id","edit"},{"description","Edit after reading"},{"depends_on",json::array({"read"})}}});d["next_operation"]=d["operation"];d.erase("operation");return reply(d);}json c=json::parse(context);graph=c["steps"][1]["depends_on"][0]=="read" && c["ready_step_ids"]==json::array({"read"});return reply({{"status","done"},{"answer","Fixture finished"}});},[&](const auto& op){++actions;return okay(op);});
  auto result=runtime.start("Read then edit");check("semantic_dependency_graph_and_first_operation_share_one_planner_turn",result.success && calls==2 && actions==1 && graph);
 }
 {
  unsigned calls=0,observations=0,clicks=0;
  bool gotLayout=false,invalidated=false;
  AdaptiveRuntime runtime(plan,[&](const auto&,const auto& context){
   const auto c=json::parse(context);
   auto decision=operation(1);
   switch(++calls){
    case 1: case 3:
     if(calls==3)invalidated=c.at("current_desktop_view").is_null();
     decision["operation"]={{"name","application.observe"},{"parameters",{{"window_handle","42"}}}};
     return reply(decision);
    case 2: {
     const auto& view=c.at("current_desktop_view");
     gotLayout=view.at("evidence_id")=="observation_1" && view.at("ocr").at("controls")[0].at("text")=="Budget Review";
     decision["operation"]={{"name","mouse.click"},{"parameters",{{"window_handle","42"},{"x",475},{"y",165}}}};
     return reply(decision);
    }
    default:return reply({{"status","done"},{"answer","Budget Review is open."}});
   }
  },[&](const auto& op){
   auto result=okay(op);
   if(op.name=="application.observe"){
    ++observations;
    result.factsJson=json{{"desktop_view",{{"status","observed"},{"ocr",{{"status","ok"},{"controls",json::array({
     {{"text","Budget Review"}}, {{"text",observations==1?"OPEN":"Budget Review is open"},{"x",475},{"y",165}}
    })}}}}}}.dump();
   }else if(op.name=="mouse.click")++clicks;
   return result;
  });
  const auto result=runtime.start("Open Budget Review, under Projects in the desktop application");
  check("desktop_overview_reaches_planner_and_is_invalidated_after_input",result.success && gotLayout && invalidated && observations==2 && clicks==1);
 }
 {
  const auto folder=SessionJournal::create();
  const std::string markdown="# Reviewed note\r\n\r\n\t- exact text and spacing  \r\n";
  const auto contents=[](const auto& path){std::ifstream file(path,std::ios::binary);
      return std::string(std::istreambuf_iterator<char>(file),{});};
  for(const auto& mode:{"decline","save","occupied"}){
   const auto path=folder/(std::string(mode)+".md");
   unsigned calls=0,actions=0;
   AdaptiveRuntime runtime(plan,[&](const auto&,const auto&){
    ++calls;
    return reply({{"status","review_markdown"},{"step_id","read"},{"path",Utf8::path(path)},
                  {"markdown",markdown},{"sources",json::array({{{"title","Reference"},{"url","https://example.test/reference"}}})}});
   },[&](const auto& op){++actions;return okay(op);});
   const auto pendingResult=runtime.start("Draft a Markdown note and wait for my review before saving");
   const auto pending=runtime.pending();
   check("draft_preview_preserves_exact_bytes_and_does_not_write",pendingResult.outcome==RuntimeOutcome::NEEDS_USER &&
         pending && pending->reason=="MARKDOWN_DRAFT_REVIEW" && pending->context["draft"]["markdown"]==markdown &&
         pending->context["draft"]["sources"].size()==1 && !std::filesystem::exists(path) && actions==0);
   if(!pending)continue;
   runtime.answer("stale-id","approve");
   check("stale_review_id_cannot_write",!std::filesystem::exists(path));
   if(mode==std::string("occupied"))std::ofstream(path,std::ios::binary)<<"existing content";
   const auto verdict=mode==std::string("decline")?"decline":"approve";
   const auto first=runtime.answer(pending->questionId,verdict);
   const auto duplicate=runtime.answer(pending->questionId,"approve");
   check("repeated_draft_submission_does_not_reenter_the_planner",calls==1 && actions==0 &&
         first.outcome==duplicate.outcome && first.savedDraftPath==duplicate.savedDraftPath);
   if(mode==std::string("decline"))
    check("declined_draft_and_later_approval_create_zero_files",first.outcome==RuntimeOutcome::CANCELLED && !std::filesystem::exists(path));
   else if(mode==std::string("occupied"))
    check("file_created_during_review_remains_untouched",first.outcome==RuntimeOutcome::FAILED && first.savedDraftPath.empty() && contents(path)=="existing content");
   else
    check("approved_draft_has_exact_readback_and_verified_path",first.outcome==RuntimeOutcome::COMPLETED &&
          std::filesystem::equivalent(Utf8::toPath(first.savedDraftPath),path) && contents(path)==markdown);
  }
 }
 return failures?1:0;
}
