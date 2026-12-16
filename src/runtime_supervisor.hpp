#pragma once
#include "runtime_outcome.hpp"
#include "narration.hpp"
#include <iosfwd>
class Branch3Runtime;
enum class SupervisorAction { NEW_REQUEST, RESET, RETRY, CONTINUE, ANSWER, QUIT, INVALID };
class RuntimeSupervisor {
public:
    explicit RuntimeSupervisor(Branch3Runtime& runtime,NarrationSink narration={}) : runtime_(runtime),narration_(std::move(narration)) {}
    const std::string& answer() const {return answer_;}
    const std::string& questionId() const {return questionId_;}
    const std::string& nextGoal() const {return nextGoal_;}
    bool running() const { return running_; }
    SupervisorAction control(char key);
    SupervisorAction readControl(std::istream& input, std::ostream& output, const TaskResult& result,
                                 const std::function<void()>& outcomeReported={});
    void handleOutcome(const TaskResult& result, std::ostream& output) const;
private:
    Branch3Runtime& runtime_;
    bool running_ = true;
    std::string answer_,questionId_,nextGoal_;
    NarrationSink narration_;
};
