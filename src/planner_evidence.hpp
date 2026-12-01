#pragma once
#include <nlohmann/json.hpp>
#include <algorithm>
#include <string>
#include <vector>

// Planner transport only: exact observations remain in the runtime's evidence
// store. Every elision identifies a JSON Pointer for explicit bounded retrieval.
namespace PlannerEvidence {
using nlohmann::json;
inline std::string component(std::string value){
    std::string out;for(char c:value){if(c=='~')out+="~0";else if(c=='/')out+="~1";else out+=c;}return out;
}
inline int priority(const std::string& key){
    for(const auto* name:{"success","message","id","operation","facts","data","page_content","results","properties","title","rich_text","text","plain_text","type","date","checkbox","checked","has_children","has_more","next_cursor","sources","data_sources","url"})if(key==name)return 0;
    for(const auto* name:{"icon","cover","created_by","last_edited_by","annotations","metadata"})if(key==name)return 2;
    return 1;
}
inline json bounded(const json& value,const std::string& path,size_t budget,unsigned depth=0){
    const auto serialized=value.dump();if(serialized.size()<=budget)return value;
    json result={{"preview_truncated",true},{"path",path},{"original_bytes",serialized.size()},{"original_type",value.type_name()}};
    if(depth<16 && budget>512 && (value.is_object() || value.is_array())){
        json partial=value.is_array()?json::array():json::object();
        std::vector<std::string> keys;if(value.is_object()){for(const auto& item:value.items())keys.push_back(item.key());std::stable_sort(keys.begin(),keys.end(),[](const auto& a,const auto& b){return priority(a)<priority(b);});}
        const auto count=std::min<size_t>(value.size(),value.is_array()?8:keys.size());
        for(size_t i=0;i<count;++i){
            const auto key=value.is_array()?std::to_string(i):keys[i];const auto& child=value.is_array()?value[i]:value.at(key);
            result["value"]=partial;const auto used=result.dump().size();if(used+256+key.size()>=budget)break;
            // Reserve room for other fields; arrays expose a sample, never a
            // falsely complete query result. Schema/property values retain names.
            const auto available=budget-used-key.size()-16;
            const auto allocation=std::max<size_t>(128,available/std::min<size_t>(count-i,4));
            auto next=bounded(child,path+"/"+component(key),allocation,depth+1);
            if(value.is_array())partial.push_back(std::move(next));else partial[key]=std::move(next);
            result["value"]=partial;if(result.dump().size()>budget){if(value.is_array())partial.erase(partial.size()-1);else partial.erase(key);break;}
        }
        result["value"]=std::move(partial);result["total_items"]=value.size();
    }else if(value.is_string() && budget>512){
        auto text=value.get<std::string>();size_t size=std::min(text.size(),budget/2);while(size && size<text.size() && (static_cast<unsigned char>(text[size])&0xc0)==0x80)--size;result["value"]=text.substr(0,size);
    }
    if(result.dump().size()>budget)result={{"preview_truncated",true},{"path",path}};
    if(result.dump().size()>budget)result={{"preview_truncated",true}};
    return result;
}
inline json preview(const json& value,size_t maximumBytes=16000,const std::string& basePath=""){
    if(maximumBytes<256)throw std::invalid_argument("Evidence preview budget must be at least 256 bytes");
    return bounded(value,basePath,maximumBytes);
}
inline json slice(const json& record,const std::string& path="",size_t offset=0,size_t limit=20,size_t maximumBytes=16000){
    if(maximumBytes<512)throw std::invalid_argument("Evidence retrieval budget must be at least 512 bytes");
    if(path.size()>maximumBytes/4)throw std::invalid_argument("Evidence retrieval path exceeds budget; select a parent or use a larger budget");
    const auto& value=record.at(json::json_pointer(path));
    if(value.is_string()){
        const auto& text=value.get_ref<const std::string&>();
        if(offset>text.size() || (offset<text.size() && (static_cast<unsigned char>(text[offset])&0xc0)==0x80))throw std::out_of_range("Text offset must identify a UTF-8 character boundary");
        limit=std::clamp<size_t>(limit,1,12000);
        json output={{"path",path},{"offset",offset},{"offset_unit","utf8_bytes"},{"returned_bytes",0},{"total_bytes",text.size()},{"has_more",offset<text.size()},{"next_offset",offset<text.size()?json(offset):json(nullptr)},{"value",""}};
        size_t low=0,high=std::min(limit,text.size()-offset),best=0;
        // JSON escaping can expand a text byte to six bytes. Find the largest
        // complete UTF-8 prefix whose serialized envelope fits the budget.
        while(low<high){
            const auto mid=low+(high-low+1)/2;auto count=mid;
            while(count && offset+count<text.size() && (static_cast<unsigned char>(text[offset+count])&0xc0)==0x80)--count;
            const auto next=offset+count;output["value"]=text.substr(offset,count);output["returned_bytes"]=count;output["has_more"]=next<text.size();output["next_offset"]=next<text.size()?json(next):json(nullptr);
            if(output.dump().size()<=maximumBytes){low=mid;best=count;}else high=mid-1;
        }
        if(!best && offset<text.size())throw std::invalid_argument("Text limit or evidence budget cannot fit the next UTF-8 character; request at least four bytes");
        const auto next=offset+best;output["value"]=text.substr(offset,best);output["returned_bytes"]=best;output["has_more"]=next<text.size();output["next_offset"]=next<text.size()?json(next):json(nullptr);return output;
    }
    limit=std::clamp<size_t>(limit,1,100);
    if(!value.is_array())return {{"path",path},{"value",bounded(value,path,maximumBytes-path.size()-64)}};
    if(offset>value.size())throw std::out_of_range("Evidence offset exceeds array length");
    json page=json::array();size_t next=offset;
    for(;next<value.size() && next-offset<limit;++next){
        const auto used=page.dump().size();const auto overhead=path.size()+256;const auto available=maximumBytes>used+overhead?maximumBytes-used-overhead:0;
        if(available<256)break;
        const auto& child=value[next];auto item=bounded(child,path+"/"+std::to_string(next),available);
        if(!page.empty() && item.contains("preview_truncated"))break;
        page.push_back(std::move(item));
    }
    return {{"path",path},{"offset",offset},{"returned",page.size()},{"total",value.size()},{"has_more",next<value.size()},{"next_offset",next<value.size()?json(next):json(nullptr)},{"value",page}};
}
}
