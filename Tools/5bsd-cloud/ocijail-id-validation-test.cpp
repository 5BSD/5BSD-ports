#include "ocijail/main.h"
#define private public
#include "ocijail/process.h"
#undef private
#include <iostream>
#include <stdexcept>
namespace ocijail { void malformed_config(std::string_view s) { throw std::runtime_error(std::string(s)); } }
int main() {
    using nlohmann::json;
    const char *ids[] = {"uid", "gid", "additionalGids"};
    const char *good[] = {"0", "1", "4294967295"};
    const char *bad[] = {"-1", "1.5", "4294967296", "18446744073709551615", "18446744073709551616", "-18446744073709551616", "1.0", "1e0", "true", "null", "\"12\""};
    int failed = 0;
    auto check = [&](const char* field, const char* value, bool expected) {
        std::string user = "{\"uid\":0,\"gid\":0}";
        auto root = json::parse("{\"cwd\":\"/\",\"args\":[\"/bin/true\"],\"user\":" + user + "}");
        auto v = json::parse(value);
        root["user"][field] = std::string(field) == "additionalGids" ? json::array({v}) : v;
        bool accepted = true;
        try {
            ocijail::process p(root, std::nullopt, false, 0);
            if (expected) {
                uint32_t want = v.get<uint32_t>();
                uint32_t actual = std::string(field) == "uid" ? p.uid_ :
                    std::string(field) == "gid" ? p.gid_ : p.gids_.back();
                if (want != actual) { std::cerr << field << " value changed\n"; ++failed; }
            }
        } catch (const std::runtime_error& e) {
            accepted = false;
            if (!expected && std::string(e.what()) != std::string("invalid process.user.") +
                (std::string(field) == "additionalGids" ? "additionalGids entry" : field)) {
                std::cerr << "unexpected error: " << e.what() << '\n'; ++failed;
            }
        }
        if (accepted != expected) { std::cerr << field << "=" << value << " accepted=" << accepted << " expected=" << expected << '\n'; ++failed; }
    };
    for (auto field : ids) {
        for (auto value : good) check(field, value, true);
        for (auto value : bad) check(field, value, false);
    }
    auto root = json::parse("{\"cwd\":\"/\",\"args\":[\"/bin/true\"]}");
    try { ocijail::process p(root, std::nullopt, false, 0); } catch (...) { ++failed; }
    for (auto field : {"uid", "gid"}) {
        auto missing = json::parse(R"({"cwd":"/","args":["/bin/true"],"user":{"uid":0,"gid":0}})");
        missing["user"].erase(field);
        try { ocijail::process p(missing, std::nullopt, false, 0); ++failed; }
        catch (const std::runtime_error& e) {
            if (std::string(e.what()) != std::string("invalid process.user.") + field) ++failed;
        }
    }
    std::cout << "failures=" << failed << '\n';
    return failed ? 1 : 0;
}
