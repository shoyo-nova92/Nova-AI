#pragma once

#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <functional>
#include <streambuf>
#include <string>

// The connector is a child of this Nova instance. Phone turns run on Nova's
// existing input thread, so they never race a local desktop action.
class TwringInput {
public:
    using Reply = std::function<std::string(const std::string&)>;
    ~TwringInput();
    bool start();
    void poll(const Reply& reply);
    bool enabled() const { return connector_ != nullptr; }

private:
    void disconnect();
    HANDLE pipe_ = INVALID_HANDLE_VALUE;
    HANDLE connector_ = nullptr;
    HANDLE job_ = nullptr;
    bool connected_ = false;
    std::string input_;
};

// Preserve the console's normal line editing while polling for phone turns
// from the main thread. Only one reader accesses the original stream.
class TwringConsoleInput : public std::streambuf {
public:
    explicit TwringConsoleInput(std::function<void()> poll) : poll_(std::move(poll)) {}
protected:
    int_type underflow() override;
private:
    std::function<void()> poll_;
    std::string line_;
};
