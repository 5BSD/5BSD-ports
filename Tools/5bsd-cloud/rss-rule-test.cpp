// Unit coverage for the runtime's untrusted annotation boundary. No syscalls.
#include "ocijail/resource.h"
#include <iostream>
#include <vector>

int main() {
    using nlohmann::json;
    using namespace ocijail;
    auto config = [](const json& value) {
        return json{{"annotations", {{"io.5bsd.resources.rss.max", value}}}};
    };
    if (!rss_limit(json::object()).empty()) return 1;
    for (const auto& value : std::vector<json>{"", "0", "-1", "+1", "1M", "1/jail", "1:deny=0",
             " 1", "1 ", "9223372036854775808", "18446744073709551616", 42, nullptr, true}) {
        bool rejected = false;
        try { rss_limit(config(value)); } catch (const std::exception&) { rejected = true; }
        if (!rejected) { std::cerr << "accepted invalid value " << value << '\n'; return 1; }
    }
    if (rss_limit(config("00067108864")) != "67108864") return 1;
    if (rss_limit(config("9223372036854775807")) != "9223372036854775807") return 1;
    if (rss_rule("parent.container-1", "67108864") !=
        "jail:parent.container-1:memoryuse:sigkill=67108864/jail") return 1;
    for (const auto& name : {"", "x:memoryuse", "x/jail", "x,y", "x y"}) {
        bool rejected = false;
        try { rss_rule(name, "64"); } catch (const std::exception&) { rejected = true; }
        if (!rejected) return 1;
    }
    std::cout << "RSS_RULE_VALIDATION_PASS\n";
}
