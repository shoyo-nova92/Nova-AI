#include "planner_evidence.hpp"
#include <iostream>
using nlohmann::json;
int main(){
 unsigned failures=0;auto check=[&](const char* name,bool okay){std::cout<<name<<": "<<(okay?"PASS":"FAIL")<<'\n';failures+=!okay;};
 json record={{"id","observation_1"},{"facts",{{"success",true},{"data",{{"has_more",true},{"next_cursor","next"},{"results",json::array()}}}}}};
 for(int i=0;i<100;++i)record["facts"]["data"]["results"].push_back({{"id",std::to_string(i)},{"properties",{{"Task",{{"title",json::array({json{{"plain_text","Task "+std::to_string(i)},{"annotations",{{"bold",false}}}}})}}},{"Due",{{"date",{{"start","2026-11-09"}}}}},{"Done",{{"checkbox",i==99}}}}},{"metadata",std::string(2000,'x')}});
 const auto original=record.dump();const auto shortRecord=json{{"success",true},{"tasks",json::array({"test"})}};
 check("small_evidence_unchanged",PlannerEvidence::preview(shortRecord)==shortRecord);
 auto preview=PlannerEvidence::preview(record,8000);
 check("large_evidence_bounded_and_explicit",preview.dump().size()<=8000 && preview.value("preview_truncated",false));
 check("retained_full_evidence_is_unchanged",record.dump()==original);
 check("preview_includes_semantic_properties",preview.dump().find("2026-11-09")!=std::string::npos && preview.dump().find("checkbox")!=std::string::npos);
 auto page=PlannerEvidence::slice(record,"/facts/data/results",98,1,8000);
 check("exact_array_page_preserves_all_values",page["value"][0]==record["facts"]["data"]["results"][98] && page["next_offset"]==99 && page["has_more"]==true);
 auto end=PlannerEvidence::slice(record,"/facts/data/results",99,20,8000);
 check("array_end_and_completed_checkbox_preserved",end["value"].size()==1 && end["has_more"]==false && end["value"][0]["properties"]["Done"]["checkbox"]==true);
 bool rejected=false;try{PlannerEvidence::slice(record,"/missing");}catch(const std::exception&){rejected=true;}check("invalid_pointer_is_reported",rejected);
 json unicode;std::string value;for(int i=0;i<5000;++i)value+="नमस्ते 😀";unicode={{"text",value}};
 auto clipped=PlannerEvidence::preview(unicode,2048);check("unicode_preview_stays_valid_and_bounded",clipped.dump().size()<=2048 && !json::parse(clipped.dump(),nullptr,false).is_discarded());
 json escaped={{"a/b~c",json::array({"exact"})}};check("json_pointer_escaping_resolves_original",PlannerEvidence::slice(escaped,"/a~1b~0c")["value"][0]=="exact");
 bool bounded=true;for(size_t budget:{256,512,1024,2048,4096,16000}){bounded &= PlannerEvidence::preview(record,budget).dump().size()<=budget;if(budget>=512)bounded &= PlannerEvidence::slice(record,"/facts/data/results",0,100,budget).dump().size()<=budget;}
 check("all_supported_budgets_remain_bounded",bounded);
 auto factsPreview=PlannerEvidence::preview(record["facts"],8000,"/facts");check("preview_paths_remain_relative_to_full_record",factsPreview["path"]=="/facts" && factsPreview.dump().find("/facts/data/results")!=std::string::npos);
 std::string restored;size_t offset=0;bool textBounded=true;do{auto part=PlannerEvidence::slice(unicode,"/text",offset,4096,1024);textBounded &= part.dump().size()<=1024 && part["returned_bytes"]==part["value"].get<std::string>().size();restored+=part["value"].get<std::string>();if(!part["has_more"])break;offset=part["next_offset"].get<size_t>();}while(true);
 check("utf8_text_pages_reassemble_exactly_and_fit_budget",textBounded && restored==value);
 json controlText={{"text",std::string(2000,'\n')}};auto controls=PlannerEvidence::slice(controlText,"/text",0,12000,512);check("json_escaped_text_budget_is_enforced",controls.dump().size()<=512 && controls["returned_bytes"].get<size_t>()>0);
 rejected=false;try{PlannerEvidence::slice(unicode,"/text",1,4096);}catch(const std::exception&){rejected=true;}check("continuation_byte_offsets_are_rejected",rejected);
 return failures?1:0;
}
