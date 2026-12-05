#include "ocijail/main.h"
#include "ocijail/process.h"
#include <iostream>
namespace ocijail { void malformed_config(std::string_view s) { throw std::runtime_error(std::string(s)); } }
int main() {
    using nlohmann::json;
    auto base = json::parse(R"({"cwd":"/","args":["/bin/true"]})");
    int failures = 0;
    auto check = [&](const json& value, bool expected) {
        bool accepted = true;
        try { ocijail::process p(value, std::nullopt, false, 0); }
        catch (const std::exception&) { accepted = false; }
        if (accepted != expected) { std::cerr << "wrong acceptance: " << value << '\n'; ++failures; }
    };
    check(base, true);
    auto input = base; input["args"] = json::array({"/bin/echo", ""}); check(input, true);
    input = base; input["args"] = json::array({""}); check(input, false);
    input = base; input["args"] = json::array({std::string("/bin/true\0bad", 13)}); check(input, false);
    input = base; input["args"] = json::array({"/bin/echo", std::string("ok\0bad", 6)}); check(input, false);
    input = base; input["cwd"] = std::string("/tmp\0other", 10); check(input, false);
    std::cout << "failures=" << failures << '\n';
    return failures != 0;
}
