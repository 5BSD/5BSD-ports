#include "ocijail/process.h"
#include <stdexcept>
#include <iostream>
namespace ocijail { void malformed_config(std::string_view s) { throw std::runtime_error(std::string(s)); } }
int main() {
 using nlohmann::json;
 auto config = json::parse(R"({"cwd":"/","args":["/bin/true"]})");
 try { ocijail::process missing(config, std::nullopt, false, 0); }
 catch (...) { return 1; }
 config["user"] = {{"uid", 100}, {"gid", 200}, {"additionalGids", json::array({300})}};
 try { ocijail::process valid(config, std::nullopt, false, 0); }
 catch (...) { return 2; }
 config["user"] = nullptr;
 try { ocijail::process invalid(config, std::nullopt, false, 0); }
 catch (const std::runtime_error& e) { return std::string(e.what()) == "process.user must be an object" ? 0 : 3; }
 return 4;
}
