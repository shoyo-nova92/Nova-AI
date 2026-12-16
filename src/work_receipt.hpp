#pragma once

#include "runtime_outcome.hpp"
#include "utf8_text.hpp"
#include <algorithm>
#include <filesystem>
#include <string_view>

// Projects only observed facts and accepted dispatches into the desktop UI.
// Planner descriptions and task success are deliberately not evidence of an effect.
class OverlayWork {
    using Json = nlohmann::json;
    using Assurance = EffectAssurance;

public:
    explicit OverlayWork(std::string source) : source_(std::move(source)) {}

    Json observe(std::string_view type, const Json& data) {
        if (type == "SESSION_STARTED") {
            reset();
            return {{"source",source_},{"target",""},{"verified",""}};
        }
        if (type == "HANDOFF_REOBSERVED")
            return {{"source",source_},{"target",shortText(field(data,"title"),200)}};
        if (type != "EVIDENCE") return nullptr;
        const auto operation = field(data, "operation");
        const auto evidenceId = field(data, "id");
        const auto step = field(data, "step_id");
        const auto facts = object(data, "facts");
        const auto browser = object(facts, "browser");
        const auto action = object(facts, "browser_action");
        const auto result = field(action, "action_outcome");
        const auto failure = field(facts, "failure_category");
        const bool success = yes(facts, "success");
        std::string verified;
        Json update{{"source",source_}};
        if (failure=="tab_selection_required" || failure=="site_permission_required" ||
            failure=="browser_session_required" || failure=="stale_element")
            update["target"]="";

        if (operation=="browser.effect_confirmed" && yes(facts,"effect_confirmed")) {
            const auto human = field(facts,"evidence_source")=="user_report";
            replaceDispatch(field(facts,"action_evidence_id"));
            addEffect(step,human?"Direct user report":"Fresh Brave observation",
                      human?Assurance::USER_CONFIRMED:Assurance::CORRELATED,evidenceId);
            verified = human?"Browser outcome confirmed by you":"Browser outcome observed";
        } else if (!action.empty() || failure=="action_unverified" || yes(facts,"dispatch_accepted")) {
            if(success && (result=="navigation_observed" || result=="edited_form_closed" ||
                           result=="draft_text_observed" || result=="draft_updated")) {
                addEffect(step,"Brave post-action observation",Assurance::CORRELATED,evidenceId);
                if(result=="navigation_observed") verified="Observed navigation to the resulting page";
                else if(result=="edited_form_closed") verified="Observed the edit form close";
                else verified="Observed the edited text";
            } else if (success || failure=="action_unverified") {
                addEffect(step,operation.starts_with("browser.")?"Brave action dispatch":"Windows action dispatch",
                          Assurance::DISPATCH_CONFIRMED,evidenceId);
            }
        }

        if (success && !browser.empty() && operation!="browser.tabs") {
            const auto url = field(browser,"url");
            auto title = field(browser,"title");
            if(title.empty()) title=url;
            if(!title.empty()) update["target"]=shortText(title,200);
            if(url.starts_with("https://") || url.starts_with("http://"))
                addTarget({{"label",shortText(title,140)},{"url",url},{"kind","page"}});
            if(verified.empty() && operation=="browser.observe") verified="Observed the current Brave page";
        }
        if (success && operation=="application.observe") {
            const auto view=object(facts,"desktop_view");
            const auto window=object(view,"window");
            auto title=field(window,"window_title");
            if(title.empty()) title=field(window,"process_name");
            if(!title.empty()) {
                update["target"]=shortText(title,200);
                verified="Observed "+shortText(title,120);
            }
        }
        if(success && operation=="filesystem.search"){
            const auto rows=facts.find("results");
            size_t matches=0;
            if(rows!=facts.end() && rows->is_array())for(const auto& row:*rows){
                const auto kind=field(row,"entry_type");
                if(kind!="file" && kind!="directory")continue;
                if(addPath(field(row,"path"),kind=="directory"?"folder":"file")) ++matches;
                if(matches==3) break;
            }
            if(matches) verified=matches==1?"Found a filesystem match":"Found filesystem matches";
        }
        if(success && operation=="filesystem.inspect" && yes(facts,"exists")){
            const auto kind=field(facts,"type");
            if((kind=="file" || kind=="directory") &&
                addPath(field(facts,"resolved_path"),kind=="directory"?"folder":"file"))
                verified = kind=="file"?"Verified the file exists":"Verified the folder exists";
        }
        if(success && operation=="filesystem.create_file" && field(facts,"verified_kind")=="file_content" &&
           addPath(field(facts,"resolved_path"),"file")){
            verified="Created the file and checked its contents";
            addEffect(step,"File read-back",Assurance::EXACT,evidenceId);
        }
        if(!verified.empty()){
            update["verified"]=verified;
            addStep(verified);
        }
        return update.size()>1?update:Json(nullptr);
    }

    Json receipt(const TaskResult& result, const std::string& savedDraft = {}) const {
        auto effects=effects_;
        auto targets=targets_;
        auto steps=steps_;
        for(const auto& effect:result.effects)
            append(effects,{{"step",effect.stepId},{"source",effect.source},
                            {"assurance",assuranceName(effect.assurance)}});
        if(!savedDraft.empty()) {
            append(effects,{{"step","Markdown save"},{"source","File read-back"},
                            {"assurance",assuranceName(Assurance::EXACT)}});
            append(targets,pathTarget(savedDraft,"saved_draft"));
            append(steps,{{"text","Saved the reviewed Markdown and verified its exact contents."}});
        }
        if(steps.empty() && effects.empty() && targets.empty() && result.recovery.empty() &&
           result.lastExecutionIssue.empty())return nullptr;
        return {{"outcome",outcomeName(result.outcome)},{"assurance",assuranceName(aggregate(effects))},
                {"steps",steps},{"effects",effects},{"targets",targets},
                {"issue",shortText(result.lastExecutionIssue,360)},{"recovery",shortText(result.recovery,360)}};
    }

    void reset() {
        steps_=Json::array();
        effects_=Json::array();
        targets_=Json::array();
    }

private:
    std::string source_;
    Json steps_=Json::array(),effects_=Json::array(),targets_=Json::array();

    static std::string field(const Json& data, const char* key) {
        const auto value=data.find(key);
        return value!=data.end() && value->is_string()?value->get<std::string>():std::string{};
    }
    static bool yes(const Json& data, const char* key) {
        const auto value=data.find(key);
        return value!=data.end() && *value==true;
    }
    static Json object(const Json& parent, const char* key) {
        const auto value=parent.find(key);
        return value!=parent.end() && value->is_object()?*value:Json::object();
    }
    static std::string shortText(const std::string& value, size_t maximum) {
        return Utf8::truncate(value,maximum,"desktop receipt");
    }
    static void append(Json& list, Json item) {
        if(std::find(list.begin(),list.end(),item)!=list.end())return;
        if(list.size()>=5)list.erase(list.begin());
        list.push_back(std::move(item));
    }
    static Json pathTarget(const std::string& path, const std::string& kind) {
        const auto name=Utf8::path(Utf8::toPath(path).filename());
        return {{"label",name.empty()?path:name},{"path",path},{"kind",kind}};
    }
    void addStep(const std::string& text) {append(steps_,{{"text",text}});}
    void addTarget(Json target) {append(targets_,std::move(target));}
    bool addPath(const std::string& path, const std::string& kind) {
        if(path.empty() || !Utf8::toPath(path).is_absolute())return false;
        addTarget(pathTarget(path,kind));
        return true;
    }
    void addEffect(const std::string& step, const std::string& source, Assurance value, const std::string& id) {
        append(effects_,{{"step",step},{"source",source},{"assurance",assuranceName(value)},{"evidence_id",id}});
    }
    void replaceDispatch(const std::string& evidenceId){
        const auto found=std::find_if(effects_.begin(),effects_.end(),[&](const auto& item){
            return field(item,"evidence_id")==evidenceId && field(item,"assurance")=="DISPATCH_CONFIRMED";
        });
        if(found!=effects_.end())effects_.erase(found);
    }
    static Assurance aggregate(const Json& effects) {
        if(effects.empty()) return Assurance::UNAVAILABLE;
        auto grade=Assurance::EXACT;
        bool human=false;
        for(const auto& effect:effects){
            const auto value=assuranceFrom(field(effect,"assurance"));
            if(value==Assurance::USER_CONFIRMED) human=true;
            else if(static_cast<int>(value)<static_cast<int>(grade))grade=value;
        }
        if(grade==Assurance::UNAVAILABLE || grade==Assurance::DISPATCH_CONFIRMED)return grade;
        return human?Assurance::USER_CONFIRMED:grade;
    }
};
