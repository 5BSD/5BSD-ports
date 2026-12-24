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
    // Create-time must fail closed for resource fields without enforcement.
    for (auto config : std::vector<json>{json::object(), {{"linux", nullptr}},
            {{"linux", {{"resources", nullptr}}}},
            {{"linux", {{"resources", json::object()}}}}})
        check(!ocijail::create_cpu_mask(config));
    auto create_config = [](json cpu, json memory = json::object()) {
        return json{{"linux", {{"resources", {{"cpu", cpu}, {"memory", memory}}}}}};
    };
    auto initial = ocijail::create_cpu_mask(create_config({{"cpus", "1"}, {"shares", 2},
                                                            {"quota", -1}, {"period", 100000}}));
    check(initial && CPU_COUNT(&*initial) == 1 && CPU_ISSET(1, &*initial));
    check(!ocijail::create_cpu_mask(create_config({{"mems", ""}})));
    check(!ocijail::create_cpu_mask(create_config({{"quota", -1}})));
    check(!ocijail::create_cpu_mask(create_config({{"period", 100000}})));
    for (auto config : std::vector<json>{{{"linux", 1}},
            {{"linux", {{"resources", true}}}},
            {{"linux", {{"resources", {{"cpu", nullptr}}}}}}, create_config(1),
            create_config({{"cpus", nullptr}}), create_config({{"cpus", "1-0"}}),
            create_config({{"cpus", "0,"}}),
            create_config({{"cpus", "0"}, {"shares", 1024}}),
            create_config({{"cpus", "0"}, {"quota", 50000}}),
            create_config({{"cpus", "0"}, {"period", 200000}}),
            create_config({{"shares", 1024}}), create_config({{"quota", 50000}}),
            create_config({{"period", 200000}}), create_config(json::object(), {{"limit", 1024}}),
            create_config(json::object(), {{"swap", 2048}}),
            json{{"linux", {{"resources", {{"pids", {{"limit", 20}}}}}}}}}) {
        bool rejected = false;
        try { ocijail::create_cpu_mask(config); } catch (const std::exception&) { rejected = true; }
        check(rejected);
    }
    std::cout << "PASS " << count << " resource validation cases (no jail syscalls)\n";
}
