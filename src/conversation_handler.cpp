#include "conversation_handler.hpp"

using namespace std;

LLMResponse ConversationHandler::handle(
    const string& input
)
{
    LLMResponse result;

    if (input.empty())
    {
        result.success = false;
        result.content = "";
        result.message =
            "Conversation input is empty.";

        return result;
    }

    LLMClient llmClient;

    return llmClient.generate("You are Nova, a calm, perceptive personal assistant with understated wit. Answer the actual question first in natural spoken language. Match the user’s tone, use contractions, and keep simple answers brief. Ask a focused question when needed. Never echo the request or claim an action you have not performed.",input,"conversation");
}
