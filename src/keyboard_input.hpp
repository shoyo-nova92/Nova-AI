#pragma once

#include "input_event.hpp"
#include <iosfwd>

class KeyboardInput
{
public:
    InputEvent waitForInput();
    InputEvent waitForInput(std::istream& input);
};