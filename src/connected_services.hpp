#pragma once
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <algorithm>
#include <vector>
#include <cstdlib>
#include <stdexcept>
// Read-only Notion observations. No task
// title, status name, weekday, date phrase, contact alias or page layout rules.
#include <curl/curl.h>
#include <nlohmann/json.hpp>
#include <filesystem>
#include <fstream>
#include <regex>
#include <sstream>
#include <iomanip>
#include <ctime>
#include "runtime_control.hpp"
#include "utf8_text.hpp"
namespace ConnectedServices {
using nlohmann::json;
inline std::string env(const char* name,std::string fallback={}){const auto* value=std::getenv(name);return value&&*value?value:fallback;}
inline json unavailable(const std::string& category,const std::string& message){return {{"success",false},{"category",category},{"message",message}};}
inline std::string notionId(std::string value){
    const auto query=value.find_first_of("?#");if(query!=std::string::npos)value.erase(query);
    std::smatch match;const std::regex pattern("([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|[0-9a-fA-F]{32})$");
    if(!std::regex_search(value,match,pattern))throw std::runtime_error("Use an observed Notion UUID or page URL, not an invented resource name.");
    std::string id=match[1];id.erase(std::remove(id.begin(),id.end(),'-'),id.end());std::transform(id.begin(),id.end(),id.begin(),[](unsigned char c){return std::tolower(c);});return id;
}
inline size_t receive(void* data,size_t size,size_t count,void* output){auto& text=*static_cast<std::string*>(output);const auto bytes=size*count;if(text.size()+bytes>8*1024*1024)return 0;text.append(static_cast<char*>(data),bytes);return bytes;}
inline std::string escape(CURL* curl,const std::string& text){char* value=curl_easy_escape(curl,text.data(),static_cast<int>(text.size()));if(!value)throw std::runtime_error("Cannot encode service request");std::string result(value);curl_free(value);return result;}
inline json http(const std::string& url,const std::string& method,const std::string& body,const std::vector<std::string>& headers){
    auto* curl=curl_easy_init();if(!curl)return unavailable("transport","HTTP initialization unavailable");
    curl_slist* list=nullptr;for(const auto& item:headers)list=curl_slist_append(list,item.c_str());std::string response;
    curl_easy_setopt(curl,CURLOPT_URL,url.c_str());curl_easy_setopt(curl,CURLOPT_HTTPHEADER,list);curl_easy_setopt(curl,CURLOPT_WRITEFUNCTION,receive);curl_easy_setopt(curl,CURLOPT_WRITEDATA,&response);curl_easy_setopt(curl,CURLOPT_CONNECTTIMEOUT,8L);curl_easy_setopt(curl,CURLOPT_TIMEOUT,30L);
    // Never follow a redirect carrying credentials to another host.
    curl_easy_setopt(curl,CURLOPT_FOLLOWLOCATION,0L);curl_easy_setopt(curl,CURLOPT_NOPROGRESS,0L);
    curl_easy_setopt(curl,CURLOPT_XFERINFOFUNCTION,+[](void*,curl_off_t,curl_off_t,curl_off_t,curl_off_t)->int{return RuntimeControl::isPauseRequested()?1:0;});
    if(method=="POST"){curl_easy_setopt(curl,CURLOPT_POST,1L);curl_easy_setopt(curl,CURLOPT_POSTFIELDS,body.c_str());curl_easy_setopt(curl,CURLOPT_POSTFIELDSIZE,static_cast<long>(body.size()));}
    const auto code=curl_easy_perform(curl);long status=0;curl_easy_getinfo(curl,CURLINFO_RESPONSE_CODE,&status);curl_slist_free_all(list);curl_easy_cleanup(curl);
    if(code!=CURLE_OK)return unavailable(code==CURLE_ABORTED_BY_CALLBACK?"cancelled":"transport","Service request did not return a confirmed result; do not blindly repeat a write.");
    auto parsed=json::parse(response,nullptr,false);
    if(status<200 || status>=300){auto failure=json{{"success",false},{"category",status==429?"rate_limit":status==401||status==403?"authentication":status==404?"not_found":"provider"},{"http_status",status},{"message","Service returned HTTP "+std::to_string(status)+"; check connection permissions or quota."}};if(parsed.is_object()){failure["provider_code"]=parsed.contains("code")?parsed["code"]:json();failure["provider_message"]=parsed.value("message",std::string{});}return failure;}
    if(parsed.is_discarded())return unavailable("invalid_response","Expected a JSON service response");
    return {{"success",true},{"http_status",status},{"data",parsed}};
}
inline std::string endpoint(const char* overrideName,const std::string& official){
    auto value=env(overrideName,official);
    // Overrides exist solely for repeatable local HTTP tests; never exfiltrate a
    // configured provider token to an arbitrary planner-selected host.
    if(value!=official && !std::regex_match(value,std::regex("http://127[.]0[.]0[.]1:[0-9]{1,5}(/[A-Za-z0-9_./-]*)?")))throw std::runtime_error("Service endpoint override must be a loopback test server without URL userinfo");
    while(value.ends_with('/'))value.pop_back();return value;
}
inline json sources(){
    const auto path=Utf8::toPath(env("NOVA_SOURCES_FILE","config/personal_sources.json"));std::ifstream input(path);
    if(!input)return unavailable("configuration","Configure personal sources in config/personal_sources.json or NOVA_SOURCES_FILE.");
    json value;input>>value;
    return {{"success",true},{"sources",value},{"notion_configured",!env("NOTION_API_KEY").empty()}};
}
inline json clock(){
    auto zone=env("NOVA_TIMEZONE");
    auto root=std::filesystem::current_path();
    while(!std::filesystem::exists(root/"python/personal_clock.py") && root!=root.parent_path())root=root.parent_path();
    if(!std::filesystem::exists(root/"python/personal_clock.py"))return unavailable("configuration","Cannot locate Nova's personal_clock.py helper.");
    if(zone.empty()){
        const auto configured=Utf8::toPath(env("NOVA_SOURCES_FILE",Utf8::path(root/"config/personal_sources.json")));
        std::ifstream file(configured);if(file){auto config=json::parse(file,nullptr,false);if(config.is_object())zone=config.value("timezone",std::string{});}
    }
    if(!std::regex_match(zone,std::regex("[A-Za-z][A-Za-z0-9_+/-]{0,100}")))return unavailable("configuration","Set an IANA timezone in config/personal_sources.json or NOVA_TIMEZONE; no host-local/UTC guess is made.");
    const auto executable=root/".venv-win/Scripts/python.exe",script=root/"python/personal_clock.py";
    const auto command="\"\""+Utf8::path(executable)+"\" -u \""+Utf8::path(script)+"\" --timezone "+zone+"\"";
    FILE* pipe=_popen(command.c_str(),"r");if(!pipe)return unavailable("configuration","Cannot start timezone clock helper");
    std::string output;char buffer[2048];while(fgets(buffer,sizeof(buffer),pipe))if(output.size()<65536)output+=buffer;const auto exit=_pclose(pipe);
    auto result=json::parse(output,nullptr,false);if(exit || !result.is_object())return unavailable("configuration","Timezone clock helper unavailable. Install tzdata in Nova's Python environment.");return result;
}
inline json notion(const std::string& operation,const std::string& target,const std::string& kind,const std::string& cursor,const std::string& content){
    const auto token=env("NOTION_API_KEY");if(token.empty())return unavailable("configuration","NOTION_API_KEY is missing. Connect/share the requested pages with a Notion integration.");
    const auto id=notionId(target),base=endpoint("NOVA_NOTION_ENDPOINT","https://api.notion.com/v1");
    const std::vector<std::string> headers={"Authorization: Bearer "+token,"Notion-Version: 2025-09-03","Content-Type: application/json"};
    const auto readResource=[&](const std::string& preferred){
        std::vector<std::string> kinds;if(preferred!="auto" && !preferred.empty())kinds.push_back(preferred);
        // An explicit data-source read is schema retrieval, not a resource-kind
        // guess. Falling back to a database/page here can silently turn metadata
        // into an alleged schema and trigger an unrelated historical row scan.
        if(preferred!="data_source")for(const auto* candidate:{"page","database","data_source","block"})if(std::find(kinds.begin(),kinds.end(),candidate)==kinds.end())kinds.push_back(candidate);
        json observed;
        for(const auto& resource:kinds){
            const auto route=resource=="page"?"pages":resource=="database"?"databases":resource=="data_source"?"data_sources":"blocks";
            observed=http(base+"/"+route+"/"+id,"GET","",headers);
            observed["source_id"]=id;
            if(observed.value("success",false)){
                if(resource=="data_source" && (!observed["data"].is_object() || !observed["data"].contains("properties") || !observed["data"]["properties"].is_object() || observed["data"].value("object",std::string("data_source"))!="data_source")){
                    observed["success"]=false;observed["category"]="invalid_response";observed["message"]="Data-source endpoint did not return a property schema; database metadata is not schema evidence.";return observed;
                }
                observed["resolved_kind"]=resource;observed["resource_phase"]=resource=="data_source"?"schema":"metadata";return observed;
            }
            const auto status=observed.value("http_status",0);if(status!=400 && status!=404)return observed;
        }return observed;
    };
    std::string url,method="GET",body;
    if(operation=="notion.read"){
        if(!kind.empty() && kind!="auto" && kind!="page" && kind!="database" && kind!="data_source" && kind!="block")throw std::runtime_error("Read kind must be auto, page, database, data_source or block");
        auto result=readResource(kind);
        if(result.value("success",false) && result.value("resolved_kind",std::string{})=="page"){
            // Page retrieval supplies properties, never the page body. Return the
            // first block page together so callers cannot mistake metadata for content.
            result["page_content"]=http(base+"/blocks/"+id+"/children?page_size=100","GET","",headers);
            result["content_guidance"]="page_content contains the first page of body blocks. Follow its data.next_cursor with notion.children when data.has_more is true. Fetch relevant nested blocks with has_children and child pages/databases before claiming their content was read. A failed page_content read is not an empty page.";
        }
        return result;
    }else if(operation=="notion.children"){
        url=base+"/blocks/"+id+"/children?page_size=100";
        if(!cursor.empty()){auto* encoder=curl_easy_init();url+="&start_cursor="+escape(encoder,cursor);curl_easy_cleanup(encoder);}
    }else if(operation=="notion.query"){
        url=base+"/data_sources/"+id+"/query";method="POST";auto query=content.empty()?json::object():json::parse(content);if(!query.is_object())throw std::runtime_error("Query content must be a JSON object");
        for(auto it=query.begin();it!=query.end();++it)if(it.key()!="filter" && it.key()!="sorts")throw std::runtime_error("Only observed-schema filter and sorts are accepted in query content");
        query["page_size"]=100;if(!cursor.empty())query["start_cursor"]=cursor;body=query.dump();
    }else throw std::runtime_error("Unknown Notion primitive");
    auto result=http(url,method,body,headers);result["source_id"]=id;
    if(operation=="notion.query" && result.value("http_status",0)==404){
        auto database=http(base+"/databases/"+id,"GET","",headers);
        if(database.value("success",false) && database["data"].contains("data_sources")){
            const auto& choices=database["data"]["data_sources"];
            if(choices.is_array() && choices.size()==1){
                const auto resolved=notionId(choices[0].at("id").get<std::string>());
                result=http(base+"/data_sources/"+resolved+"/query",method,body,headers);result["source_id"]=resolved;result["resolved_from_database"]=id;
            }else {result=unavailable("resource_selection_required","This database contains multiple data sources. Inspect their schemas and query each relevant source; do not choose an arbitrary first source.");result["database"]=database["data"];}
        }
    }
    if(operation=="notion.query"){result["resource_phase"]="records";result["requested_cursor"]=cursor;result["requested_filter"]=(content.empty()?json::object():json::parse(content)).value("filter",json::object());}
    if(result.value("success",false))result["interpretation_guidance"]="Preserve original dates, properties, status groups, checkbox values, table cells and has_children. Follow next_cursor while has_more. Traverse child pages/databases and inspect data source schemas. Deduplicate views by data source ID. Determine relevance, completed versus pending and recurrence semantically from observed content and user timezone; never assume title/property words encode completion.";
    return result;
}
}
