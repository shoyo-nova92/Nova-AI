#pragma once
#include <nlohmann/json.hpp>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <map>
#include <optional>
#include <set>
#include <regex>
#include <string>
#include <vector>
#include <stdexcept>

// Read-only discovery state. Names and status labels are evidence, never routing
// rules. Raw observations stay in evidence.jsonl; this ledger projects coverage.
class NotionResearch {
    using json=nlohmann::json;
    json roots_=json::object(),resources_=json::object(),records_=json::object(),rules_=json::object();
    std::string date_,dateEvidence_,clockDate_,clockEvidence_;bool explicitScope_=false;mutable bool datedQueryAttempted_=false;
    std::string rangeStart_,rangeEnd_,scopeSource_,period_;
    std::map<std::string,std::string> aliases_;
    static std::string rich(const json& values){std::string out;if(values.is_array())for(const auto& value:values){if(value.contains("plain_text") && value["plain_text"].is_string())out+=value["plain_text"].get<std::string>();else if(value.contains("text") && value["text"].is_object())out+=value["text"].value("content",std::string{});}return out;}
    json& resource(const std::string& id){if(!resources_.contains(id))resources_[id]={{"id",id},{"kind","unknown"},{"body","unread"},{"schema",json::object()},{"queries",json::object()},{"parent_ids",json::array()},{"evidence_ids",json::array()}};return resources_[id];}
    static void cite(json& node,const std::string& id){if(!node.contains("evidence_ids"))node["evidence_ids"]=json::array();if(std::find(node["evidence_ids"].begin(),node["evidence_ids"].end(),id)==node["evidence_ids"].end())node["evidence_ids"].push_back(id);}
    void parent(const std::string& id,const std::string& parentId){if(id==parentId || parentId.empty())return;auto& node=resource(id);if(!node.contains("parent_id"))node["parent_id"]=parentId;if(std::find(node["parent_ids"].begin(),node["parent_ids"].end(),parentId)==node["parent_ids"].end())node["parent_ids"].push_back(parentId);}
    static json request(const std::string& name,const std::string& target,json parameters=json::object()){parameters["target"]=target;return {{"name",name},{"parameters",parameters}};}
    static bool retryable(const json& error){const auto category=error.value("category",std::string{});return category=="cancelled" || category=="transport" || category=="timeout" || category=="connection_error";}
    bool excluded(const std::string& id,std::set<std::string> seen={})const{
        auto found=resources_.find(id);if(found==resources_.end() || !seen.insert(id).second)return false;
        if(found->value("excluded",false))return true;
        if(roots_.contains(id))return !scopeSource_.empty() && id!=scopeSource_;
        const auto parents=found->value("parent_ids",json::array());if(parents.empty())return false;
        for(const auto& p:parents)if(!excluded(p.get<std::string>(),seen))return false;return true;
    }
    bool inScope(const std::string& id,std::set<std::string> seen={})const{
        if(!seen.insert(id).second)return false;auto found=records_.find(id);
        if(found!=records_.end()){
            if(found->value("native_todo",false) && !found->value("present",true))return false;
            if(found->contains("bindings"))for(const auto& binding:found->at("bindings").items())if(binding.value()==date_ && !date_.empty())return true;
            if(found->contains("parent_id") && inScope(found->at("parent_id").get<std::string>(),seen))return true;
            if(found->contains("source_id")){
                const auto source=found->at("source_id").get<std::string>();auto node=resources_.find(source);bool current=false;
                if(node!=resources_.end())for(const auto& query:node->at("queries").items())for(const auto& row:query.value().value("record_ids",json::array()))current|=row.is_string() && identity(row.get<std::string>())==id;
                if(current && inScope(source,seen))return true;
            }
        }
        auto node=resources_.find(id);if(node!=resources_.end())for(const auto& p:node->value("parent_ids",json::array()))if(inScope(p.get<std::string>(),seen))return true;
        return false;
    }
    static json bodyError(const json& result,const std::string& evidence){return {{"category",result.value("category",result.value("failure_category",std::string("unknown")))},{"http_status",result.value("http_status",0)},{"evidence_id",evidence}};}
    // Pages are keyed by requested cursor, not response number. Only a chain
    // rooted at the initial page can establish complete coverage.
    static void page(json& ledger,const json& result,const std::string& cursor,const std::string& evidence){
        if(!ledger.contains("pages"))ledger["pages"]=json::object();
        cite(ledger,evidence);
        if(!result.value("success",false)){ledger["last_error"]=bodyError(result,evidence);ledger["complete"]=false;return;}
        const auto data=result.value("data",json::object());
        if(!data.is_object() || !data.contains("results") || !data["results"].is_array() || !data.contains("has_more") || !data["has_more"].is_boolean()){
            ledger["last_error"]={{"category","invalid_response"},{"evidence_id",evidence}};ledger["complete"]=false;return;
        }
        json next={{"results",data["results"]},{"has_more",data["has_more"]},{"next_cursor",data.value("next_cursor",json())},{"evidence_id",evidence}};
        if(cursor.empty() && ledger["pages"].contains("") && ledger["pages"][""]["results"]!=next["results"])ledger["pages"]=json::object();
        ledger["pages"][cursor]=next;ledger.erase("last_error");ledger.erase("pagination_error");
        ledger["complete"]=false;ledger["next_cursor"]=nullptr;ledger["record_ids"]=json::array();ledger["reachable_pages"]=json::array();
        std::string at;std::set<std::string> visited;
        while(ledger["pages"].contains(at)){
            if(!visited.insert(at).second){ledger["pagination_error"]="Provider cursor cycle; coverage is incomplete.";break;}
            const auto& current=ledger["pages"][at];ledger["reachable_pages"].push_back(at);
            for(const auto& row:current["results"])if(row.contains("id") && row["id"].is_string())ledger["record_ids"].push_back(row["id"]);
            if(!current["has_more"].get<bool>()){ledger["complete"]=true;break;}
            if(!current["next_cursor"].is_string() || current["next_cursor"].get<std::string>().empty()){ledger["pagination_error"]="Provider has_more without a usable next_cursor.";break;}
            at=current["next_cursor"].get<std::string>();ledger["next_cursor"]=at;
        }
        if(ledger["reachable_pages"].empty())ledger["pagination_error"]="A continuation was observed without its initial page.";
    }
    static std::string decodeId(const std::string& id){
        auto hex=[](char c){return c>='0' && c<='9'?c-'0':c>='A' && c<='F'?c-'A'+10:c>='a' && c<='f'?c-'a'+10:-1;};
        std::string out;
        for(size_t i=0;i<id.size();++i){
            if(id[i]=='%' && i+2<id.size() && hex(id[i+1])>=0 && hex(id[i+2])>=0){
                out+=static_cast<char>(16*hex(id[i+1])+hex(id[i+2]));i+=2;
            }else out+=id[i];
        }return out;
    }
    std::string propertyName(const json& schema,const std::string& name)const{
        if(schema.contains(name))return name;
        for(const auto& field:schema.items())if(field.value().value("id",std::string{})==name)return field.key();
        std::string found;
        for(const auto& field:schema.items()){
            const auto id=field.value().value("id",std::string{});
            if(id.empty() || decodeId(id)!=decodeId(name))continue;
            if(!found.empty())return {};
            found=field.key();
        }return found;
    }
    const json* property(const json& schema,const std::string& name)const{
        const auto key=propertyName(schema,name);return key.empty()?nullptr:&schema.at(key);
    }
    void normalizeFilter(json& filter,const json& schema)const{
        if(!filter.is_object())return;
        for(const auto* key:{"and","or"})if(filter.contains(key) && filter[key].is_array())
            for(auto& clause:filter[key])normalizeFilter(clause,schema);
        if(filter.contains("property") && filter["property"].is_string()){
            auto name=propertyName(schema,filter["property"]);
            if(!name.empty())filter["property"]=std::move(name);
        }
    }
    static std::optional<std::chrono::sys_days> civilDate(const std::string& value){
        using namespace std::chrono;
        if(value.size()!=10 || value[4]!='-' || value[7]!='-')return {};
        for(size_t i=0;i<value.size();++i)if(i!=4 && i!=7 && (value[i]<'0' || value[i]>'9'))return {};
        const auto day=year(std::stoi(value.substr(0,4)))/std::stoi(value.substr(5,2))/std::stoi(value.substr(8,2));
        if(!day.ok())return {};
        return sys_days(day);
    }
    static std::string civilString(std::chrono::sys_days value){
        const std::chrono::year_month_day day{value};
        char text[24];std::snprintf(text,sizeof text,"%04d-%02u-%02u",int(day.year()),unsigned(day.month()),unsigned(day.day()));
        return text;
    }
    bool rangeMode()const{return !rangeStart_.empty();}
    bool rangeTerms(const json& filter,std::string& field,json& other)const{
        if(!filter.is_object())return false;
        if(filter.contains("and")){
            if(!filter["and"].is_array())return false;
            for(const auto& part:filter["and"])if(!rangeTerms(part,field,other))return false;
        }else if(filter.contains("date") && filter.contains("property") && filter["property"].is_string()){
            const auto name=filter["property"].get<std::string>();
            if(!field.empty() && field!=name)return false;
            field=name;
        }else{
            if(dateFilter(filter))return false;
            other.push_back(filter);
        }return true;
    }
    json dateFilterFor(const std::string& field,json other=json::array())const{
        if(!rangeMode())return {{"property",field},{"date",{{"equals",date_}}}};
        other.push_back({{"property",field},{"date",{{"on_or_after",rangeStart_}}}});
        other.push_back({{"property",field},{"date",{{"on_or_before",rangeEnd_}}}});
        return {{"and",other}};
    }
    bool filterInScope(const json& filter)const{
        if(date_.empty())return false;
        if(!rangeMode())return filterDate(filter)==date_;
        std::string field;json other=json::array();
        return rangeTerms(filter,field,other) && !field.empty() && dateFilterFor(field,other)==filter;
    }
    std::string configuredField(const std::string& target,const char* field)const{
        for(const auto& root:roots_.items())if(canonical(root.key())==target &&
            (scopeSource_.empty() || scopeSource_==root.key())){
            auto name=root.value().value(field,std::string{});if(!name.empty())return name;
        }
        return {};
    }
    bool validateFilter(const json& filter,const json& schema)const{
        if(!filter.is_object())return false;
        if(filter.contains("and") || filter.contains("or")){const auto key=filter.contains("and")?"and":"or";if(!filter[key].is_array() || filter[key].empty())return false;for(const auto& part:filter[key])if(!validateFilter(part,schema))return false;return true;}
        if(filter.contains("timestamp"))return filter["timestamp"].is_string() && filter.contains(filter["timestamp"].get<std::string>());
        if(!filter.contains("property") || !filter["property"].is_string())return false;
        const auto* definition=property(schema,filter["property"]);if(!definition)return false;
        const auto type=definition->value("type",std::string{});
        return !type.empty() && filter.contains(type) && filter[type].is_object();
    }
    static std::string filterDate(const json& value){
        if(!value.is_object())return {};
        if(value.contains("date") && value["date"].is_object() && value["date"].contains("equals") && value["date"]["equals"].is_string())return value["date"]["equals"];
        if(value.contains("and") && value["and"].is_array()){std::string date;for(const auto& part:value["and"]){auto candidate=filterDate(part);if(!candidate.empty()){if(!date.empty() && date!=candidate)return {};date=candidate;}}return date;}return {};
    }
    static bool dateFilter(const json& value){if(value.is_object()){if(value.contains("date"))return true;for(const auto& part:value.items())if(dateFilter(part.value()))return true;}else if(value.is_array())for(const auto& part:value)if(dateFilter(part))return true;return false;}
    std::string filterProperty(const json& filter)const{if(filter.is_object() && filter.contains("date") && filter.contains("property") && filter["property"].is_string())return filter["property"];if(filter.is_object() && filter.contains("and"))for(const auto& part:filter["and"]){auto result=filterProperty(part);if(!result.empty())return result;}return {};}
    std::string completion(const json& record)const{
        if(record.value("native_todo",false))return record.contains("checked") && record["checked"].is_boolean()?(record["checked"].get<bool>()?"completed":"pending"):"unknown";
        const auto source=record.value("source_id",std::string{});auto rule=rules_.find(source);if(rule==rules_.end())return "unknown";
        const auto raw=record.value("properties",json::object());const auto wanted=rule->value("property_id",std::string{});
        for(const auto& field:raw.items())if(field.value().value("id",std::string{})==wanted){
            const auto kind=rule->value("kind",std::string{});if(kind=="checkbox" && field.value().contains("checkbox") && field.value()["checkbox"].is_boolean())return field.value()["checkbox"].get<bool>()?"completed":"pending";
            if((kind=="status" || kind=="select") && field.value().contains(kind) && field.value()[kind].is_object()){
                auto option=field.value()[kind].value("id",std::string{});for(const auto& id:rule->value("completed_option_ids",json::array()))if(id==option)return "completed";for(const auto& id:rule->value("pending_option_ids",json::array()))if(id==option)return "pending";
            }
        }return "unknown";
    }
    void children(const std::string& owner,const json& result,const std::string& evidence,const std::string& cursor=""){
        auto& node=resource(owner);cite(node,evidence);
        auto& ledger=node["body_pages"];if(!ledger.is_object())ledger=json::object();page(ledger,result,cursor,evidence);
        if(!result.value("success",false)){node["body"]="unavailable";node["body_error"]=bodyError(result,evidence);return;}
        node["body"]=ledger.value("complete",false)?"checked":"partial";node["body_next_cursor"]=ledger.value("next_cursor",json());node.erase("body_error");
        if(!ledger.contains("reachable_pages"))return;
        for(auto& record:records_.items())if(record.value().value("native_todo",false) && record.value().value("parent_id",std::string{})==owner)record.value()["present"]=false;
        for(const auto& position:ledger["reachable_pages"])for(const auto& block:ledger["pages"][position.get<std::string>()]["results"]){
            const auto id=identity(block.value("id",std::string{}));if(id.empty())continue;const auto type=block.value("type",std::string{});
            if(type=="child_database" || type=="child_page" || block.value("has_children",false)){
                auto& child=resource(id);if(child.value("kind",std::string{})=="unknown")child["kind"]=type=="child_database"?"database":type=="child_page"?"page":"block";
                parent(id,owner);child["discovered_by"]=evidence;if(block.contains(type) && block[type].is_object())child["title"]=block[type].value("title",std::string{});
            }
            if(type=="to_do" && block.contains(type) && block[type].is_object()){
                records_[id]={{"id",id},{"parent_id",owner},{"title",rich(block[type].value("rich_text",json::array()))},{"native_todo",true},{"present",true},{"checked",block[type].contains("checked") && block[type]["checked"].is_boolean()?block[type]["checked"]:json()},{"evidence_id",evidence},{"date_binding","parent"}};
            }
        }
    }
    static json contentOf(const json& input){auto content=input.value("content",json::object());if(content.is_string())content=json::parse(content.get<std::string>(),nullptr,false);return content.is_object()?content:json::object();}
public:
    static std::string identity(std::string value){value=value.substr(0,value.find_first_of("?#"));std::smatch match;if(!std::regex_search(value,match,std::regex("([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|[0-9a-fA-F]{32})$")))return {};value=match[1];value.erase(std::remove(value.begin(),value.end(),'-'),value.end());std::transform(value.begin(),value.end(),value.begin(),[](unsigned char c){return std::tolower(c);});return value;}
    std::string canonical(std::string id)const{id=identity(id);auto found=aliases_.find(id);return found==aliases_.end()?id:found->second;}
    bool active()const{return !resources_.empty() || !roots_.empty();}
    const std::string& date()const{return date_;}
    void bindUpcomingWeeks(const std::string& request,const json& evidence){
        if(!date_.empty() || clockEvidence_.empty())return;
        std::string text=request;
        std::transform(text.begin(),text.end(),text.begin(),[](unsigned char c){return std::tolower(c);});
        if(!std::regex_search(text,std::regex(R"(\b(upcoming|upcomming|due|to[ -]?do|tasks?)\b)")))return;
        const bool thisWeek=std::regex_search(text,std::regex(R"(\bthis\s+week\b)"));
        const bool nextWeek=std::regex_search(text,std::regex(R"(\bnext\s+week\b)"));
        if(!thisWeek && !nextWeek)return;
        auto requestScope=json{{"kind","dated_tasks"},{"date",clockDate_},{"date_evidence_id",clockEvidence_},
            {"period",thisWeek?(nextWeek?"this_and_next_week":"this_week"):"next_week"}};
        std::set<std::string> named,primary;
        for(const auto& root:roots_.items()){
            auto label=root.value().value("name",std::string{});
            std::transform(label.begin(),label.end(),label.begin(),[](unsigned char c){return std::tolower(c);});
            if(!label.empty() && text.find(label)!=std::string::npos)named.insert(root.key());
            if(root.value().value("primary_todo",false))primary.insert(root.key());
        }
        if(named.size()==1)requestScope["source_id"]=*named.begin();
        else if(named.empty() && primary.size()==1 && text.find("page")==std::string::npos &&
            text.find("across")==std::string::npos && text.find("all sources")==std::string::npos)
            requestScope["source_id"]=*primary.begin();
        scope(requestScope,evidence);
    }
    void scope(const json& scope,const json& evidence){
        if(scope.value("kind",std::string{})!="dated_tasks")return;
        const auto date=scope.value("date",std::string{}),id=scope.value("date_evidence_id",std::string{});bool verified=false;
        for(const auto& item:evidence)if(item.value("id",std::string{})==id && item.value("operation",std::string{})=="clock.now" && item.at("facts").value("success",false) && item.at("facts").value("local_date",std::string{})==date)verified=true;
        if(!verified)throw std::runtime_error("research_scope.date must match cited successful clock.now evidence; no sample-row or first-query date inference is allowed.");
        const auto period=scope.value("period",period_.empty()?std::string("day"):period_);
        if(!date_.empty() && (date_!=date || period!=period_))throw std::runtime_error("Research period changed without explicit user-scope revision.");
        auto anchor=civilDate(date);
        if(!anchor)throw std::runtime_error("The verified clock did not provide a valid calendar date.");
        if(period!="day"){
            using namespace std::chrono;
            const auto monday=*anchor-days(weekday(*anchor).iso_encoding()-1);
            if(period=="this_week"){rangeStart_=date;rangeEnd_=civilString(monday+days(6));}
            else if(period=="next_week"){rangeStart_=civilString(monday+days(7));rangeEnd_=civilString(monday+days(13));}
            else if(period=="this_and_next_week"){rangeStart_=date;rangeEnd_=civilString(monday+days(13));}
            else throw std::runtime_error("Use day, this_week, next_week, or this_and_next_week for the research period.");
        }
        const auto source=identity(scope.value("source_id",std::string{}));
        if(scope.contains("source_id") && (source.empty() || !roots_.contains(source) || (!scopeSource_.empty() && scopeSource_!=source)))
            throw std::runtime_error("A named task source must match a configured Notion source from connection.sources.");
        if(!source.empty())scopeSource_=source;
        date_=date;dateEvidence_=id;period_=period;explicitScope_=true;
        for(const auto& rule:scope.value("completion_rules",json::array())){
            const auto source=canonical(rule.value("source_id",std::string{})),field=rule.value("property_id",std::string{}),kind=rule.value("kind",std::string{}),proof=rule.value("evidence_id",std::string{});
            auto found=resources_.find(source);if(found==resources_.end() || found->value("schema_evidence_id",std::string{})!=proof)throw std::runtime_error("Completion rule must cite this source's observed schema.");
            const auto* definition=property(found->at("schema"),field);if(!definition || definition->value("type",std::string{})!=kind || (kind!="checkbox" && kind!="status" && kind!="select"))throw std::runtime_error("Completion rule does not match an observed checkbox/status/select property.");
            if(kind!="checkbox"){
                std::set<std::string> options,used;for(const auto& option:definition->value(kind,json::object()).value("options",json::array()))options.insert(option.value("id",std::string{}));
                for(const auto* state:{"completed_option_ids","pending_option_ids"})for(const auto& option:rule.value(state,json::array()))if(!option.is_string() || !options.contains(option.get<std::string>()) || !used.insert(option.get<std::string>()).second)throw std::runtime_error("Completion option mapping must be disjoint and grounded in observed option identities.");
            }
            auto stored=rule;stored["property_id"]=definition->value("id",field);rules_[source]=stored;
        }
        for(const auto& assessment:scope.value("source_assessments",json::array()))if(assessment.value("relevance",std::string{})=="excluded"){
            const auto source=identity(assessment.value("source_id",std::string{}));auto found=resources_.find(source);bool cited=false;
            if(found!=resources_.end())for(const auto& proof:assessment.value("evidence_ids",json::array()))if(std::find(found->at("evidence_ids").begin(),found->at("evidence_ids").end(),proof)!=found->at("evidence_ids").end())cited=true;
            bool inspected=false;
            if(found!=resources_.end()){
                const auto kind=found->value("kind",std::string{});
                inspected=(kind=="page" || kind=="block")?found->value("body",std::string{})=="checked":kind=="data_source"?found->contains("schema_evidence_id"):false;
                if(kind=="database"){
                    const auto children=found->value("data_sources",json::array());inspected=!children.empty();
                    for(const auto& child:children){auto schema=resources_.find(child.get<std::string>());inspected&=schema!=resources_.end() && schema->contains("schema_evidence_id");}
                }
            }
            if(!cited || !inspected || assessment.value("reason",std::string{}).empty())throw std::runtime_error("Excluding a source requires inspected body/schema evidence and a relevance reason; metadata alone cannot hide unread tasks.");
            (*found)["excluded"]=true;(*found)["exclusion"]=assessment;
        }
    }
    void observe(const json& item){
        const auto& facts=item.at("facts");const auto op=item.value("operation",std::string{}),evidence=item.at("id").get<std::string>();const auto input=item.value("request",json::object()).value("parameters",json::object());
        if(op=="clock.now" && facts.value("success",false)){clockDate_=facts.value("local_date",std::string{});clockEvidence_=evidence;return;}
        if(op=="connection.sources" && facts.value("success",false)){
            for(const auto& source:facts.value("sources",json::object()).value("sources",json::array())){const auto id=identity(source.value("url",std::string{}));if(id.empty())continue;roots_[id]={{"id",id},{"url",source.value("url",std::string{})},{"name",source.value("name",std::string{})},{"description",source.value("user_description",std::string{})},{"primary_todo",source.value("primary_todo",false)},{"due_property",source.value("due_property",std::string{})},{"completion_property",source.value("completion_property",std::string{})},{"evidence_id",evidence}};resource(id);}return;
        }
        if(!op.starts_with("notion."))return;auto id=identity(facts.value("source_id",input.value("target",std::string{})));if(id.empty())return;
        if(op=="notion.query")id=canonical(id);auto& node=resource(id);cite(node,evidence);const auto cursor=input.value("offset",std::string{});
        if(op=="notion.query"){
            node["kind"]="data_source";const auto content=contentOf(input),filter=content.value("filter",json::object());const auto requestedDate=filterDate(filter),key=filter.dump();
            datedQueryAttempted_|=dateFilter(filter);
            auto& query=node["queries"][key];if(!query.is_object())query={{"filter",filter},{"date",requestedDate},{"evidence_ids",json::array()},{"record_ids",json::array()},{"pages",json::object()}};
            const bool typed=node.contains("schema_evidence_id") && (filter.empty() || validateFilter(filter,node["schema"]));query["schema_validated"]=typed;page(query,facts,cursor,evidence);
            if(!typed)query["scope_error"]="No matching observed schema validates this query.";else query.erase("scope_error");
            query.erase("unresolved_records");
            if(dateFilter(filter) && date_.empty())query["scope_error"]="Dated query was attempted without a verified requested-date scope.";
            else if(dateFilter(filter) && !filterInScope(filter))query["scope_error"]="Query date differs from the verified requested-date scope.";
            if(!facts.value("success",false))return;
            for(auto& record:records_.items())if(record.value().contains("bindings"))record.value()["bindings"].erase(id+":"+key);
            if(!query.contains("reachable_pages"))return;
            for(const auto& position:query["reachable_pages"])for(const auto& row:query["pages"][position.get<std::string>()]["results"]){
                const auto rowId=identity(row.value("id",std::string{}));if(rowId.empty())continue;const auto properties=row.value("properties",json::object());
                json record={{"id",rowId},{"source_id",id},{"evidence_id",query["pages"][position.get<std::string>()]["evidence_id"]},{"title",""},{"properties",properties},{"bindings",records_.contains(rowId)?records_[rowId].value("bindings",json::object()):json::object()}};
                for(const auto& prop:properties.items())if(prop.value().value("type",std::string{})=="title")record["title"]=rich(prop.value().value("title",json::array()));
                bool matches=typed && filterInScope(filter);
                if(matches){
                    const auto field=propertyName(node["schema"],filterProperty(filter));
                    const auto dateValue=properties.contains(field)?properties[field].value("date",json()):json();
                    const auto start=dateValue.is_object() && dateValue.contains("start") && dateValue["start"].is_string()?dateValue["start"].get<std::string>():std::string{};
                    const bool dateOnly=bool(civilDate(start));
                    matches=properties.contains(field) && properties[field].value("type",std::string{})=="date" && dateOnly &&
                        (rangeMode()?start>=rangeStart_ && start<=rangeEnd_:start==date_);
                    if(matches)record["due_date"]=start;
                    if(!matches){
                        query["scope_error"]=!start.empty() && !dateOnly?"Timestamped date requires timezone-aware interpretation; textual date prefix does not establish the user's local day.":"Provider returned a record that does not establish the requested date binding.";
                        if(!query.contains("unresolved_records"))query["unresolved_records"]=json::array();
                        query["unresolved_records"].push_back({{"id",rowId},{"evidence_id",record["evidence_id"]},{"date_value",dateValue},{"reason",query["scope_error"]}});
                    }
                }
                if(matches)record["bindings"][id+":"+key]=date_;records_[rowId]=record;
                const bool directTaskList=rangeMode() && !scopeSource_.empty() && canonical(scopeSource_)==id &&
                    roots_.at(scopeSource_).value("primary_todo",false);
                if((matches || inScope(id)) && !directTaskList){auto& body=resource(rowId);body["kind"]="page";parent(rowId,id);body["discovered_by"]=evidence;}
            }
            return;
        }
        if(op=="notion.children"){children(id,facts,evidence,cursor);return;}
        if(!facts.value("success",false)){node["last_error"]=bodyError(facts,evidence);return;}node.erase("last_error");const auto data=facts.value("data",json::object());
        if(op=="notion.read"){
            const auto kind=data.value("object",facts.value("resolved_kind",std::string("unknown")));node["kind"]=kind;node["metadata_evidence_id"]=evidence;if(data.contains("title"))node["title"]=rich(data["title"]);
            if(kind=="data_source" && data.contains("properties") && data["properties"].is_object()){
                node["schema"]=data["properties"];node["schema_evidence_id"]=evidence;
                if(data.contains("parent") && data["parent"].contains("database_id"))parent(id,identity(data["parent"]["database_id"]));
                const auto checkbox=configuredField(id,"completion_property");
                if(!checkbox.empty())if(const auto* definition=property(node["schema"],checkbox);definition && definition->value("type",std::string{})=="checkbox")
                    rules_[id]={{"property_id",definition->value("id",checkbox)},{"kind","checkbox"},{"evidence_id",evidence}};
            }
            if(kind=="database"){
                aliases_.erase(id);
                node["data_sources"]=json::array();for(const auto& source:data.value("data_sources",json::array())){const auto child=identity(source.value("id",std::string{}));if(child.empty())continue;node["data_sources"].push_back(child);resource(child)["kind"]="data_source";parent(child,id);resource(child)["discovered_by"]=evidence;}
                if(node["data_sources"].size()==1)aliases_[id]=node["data_sources"][0].get<std::string>();
            }
            if(kind=="page" && facts.contains("page_content"))children(id,facts["page_content"],evidence);
        }
    }
    json repairQuery(const json& operation)const{
        auto out=operation;if(operation.value("name",std::string{})!="notion.query")return out;datedQueryAttempted_|=dateFilter(contentOf(operation.at("parameters")).value("filter",json::object()));const auto target=canonical(operation.at("parameters").at("target"));if(target.empty())throw std::runtime_error("Notion query requires an observed resource UUID.");out["parameters"]["target"]=target;auto found=resources_.find(target);
        if(found!=resources_.end() && found->value("kind",std::string{})=="database" && found->value("data_sources",json::array()).size()>1)throw std::runtime_error("Select an observed canonical data source after inspecting its schema; this database contains several.");
        if(found==resources_.end() || !found->contains("schema_evidence_id"))return request("notion.read",target,{{"query","data_source"}});
        auto content=contentOf(out["parameters"]);const auto& schema=found->at("schema");
        if(content.contains("filter")){
            normalizeFilter(content["filter"],schema);
            if(!validateFilter(content["filter"],schema))throw std::runtime_error("Notion filter must use observed property names or IDs and matching schema types.");
        }
        if(rangeMode() && !inScope(target)){
            std::string field;json other=json::array();
            if(content.contains("filter") && !rangeTerms(content["filter"],field,other))
                throw std::runtime_error("Use a single observed due-date property in a conjunction for the calendar range.");
            const auto configured=propertyName(schema,configuredField(target,"due_property"));
            if(!configured.empty() && property(schema,configured)->value("type",std::string{})=="date")field=configured;
            if(field.empty()){
                for(const auto& candidate:schema.items())if(candidate.value().value("type",std::string{})=="date"){
                    if(!field.empty())throw std::runtime_error("Several date properties are available. Select the observed due-date field.");
                    field=candidate.key();
                }
            }
            if(field.empty())throw std::runtime_error("No observed date property binds this source to the requested weeks.");
            content["filter"]=dateFilterFor(field,other);
        }else if(!date_.empty() && !content.contains("filter") && !inScope(target)){
            std::vector<std::string> dates;for(const auto& field:schema.items())if(field.value().value("type",std::string{})=="date")dates.push_back(field.key());
            if(dates.size()!=1)throw std::runtime_error(dates.empty()?"No observed date property binds this source to the requested day. Supply a grounded relation/date interpretation before scanning records.":"Multiple observed date properties require a grounded scope choice; do not pick the first field.");
            content["filter"]={{"property",dates[0]},{"date",{{"equals",date_}}}};
        }
        if(content.contains("filter") && !validateFilter(content["filter"],schema))throw std::runtime_error("Notion filter must use observed property identities and matching schema types.");
        const auto requestedDate=filterDate(content.value("filter",json::object()));if(!date_.empty() && !requestedDate.empty() && requestedDate!=date_)throw std::runtime_error("Query date differs from retained requested scope; do not scan unrelated historical data.");
        out["parameters"]["content"]=content;return out;
    }
    json frontier()const{
        json out=json::array();std::set<std::string> operations;auto add=[&](const json& op,const std::string& why){if(operations.insert(op.dump()).second)out.push_back({{"operation",op},{"reason",why}});};
        for(const auto& root:roots_.items()){const auto& node=resources_.at(root.key());if(excluded(root.key()))continue;if(!node.contains("metadata_evidence_id") && (!node.contains("last_error") || retryable(node["last_error"])))add(request("notion.read",root.key()),"Inspect this unchecked configured source before claiming cross-source task coverage.");}
        for(const auto& entry:resources_.items()){
            const auto& node=entry.value();const auto id=entry.key(),kind=node.value("kind",std::string{});if(excluded(id))continue;if(node.contains("last_error") && !retryable(node["last_error"]))continue;
            if(kind=="database" && !node.contains("metadata_evidence_id"))add(request("notion.read",id,{{"query","database"}}),"Resolve this observed database container to canonical data-source identities.");
            if(kind=="data_source"){
                if(!node.contains("schema_evidence_id")){add(request("notion.read",id,{{"query","data_source"}}),"Retrieve the property schema; record queries are not schema retrieval.");continue;}
                bool dated=false;for(const auto& item:node.at("queries").items()){
                    const auto& q=item.value();if(filterInScope(q["filter"]) && q.value("schema_validated",false))dated=true;
                    if(inScope(id) && q.value("schema_validated",false) && q.value("filter",json::object()).empty())dated=true;
                    if(q.contains("pagination_error"))continue;
                    if(!q.value("complete",false) && q.value("next_cursor",json()).is_string() && (!q.contains("last_error") || retryable(q["last_error"])))add(request("notion.query",id,{{"content",{{"filter",q["filter"]}}},{"offset",q["next_cursor"]}}),"Continue the same query using its unconsumed provider cursor.");
                }
                if(!date_.empty() && !dated){if(inScope(id))add(request("notion.query",id,{{"content",json::object()}}),"Inspect records inside an already date-bound parent; date membership comes from that observed parent.");else {
                    const auto configured=propertyName(node.at("schema"),configuredField(id,"due_property"));
                    std::vector<std::string> fields;for(const auto& field:node.at("schema").items())if(field.value().value("type",std::string{})=="date")fields.push_back(field.key());
                    const auto chosen=std::find(fields.begin(),fields.end(),configured)!=fields.end()?configured:fields.size()==1?fields.front():std::string{};
                    if(!chosen.empty())add(request("notion.query",id,{{"content",{{"filter",dateFilterFor(chosen)}}}}),"Check the verified calendar scope with the observed due-date property.");
                }}
            }
            if((kind=="page" || kind=="block") && node.value("body",std::string{})!="checked"){
                if(node.contains("body_pages") && node["body_pages"].contains("pagination_error"))continue;
                if(node.contains("body_error") && !retryable(node["body_error"]))continue;json parameters=json::object();const auto next=node.value("body_next_cursor",json());if(next.is_string())parameters["offset"]=next;add(request("notion.children",id,parameters),"Inspect/continue this relevant body without repeating successful metadata retrieval.");
            }
        }return out;
    }
    json projection()const{
        json sources=json::array(),tasks=json::array(),gaps=json::array(),resources=resources_,absences=json::array();bool statuses=true;
        std::map<std::string,std::string> propertyPaths;
        for(const auto& source:resources_.items())for(const auto& query:source.value().at("queries").items()){
            if(!query.value().contains("pages"))continue;
            for(const auto& page:query.value()["pages"].items()){
                const auto& rows=page.value().at("results");
                for(size_t index=0;index<rows.size();++index){
                    const auto rowId=identity(rows[index].value("id",std::string{}));
                    if(!rowId.empty())propertyPaths[page.value().value("evidence_id",std::string{})+":"+rowId]="/facts/data/results/"+std::to_string(index)+"/properties";
                }
            }
        }
        for(const auto& root:roots_.items()){const auto& node=resources_.at(root.key());sources.push_back({{"id",root.key()},{"name",root.value()["name"]},{"description",root.value()["description"]},{"primary_todo",root.value()["primary_todo"]},{"due_property",root.value()["due_property"]},{"metadata_checked",node.contains("metadata_evidence_id")},{"body",node.value("body",std::string{})},{"excluded",excluded(root.key())}});}
        for(const auto& entry:records_.items())if(inScope(entry.key()) && !excluded(entry.value().value("source_id",std::string{}))){
            auto record=entry.value();record.erase("bindings");record["in_scope"]=true;record["completion"]=completion(record);if(record["completion"]=="unknown")statuses=false;
            // Keep task/date/completion/link semantics in planning. Large notes
            // remain exactly retrievable from the cited immutable observation.
            if(record.contains("properties")){
                json selected=json::object(),omitted=json::array();
                for(const auto& field:record["properties"].items()){
                    const auto type=field.value().value("type",std::string{});
                    if(type=="title")selected[field.key()]={{"id",field.value().value("id",std::string{})},{"type",type},{"text",rich(field.value().value("title",json::array()))}};
                    else if(type=="date" || type=="checkbox" || type=="status" || type=="select" || type=="relation")selected[field.key()]=field.value();
                    else {
                        std::string component;for(char c:field.key()){if(c=='~')component+="~0";else if(c=='/')component+="~1";else component+=c;}
                        const auto evidence=record.value("evidence_id",std::string{});
                        auto stored=json{{"name",field.key()},{"id",field.value().value("id",std::string{})},{"type",type},{"evidence_id",evidence},{"reason","Full value is stored; retrieve it if this property becomes relevant to an unresolved requirement."}};
                        auto location=propertyPaths.find(evidence+":"+record.value("id",std::string{}));
                        if(location!=propertyPaths.end())stored["path"]=location->second+"/"+component;
                        else {stored["path"]="/facts/data/results";stored["record_id"]=record.value("id",std::string{});}
                        omitted.push_back(std::move(stored));
                    }
                }
                record["properties"]=selected;if(!omitted.empty())record["stored_properties_not_in_projection"]=omitted;
            }
            tasks.push_back(record);
        }
        for(const auto& entry:records_.items())if(entry.value().value("native_todo",false) && !inScope(entry.key()) && !excluded(entry.value().value("parent_id",std::string{})))gaps.push_back({{"record_id",entry.key()},{"evidence_id",entry.value().value("evidence_id",std::string{})},{"reason","Observed to-do lacks a verified binding to the requested date; it cannot be silently included or excluded."}});
        for(const auto& entry:resources_.items()){
            const auto& node=entry.value();auto& view=resources[entry.key()];view.erase("body_pages");
            for(auto& query:view["queries"].items())query.value().erase("pages");
            if(excluded(entry.key()))continue;
            if(node.contains("last_error"))gaps.push_back({{"resource_id",entry.key()},{"phase","metadata"},{"error",node["last_error"]}});
            if(node.contains("body_error"))gaps.push_back({{"resource_id",entry.key()},{"phase","body"},{"error",node["body_error"]}});
            if(node.contains("body_pages") && node["body_pages"].contains("pagination_error"))gaps.push_back({{"resource_id",entry.key()},{"phase","body"},{"error",node["body_pages"]["pagination_error"]}});
            for(const auto& item:node.at("queries").items()){
                const auto& query=item.value();auto& projected=view["queries"][item.key()];projected.erase("pages");
                for(const auto* field:{"last_error","pagination_error","scope_error"})if(query.contains(field))gaps.push_back({{"resource_id",entry.key()},{"phase","query"},{"error",query[field]},{"evidence_ids",query["evidence_ids"]}});
                if(filterInScope(query["filter"]) && query.value("complete",false) && query.value("schema_validated",false) && query.value("record_ids",json::array()).empty())absences.push_back({{"source_id",entry.key()},{"date",date_},{"start_date",rangeMode()?rangeStart_:date_},{"end_date",rangeMode()?rangeEnd_:date_},{"filter",query["filter"]},{"evidence_ids",query["evidence_ids"]}});
            }
            if(node.value("kind",std::string{})=="data_source" && node.contains("schema_evidence_id")){
                unsigned dates=0;for(const auto& field:node.at("schema").items())dates+=field.value().value("type",std::string{})=="date";
                if(!date_.empty() && dates!=1 && node["queries"].empty() && !inScope(entry.key()))gaps.push_back({{"resource_id",entry.key()},{"reason",dates?"Several date fields need a grounded scope choice.":"No date property establishes membership of the requested day."}});
            }
        }
        if(date_.empty() && (datedQueryAttempted_ || explicitScope_))gaps.push_back({{"reason","Requested date scope has not been bound to successful observed clock evidence."}});
        if(!statuses)gaps.push_back({{"reason","Some task completion statuses require a schema-grounded completion interpretation."}});
        const auto next=frontier();bool complete=active() && !date_.empty() && gaps.empty() && next.empty();
        // No scoped query/tasks cannot prove absence merely because page text was
        // inspected. The model must establish a date binding or exclude it.
        if(complete && tasks.empty() && absences.empty()){complete=false;gaps.push_back({{"reason","No complete date-scoped record query or date-bound task observation establishes the requested briefing."}});}
        std::stable_sort(tasks.begin(),tasks.end(),[](const auto& a,const auto& b){return a.value("due_date",std::string{})<b.value("due_date",std::string{});});
        return {{"date",date_},{"period",period_},{"start_date",rangeMode()?rangeStart_:date_},{"end_date",rangeMode()?rangeEnd_:date_},{"source_id",scopeSource_},{"date_evidence_id",dateEvidence_},{"explicit_scope",explicitScope_},{"dated_query_attempted",datedQueryAttempted_},{"scope_required",datedQueryAttempted_ || explicitScope_},{"configured_sources",sources},{"resources",resources},{"tasks",tasks},{"scoped_absences",absences},{"completion_known",statuses},{"coverage_complete",complete},{"blockers",gaps},{"next_actions",next},{"absence_rule","An empty complete typed query proves no matches only for that exact source/filter. Unchecked sources, unread bodies and unknown statuses remain unresolved."}};
    }
    std::string briefing()const{
        const auto state=projection();std::string out=date_.empty()?"Notion task briefing: date scope is not established.":"Notion task briefing for "+(rangeMode()?rangeStart_+" through "+rangeEnd_:date_)+".";
        if(!scopeSource_.empty())out+=" Source: "+roots_.at(scopeSource_).value("name",roots_.at(scopeSource_).value("description",std::string{}))+".";
        unsigned count=0;
        for(const auto* status:{"completed","pending","unknown"}){std::string group;for(const auto& task:state["tasks"])if(task.value("completion",std::string{})==status){auto title=task.value("title",std::string{});const auto due=task.value("due_date",std::string{});group+="\n- "+(due.empty()?"":due+": ")+(title.empty()?std::string("Untitled observed record"):title)+" ["+task.value("evidence_id",std::string{})+"]";++count;}if(!group.empty())out+="\n"+std::string(status==std::string("unknown")?"Completion status unknown":status)+":"+group;}
        if(!count)out+="\nNo tasks for the requested period have been verified from the checked results. No global completion or absence claim is established.";
        for(const auto& absent:state["scoped_absences"])out+="\nNo matching records in source "+absent["source_id"].get<std::string>()+" for the verified date/filter ["+absent["evidence_ids"].back().get<std::string>()+"].";
        for(const auto& source:state["configured_sources"])if(!source["metadata_checked"].get<bool>() && !source["excluded"].get<bool>())out+="\nUnchecked configured source: "+source["description"].get<std::string>()+" ("+source["id"].get<std::string>()+").";
        if(!state["next_actions"].empty())out+="\nCoverage remains incomplete: "+std::to_string(state["next_actions"].size())+" source/schema/query/body checks remain.";
        for(const auto& blocker:state["blockers"])out+="\nUnresolved: "+blocker.dump();return out;
    }
};
