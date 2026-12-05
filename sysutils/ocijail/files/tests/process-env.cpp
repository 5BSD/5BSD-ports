#include "ocijail/main.h"
#define private public
#include "ocijail/process.h"
#undef private
#include <iostream>
#include <sys/wait.h>
#include <unistd.h>
namespace ocijail { void malformed_config(std::string_view s) { throw std::runtime_error(std::string(s)); } }
int main() {
    using nlohmann::json;
    int failures = 0;
    auto config = json::parse(R"({"cwd":"/","args":["/bin/true"]})");
    auto check = [&](json env, bool expected) {
        auto input = config; input["env"] = env;
        bool accepted = true;
        try { ocijail::process p(input, std::nullopt, false, 0); }
        catch (const std::runtime_error&) { accepted = false; }
        if (accepted != expected) { std::cerr << "unexpected acceptance: " << env << '\n'; ++failures; }
    };
    check(json::array({"PATH=/bin", "EMPTY=", "EQ=a=b"}), true);
    check(json::array({"=value", "DUP=one", "DUP=two"}), true);
    check(json::array(), true);
    check(json::array({"BROKEN"}), false);
    check(json::array({std::string("A=B\0C", 5)}), false);
    check(json::array({std::string("A\0=B", 4)}), false);
    check(json::array({""}), false);
    check(json::array({42}), false);
    check(nullptr, false);
    auto input = config; input["env"] = json::array({"PATH=/bin", "HOME="});
    ocijail::process p(input, std::nullopt, false, 0);
    if (!p.getenv("HOME") || *p.getenv("HOME") != "") ++failures;
    p.setenv("HOME", "/");
    if (!p.getenv("HOME") || *p.getenv("HOME") != "/") ++failures;
    input["env"] = json::array({"HOME=/chosen", "HOME=/second"});
    ocijail::process duplicate(input, std::nullopt, false, 0);
    if (!duplicate.getenv("HOME") || *duplicate.getenv("HOME") != "/chosen") ++failures;
    duplicate.setenv("HOME", "/changed");
    if (duplicate.env_.size() != 2 || duplicate.env_[0] != "HOME=/changed" ||
        duplicate.env_[1] != "HOME=/second") ++failures;
    input["env"] = json::array({"PATH=/bin"});
    ocijail::process absent(input, std::nullopt, false, 0);
    if (absent.getenv("HOME")) ++failures;
    absent.setenv("HOME", "/");
    if (!absent.getenv("HOME") || *absent.getenv("HOME") != "/") ++failures;
    pid_t child = fork();
    if (child == 0) {
        auto malformed = config; malformed["env"] = json::array({"BROKEN"});
        try { ocijail::process q(malformed, std::nullopt, false, 0); q.setenv("HOME", "/"); }
        catch (const std::runtime_error&) { _exit(0); }
        _exit(1);
    }
    int status = 0;
    if (child < 0 || waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status) != 0) {
        std::cerr << "malformed env caused abort or was accepted\n"; ++failures;
    }
    std::cout << "failures=" << failures << '\n';
    return failures ? 1 : 0;
}
