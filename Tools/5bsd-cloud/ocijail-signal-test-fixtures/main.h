#pragma once
#include <filesystem>
#include <optional>
#include <string>
#include "nlohmann/json.hpp"
namespace ocijail {
extern nlohmann::json saved;
struct state_stub { struct lock_stub {int fd_=-1;}; lock_stub lock(){return{};} void load(){} auto& operator[](const char* k){return saved[k];} };
struct cli_stub {template<class...T> cli_stub* add_subcommand(T&&...){return this;} template<class...T> cli_stub* add_option(T&&...){return this;} template<class...T> cli_stub* add_flag(T&&...){return this;} cli_stub* required(){return this;} void excludes(cli_stub*){} template<class T> void final_callback(T){} };
struct main_app:cli_stub {state_stub get_runtime_state(const std::string&){return{};}};
}
