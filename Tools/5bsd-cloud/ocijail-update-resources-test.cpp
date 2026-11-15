#include "ocijail/update_resources.h"
#include <iostream>
#include <vector>

int main() {
    using nlohmann::json;
    using ocijail::update_cpu_mask;
    unsigned count = 0;
    auto check = [&](bool ok) {
        ++count;
        if (!ok) throw std::runtime_error("case " + std::to_string(count) + " failed");
    };
    for (auto cpus : {"0", "0-1", "1,0", "0,0-1,1", "0000-0001"}) {
        auto mask = update_cpu_mask(json{{"cpu", {{"cpus", cpus}, {"mems", ""}}}, {"memory", json::object()}});
        check(mask && CPU_ISSET(0, &*mask) && CPU_COUNT(&*mask) == (std::string(cpus) == "0" ? 1 : 2));
    }
    for (auto resources : std::vector<json>{json::object(), {{"cpu", json::object()}},
            {{"cpu", {{"cpus", ""}}}, {"memory", json::object()}}})
        check(!update_cpu_mask(resources));
    std::vector<json> invalid = {nullptr, 1, true, json::array(),
        {{"memory", {{"limit", 4096}}}}, {{"memory", nullptr}},
        {{"cpu", {{"shares", 2}}}}, {{"cpu", {{"quota", -1}}}},
        {{"cpu", {{"period", 100000}}}}, {{"cpu", {{"mems", "0"}}}},
        {{"cpu", {{"cpus", 0}}}}, {{"cpu", nullptr}},
        {{"pids", {{"limit", 20}}}}, {{"unified", json::object()}},
        {{"cpu", {{"cpus", "0"}}}, {"memory", {{"limit", 1}}}}};
    for (auto cpus : {"-1", "+1", " 0", "0 ", "0,", ",0", "0,,1", "1-0", "0-", "0-1-2",
                     "0x1", "0\n", "999999999999999999999999999999999999999", "0/1"})
        invalid.push_back({{"cpu", {{"cpus", cpus}}}});
    invalid.push_back({{"cpu", {{"cpus", std::to_string(CPU_SETSIZE)}}}});
    for (const auto& resources : invalid) {
        bool rejected = false;
        try { update_cpu_mask(resources); } catch (const std::exception&) { rejected = true; }
        check(rejected);
    }
    auto largest = update_cpu_mask(json{{"cpu", {{"cpus", std::to_string(CPU_SETSIZE - 1)}}}});
    check(largest && CPU_COUNT(&*largest) == 1 && CPU_ISSET(CPU_SETSIZE - 1, &*largest));
    std::cout << "PASS " << count << " resource validation cases (no jail syscalls)\n";
}
