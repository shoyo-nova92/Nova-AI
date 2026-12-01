#include "notion_research.hpp"
#include <iostream>
using nlohmann::json;
namespace {
std::string id(char c){return std::string(32,c);}
struct Fixture {
    NotionResearch research;json evidence=json::array();unsigned sequence=0;std::string day="2040-02-29";
    json put(const std::string& op,const std::string& target,json data,json parameters=json::object(),bool success=true){
        auto facts=json{{"success",success},{"source_id",target},{"data",data}};
        if(!success){facts["category"]="cancelled";facts["failure_category"]="cancelled";}
        parameters["target"]=target;
        auto item=json{{"id","e"+std::to_string(++sequence)},{"operation",op},{"request",{{"name",op},{"parameters",parameters}}},{"facts",facts}};
        evidence.push_back(item);research.observe(item);return item;
    }
    void clock(){auto item=json{{"id","clock"},{"operation","clock.now"},{"facts",{{"success",true},{"local_date",day}}}};evidence.push_back(item);research.observe(item);research.scope({{"kind","dated_tasks"},{"date",day},{"date_evidence_id","clock"}},evidence);}
    void sources(){auto item=json{{"id","roots"},{"operation","connection.sources"},{"facts",{{"success",true},{"sources",{{"sources",json::array({{{"url","https://example.test/"+id('a')},{"user_description","Primary"}},{{"url","https://example.test/"+id('c')},{"user_description","Other"}}})}}}}}};evidence.push_back(item);research.observe(item);}
    json schema(){return put("notion.read",id('b'),{{"object","data_source"},{"id",id('b')},{"properties",{{"Arbitrary moment",{{"id","when"},{"type","date"},{"date",json::object()}}},{"Signal",{{"id","flag"},{"type","checkbox"},{"checkbox",json::object()}}},{"Heading",{{"id","title"},{"type","title"}}}}}},{{"query","data_source"}});}
    json filter(){return {{"property","Arbitrary moment"},{"date",{{"equals",day}}}};}
    json query(json rows,bool more=false,json cursor=nullptr,const std::string& offset=""){return put("notion.query",id('b'),{{"results",rows},{"has_more",more},{"next_cursor",cursor}},{{"content",{{"filter",filter()}}},{"offset",offset}});}
    json row(bool done=false){return {{"id",id('d')},{"object","page"},{"properties",{{"Heading",{{"id","title"},{"type","title"},{"title",json::array({{{"plain_text","Observed work"}}})}}},{"Arbitrary moment",{{"id","when"},{"type","date"},{"date",{{"start",day},{"end",nullptr}}}}},{"Signal",{{"id","flag"},{"type","checkbox"},{"checkbox",done}}}}}};}
};
}
int main(){unsigned failed=0;auto check=[&](const char* name,bool pass){std::cout<<name<<": "<<(pass?"PASS":"FAIL")<<'\n';failed+=!pass;};
 {
    Fixture f;f.clock();auto op=json{{"name","notion.query"},{"parameters",{{"target",id('b')},{"content",json::object()}}}};
    auto repaired=f.research.repairQuery(op);check("schema_before_record_query",repaired["name"]=="notion.read" && repaired["parameters"]["query"]=="data_source");
    f.schema();repaired=f.research.repairQuery(op);check("filter_uses_observed_arbitrary_date_field",repaired["parameters"]["content"]["filter"]==f.filter());
 }
 {
    Fixture f;f.clock();f.schema();auto op=json{{"name","notion.query"},{"parameters",{{"target",id('b')},{"content",{{"filter",{{"property","Signal"},{"date",{{"equals",f.day}}}}}}}}}};
    bool rejected=false;try{f.research.repairQuery(op);}catch(const std::exception&){rejected=true;}check("date_filter_rejects_non_date_property",rejected);
 }
 {
    Fixture f;f.clock();f.sources();f.schema();f.query(json::array());auto p=f.research.projection();
    check("empty_current_query_does_not_cover_other_sources",!p.value("coverage_complete",true) && p["configured_sources"].size()==2 && p["tasks"].empty());
    check("qualified_empty_briefing_rejects_global_all_complete",f.research.briefing().find("Unchecked")!=std::string::npos && f.research.briefing().find("all tasks are complete")==std::string::npos);
 }
 {
    Fixture f;f.clock();f.schema();f.query(json::array({f.row()}));auto p=f.research.projection();
    check("arbitrary_checkbox_is_not_automatically_completion",p["tasks"].at(0)["completion"]=="unknown");
    auto schemaId=f.evidence[1]["id"];
    f.research.scope({{"kind","dated_tasks"},{"date",f.day},{"date_evidence_id","clock"},{"completion_rules",json::array({{{"source_id",id('b')},{"property_id","flag"},{"kind","checkbox"},{"evidence_id",schemaId}}})}},f.evidence);
    check("schema_grounded_completion_mapping_classifies_known_boolean",f.research.projection()["tasks"].at(0)["completion"]=="pending");
 }
 {
    Fixture f;f.clock();f.schema();f.query(json::array(),true,"cursor-one");
    f.put("notion.query",id('b'),json::object(),{{"content",{{"filter",f.filter()}}},{"offset","cursor-one"}},false);
    auto p=f.research.projection();bool pendingCursor=false;for(const auto& next:p["next_actions"])pendingCursor|=next["operation"]["parameters"].value("offset",std::string{})=="cursor-one";
    check("cancelled_cursor_remains_a_resume_dependency",pendingCursor);
    f.query(json::array(),false,nullptr,"cursor-one");p=f.research.projection();check("cursor_resume_completes_query_without_losing_first_page",p["resources"][id('b')]["queries"].begin().value()["complete"]==true);
 }
 {
    Fixture f;f.clock();f.schema();f.query(json::array(),false,nullptr,"unknown-cursor");auto p=f.research.projection();
    check("unlinked_terminal_page_cannot_establish_complete_query",p["resources"][id('b')]["queries"].begin().value()["complete"]==false);
 }
 {
    Fixture f;f.clock();auto first=f.put("notion.read",id('a'),{{"object","page"},{"id",id('a')}});auto failed=first;failed["id"]="body-cancelled";failed["facts"]["page_content"]={{"success",false},{"category","cancelled"}};f.research.observe(failed);
    auto body=f.research.projection()["resources"][id('a')]["body"];check("metadata_success_does_not_hide_cancelled_body",body=="unavailable");
    f.put("notion.children",id('a'),{{"results",json::array()},{"has_more",false},{"next_cursor",nullptr}});
    auto p=f.research.projection();check("recovered_body_is_not_a_current_blocker",p["resources"][id('a')]["body"]=="checked" && !p["resources"][id('a')].contains("body_error"));
 }
 {
    Fixture f;f.clock();f.put("notion.read",id('a'),{{"object","database"},{"data_sources",json::array({{{"id",id('b')}}})}});f.put("notion.read",id('c'),{{"object","database"},{"data_sources",json::array({{{"id",id('b')}}})}});f.schema();
    auto repaired=f.research.repairQuery({{"name","notion.query"},{"parameters",{{"target",id('c')},{"content",json::object()}}}});
    check("alias_views_share_canonical_data_source",repaired["parameters"]["target"]==id('b') && f.research.canonical(id('a'))==id('b'));
 }
 {
    Fixture f;auto bad=json{{"id","bad-clock"},{"operation","clock.now"},{"facts",{{"success",false},{"local_date",f.day}}}};
    bool rejected=false;try{f.research.scope({{"kind","dated_tasks"},{"date",f.day},{"date_evidence_id","bad-clock"}},json::array({bad}));}catch(const std::exception&){rejected=true;}check("failed_clock_cannot_authorize_date_scope",rejected);
 }
 {
    Fixture f;f.clock();f.schema();auto wrong=f.row();wrong["properties"]["Arbitrary moment"]["date"]["start"]="2039-02-28";f.query(json::array({wrong}));auto p=f.research.projection();
    check("provider_wrong_day_record_does_not_become_today_task",p["tasks"].empty() && !p["blockers"].empty());
 }
 {
    Fixture f;f.clock();f.schema();f.query(json::array({f.row()}));f.put("notion.children",id('d'),{{"results",json::array({{{"id",id('e')},{"type","to_do"},{"to_do",{{"rich_text",json::array({{{"plain_text","Native item"}}})}}}}})},{"has_more",false},{"next_cursor",nullptr}});auto p=f.research.projection();bool unknown=false;for(const auto& task:p["tasks"])if(task["id"]==id('e'))unknown=task["completion"]=="unknown";
    check("native_todo_missing_checked_is_unknown",unknown);
 }
 {
    Fixture f;f.clock();f.schema();f.query(json::array(),true,"loop");f.query(json::array(),true,"loop","loop");auto p=f.research.projection();bool loop=false;for(const auto& next:p["next_actions"])loop|=next["operation"]["parameters"].value("offset",std::string{})=="loop";
    check("provider_cursor_cycle_is_blocker_not_repeated_frontier",!loop && !p["blockers"].empty());
 }
 {
    Fixture f;f.schema();f.query(json::array());auto p=f.research.projection();check("dated_query_without_scope_cannot_bypass_done_guard",p["scope_required"]==true && p["dated_query_attempted"]==true && !p["coverage_complete"].get<bool>());
 }
 {
    Fixture f;f.clock();f.sources();auto metadata=f.put("notion.read",id('a'),{{"object","page"},{"id",id('a')}});
    bool rejected=false;try{f.research.scope({{"kind","dated_tasks"},{"date",f.day},{"date_evidence_id","clock"},{"source_assessments",json::array({{{"source_id",id('a')},{"relevance","excluded"},{"reason","Looks unrelated from metadata"},{"evidence_ids",json::array({metadata["id"]})}}})}},f.evidence);}catch(const std::exception&){rejected=true;}
    check("metadata_only_page_cannot_be_excluded_with_unread_body",rejected);
 }
 {
    Fixture f;f.clock();f.schema();auto row=f.row();const std::string note(2*1024*1024,'z');
    row["properties"]["Notes"]={{"id","notes"},{"type","rich_text"},{"rich_text",json::array({{{"plain_text",note}}})}};
    row["properties"]["Derived note"]={{"id","note-copy"},{"type","formula"},{"formula",{{"type","string"},{"string",note}}}};
    const auto observed=f.query(json::array({row}));const auto projection=f.research.projection();
    check("large_task_note_not_repeated_in_planning_projection",projection.dump().size()<50000 && projection.dump().find(std::string(1000,'z'))==std::string::npos);
    check("original_full_note_evidence_retained_for_targeted_retrieval",f.evidence.back()["facts"]["data"]["results"][0]["properties"]["Notes"]["rich_text"][0]["plain_text"]==note && observed["facts"]["data"]["results"][0]["properties"]["Derived note"]["formula"]["string"]==note);
    const auto& task=projection["tasks"][0];bool retrievable=false;
    for(const auto& field:task["stored_properties_not_in_projection"])if(field["name"]=="Notes")retrievable=field["evidence_id"]==observed["id"] && observed.at(json::json_pointer(field["path"].get<std::string>()))["rich_text"][0]["plain_text"]==note;
    check("compact_task_properties_keep_date_status_and_exact_retrieval_pointer",task["properties"]["Arbitrary moment"]["date"]["start"]==f.day && task["properties"]["Signal"]["checkbox"]==false && task["completion"]=="unknown" && retrievable);
 }
 {
    Fixture f;f.clock();f.schema();auto row=f.row();row["properties"]["Arbitrary moment"]["date"]["start"]=f.day+"T23:30:00-05:00";f.query(json::array({row}));auto p=f.research.projection();
    check("offset_timestamp_requires_timezone_interpretation_not_prefix_date_binding",p["tasks"].empty() && !p["blockers"].empty() && !p["coverage_complete"].get<bool>());
 }
 {
    Fixture f;f.day="2026-11-12";
    auto clock=json{{"id","clock"},{"operation","clock.now"},{"facts",{{"success",true},{"local_date",f.day}}}};
    auto sources=json{{"id","roots"},{"operation","connection.sources"},{"facts",{{"success",true},{"sources",{{"sources",json::array({
      {{"url","https://example.test/"+id('a')},{"name","Work list"},{"primary_todo",true},{"due_property","Arbitrary moment"},{"completion_property","Signal"}},
      {{"url","https://example.test/"+id('c')},{"name","Daily journal"}}})}}}}}};
    f.evidence.push_back(sources);f.research.observe(sources);f.evidence.push_back(clock);f.research.observe(clock);
    f.research.bindUpcomingWeeks("What's upcoming in my todo list this week or next week?",f.evidence);
    f.put("notion.read",id('a'),{{"object","database"},{"data_sources",json::array({{{"id",id('b')}}})}});
    auto schema=f.schema();auto& fields=schema["facts"]["data"]["properties"];
    fields["Arbitrary moment"]["id"]="P%5CJw";fields["Signal"]["id"]="fF%5E%3A";fields["Closed at"]={{"id","closed"},{"type","date"}};
    f.research.observe(schema);
    auto raw=json{{"and",json::array({{{"property","P\\Jw"},{"date",{{"on_or_after","2026-11-12"}}}},
        {{"property","P\\Jw"},{"date",{{"before","2026-11-26"}}}},{{"property","fF^:"},{"checkbox",{{"equals",false}}}}})}};
    auto fixed=f.research.repairQuery({{"name","notion.query"},{"parameters",{{"target",id('a')},{"content",{{"filter",raw}}}}}});
    const auto& filter=fixed["parameters"]["content"]["filter"]["and"];
    check("weekly_query_repairs_the_logged_property_ids_and_calendar_boundary",
      fixed["parameters"]["target"]==id('b') && filter[0]["property"]=="Signal" &&
      filter[1]["property"]=="Arbitrary moment" && filter[1]["date"]["on_or_after"]=="2026-11-12" &&
      filter[2]["date"]["on_or_before"]=="2026-11-22");
    auto row=f.row();row["properties"]["Signal"]["id"]="fF%5E%3A";row["properties"]["Arbitrary moment"]["date"]["start"]="2026-11-19";
    f.put("notion.query",id('b'),{{"results",json::array({row})},{"has_more",false},{"next_cursor",nullptr}},fixed["parameters"]);
    const auto p=f.research.projection();
    check("weekly_primary_list_reports_verified_dates_without_reading_the_daily_journal",
      p["coverage_complete"]==true && p["source_id"]==id('a') && p["tasks"].size()==1 &&
      p["tasks"][0]["due_date"]=="2026-11-19" && p["tasks"][0]["completion"]=="pending");
 }
 return failed?1:0;
}
