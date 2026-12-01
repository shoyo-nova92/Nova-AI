#include "connected_services.hpp"
#include <iostream>
int main(){
    try{
        nlohmann::json request;std::cin>>request;
        const auto name=request.at("operation").get<std::string>();nlohmann::json result;
        if(name=="clock.now")result=ConnectedServices::clock();
        else if(name=="connection.sources")result=ConnectedServices::sources();
        else if(name=="voice.call")result=ConnectedServices::call(request.value("content",std::string{}),request.value("request_id",std::string{}),request.value("confirmation",std::string{}));
        else result=ConnectedServices::notion(name,request.at("target"),request.value("query",std::string{}),request.value("offset",std::string{}),request.value("content",std::string{}));
        std::cout<<result.dump()<<'\n';return 0;
    }catch(const std::exception& error){std::cout<<nlohmann::json{{"success",false},{"category","invalid_input"},{"message",error.what()}}.dump()<<'\n';return 0;}
}
