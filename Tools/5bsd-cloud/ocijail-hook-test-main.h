#pragma once
#include <sstream>
#include <optional>
#include <vector>
#include <string>
#include <stdexcept>
#include "nlohmann/json.hpp"
namespace ocijail {
inline void malformed_config(const std::string& text){throw std::runtime_error(text);}
class main_app { public: std::ostringstream output; auto& log(){return output;} };
struct runtime_state { nlohmann::json value; auto report() const {return value;} };
}
