#pragma once
#include <nlohmann/json.hpp>
#include <map>
#include <set>
#include <string>
#include <algorithm>
#include "planner_evidence.hpp"

// The journal stores exact events. This ledger tracks what they changed for the
// user's outstanding outcomes; another evidence ID is not itself progress.
class PlanningProgress {
    using json=nlohmann::json;
    std::string goal_;json requirements_=json::array(),facts_=json::object(),attempts_=json::object(),last_=json::object();
    std::set<std::string> factSignatures_,recallSignatures_;unsigned revision_=0,redundant_=0,recalls_=0,duplicateRecalls_=0;
    std::map<std::string,std::string> approachIds_;
public:
    static json recallContent(json value){
        if(value.is_object()){
            for(auto it=value.begin();it!=value.end();){
                const auto& key=it.key();const bool observationId=key=="id" && it->is_string() && it->get_ref<const std::string&>().starts_with("observation_");
                if(observationId || key=="observed_at" || key=="request_id" || key=="requested_path" || key=="requested_path_error" || key=="evidence_id" || key=="evidence_ids" || key.ends_with("_evidence_id") || key.ends_with("_evidence_ids"))it=value.erase(it);
                else {it.value()=recallContent(std::move(it.value()));++it;}
            }
        }else if(value.is_array())for(auto& item:value)item=recallContent(std::move(item));return value;
    }
    static json semantic(json value){
        if(value.is_object()){
            for(const auto* key:{"id","evidence_id","evidence_ids","observed_at","observed_at_utc","observed_at_100ns","message","request_id","created_by","last_edited_by","annotations","icon","cover","age_seconds","sequence","observation_token"})value.erase(key);
            for(auto it=value.begin();it!=value.end();){if(it.key().ends_with("_evidence_id") || it.key().ends_with("_evidence_ids") || it.key()=="discovered_by")it=value.erase(it);else ++it;}
            for(auto& field:value.items())field.value()=semantic(std::move(field.value()));
        }else if(value.is_array())for(auto& field:value)field=semantic(std::move(field));return value;
    }
    void reset(const std::string& goal){*this=PlanningProgress{};goal_=goal;}
    void plan(const json& steps){
        json next=json::array();for(const auto& step:steps)next.push_back({{"id",step.at("id")},{"description",step.at("description")},{"depends_on",step.value("depends_on",json::array())},{"completion_criteria",step.value("success_criteria",json("The requested outcome must be supported by observations."))},{"state",step.value("state",std::string("pending"))},{"completion",step.value("completion",json::object())}});
        // Renaming/rephrasing an unchanged pending checklist is not new evidence.
        bool resolved=false;for(const auto& item:next)if(item["state"]=="completed"){
            auto old=std::find_if(requirements_.begin(),requirements_.end(),[&](const auto& previous){return previous["id"]==item["id"] && previous["state"]=="completed";});resolved|=old==requirements_.end();
        }
        requirements_=std::move(next);if(resolved){++revision_;redundant_=0;}
    }
    json unresolved()const{json out=json::array();for(const auto& item:requirements_)if(item["state"]!="completed" && item["state"]!="retired")out.push_back(item["id"]);return out;}
    bool requirement(const std::string& id)const{for(const auto& item:requirements_)if(item["id"]==id && item["state"]!="completed" && item["state"]!="retired")return true;return false;}
    void observe(const json& item,const json& projection){
        const auto operation=item.value("operation",std::string{}),id=item.at("id").get<std::string>();
        const auto input=item.value("request",json{{"name",operation},{"parameters",json::object()}});
        const auto strategy=semantic(input).dump();
        const auto signature=operation.starts_with("notion.") && !projection.empty()?semantic(projection).dump():semantic(json{{"operation",input},{"facts",item.at("facts")}}).dump();
        const bool novel=factSignatures_.insert(signature).second;
        if(!approachIds_.contains(strategy))approachIds_[strategy]="approach_"+std::to_string(approachIds_.size()+1);
        auto& attempt=attempts_[approachIds_[strategy]];if(!attempt.is_object())attempt={{"operation",PlannerEvidence::preview(input,1800,"/request")},{"attempt_count",0}};
        attempt["attempt_count"]=attempt["attempt_count"].get<unsigned>()+1;attempt["latest_evidence_id"]=id;attempt["success"]=item.at("facts").value("success",false);
        attempt["effect"]=novel?"new_observed_fact_or_exhausted_approach":"no_new_semantic_fact";
        // Keep only small proven fact descriptors here; exact payloads stay in
        // evidence.jsonl and are retrieved by their IDs/JSON Pointers.
        facts_[id]={{"operation",operation},{"step_id",item.value("step_id",std::string{})},{"success",item.at("facts").value("success",false)},{"source_id",item.at("facts").value("source_id",std::string{})},{"failure_category",item.at("facts").value("failure_category",item.at("facts").value("category",std::string{}))},{"request",PlannerEvidence::preview(input,1800,"/request")}};
        if(item.at("facts").contains("data") && item.at("facts")["data"].is_object()){
            const auto& data=item.at("facts")["data"];if(data.contains("results"))facts_[id]["result_count"]=data["results"].size();for(const auto* field:{"has_more","next_cursor","object"})if(data.contains(field))facts_[id][field]=data[field];
        }
        if(!item.at("facts").value("success",false))facts_[id]["failure_message"]=PlannerEvidence::preview(item.at("facts").value("message",std::string{}),1200,"/facts/message");
        last_={{"step_id",item.value("step_id",std::string{})},{"evidence_id",id},{"operation",operation},{"meaningful_change",novel},{"remaining_requirement_ids",unresolved()},{"evaluation",operation.starts_with("notion.")?"Compared source/schema/query/body/status coverage against remaining research requirements.":"Recorded a new exact observed fact or exhausted approach for the owning requirement; completion still requires evidence."}};
        if(novel){++revision_;redundant_=0;}
    }
    bool recall(const std::string& evidenceId,const json& effectiveSlice){
        ++recalls_;auto slice=effectiveSlice;slice.erase("requested_path");slice.erase("requested_path_error");
        // Slice envelopes contain actual returned bytes/items and continuation.
        // Requested limit and unrelated later observations cannot reset this key.
        const auto key=recallContent(slice).dump();
        if(!recallSignatures_.insert(key).second){++duplicateRecalls_;++redundant_;last_={{"operation","inspect_evidence"},{"evidence_id",evidenceId},{"meaningful_change",false},{"reason","identical stored evidence/range already supplied"}};return false;}
        redundant_=0;last_={{"operation","inspect_evidence"},{"evidence_id",evidenceId},{"meaningful_change",false},{"new_targeted_information_supplied",true},{"reason","new evidence slice supplied for interpretation; retrieval alone does not satisfy a requirement"}};return true;
    }
    void unchanged(const std::string& reason){++redundant_;last_={{"meaningful_change",false},{"reason",reason}};}
    bool stagnant()const{return redundant_>=2;}
    void resumeWithFreshEvidence(){redundant_=0;}
    unsigned recallCount()const{return recalls_;}
    unsigned duplicateRecallCount()const{return duplicateRecalls_;}
    unsigned revision()const{return revision_;}
    json projection(const json& blockers=json::array())const{return {{"goal",goal_},{"requirements",requirements_},{"unresolved_requirement_ids",unresolved()},{"semantic_revision",revision_},{"observed_facts",facts_},{"attempted_approaches",attempts_},{"blockers",blockers},{"last_effect",last_},{"stagnant_decisions",redundant_},{"evidence_inspections",recalls_},{"repeated_evidence_inspections",duplicateRecalls_}};}
};
