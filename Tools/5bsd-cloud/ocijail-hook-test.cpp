#include <cassert>
#include <filesystem>
#include <fstream>
#include <iostream>
#include "ocijail/hook.h"
#include "ocijail/hook_exec.h"
using namespace ocijail;
using nlohmann::json;
namespace fs = std::filesystem;
static pid_t badfork() {
    errno = EAGAIN;
    return -1;
}
static pid_t captured_child = -1;
static pid_t capture_fork() {
    pid_t pid = ::fork();
    if (pid > 0)
        captured_child = pid;
    return pid;
}
// Establish blocked-input coverage without waiting for child userspace.
static void check_payload_exceeds_socket_capacity(const std::string& payload) {
    int sockets[2];
    assert(socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, sockets) == 0);
    size_t sent = 0;
    bool blocked = false;
    while (sent < payload.size()) {
        ssize_t n = send(sockets[0], payload.data() + sent,
                         payload.size() - sent, MSG_DONTWAIT | MSG_NOSIGNAL);
        if (n < 0) {
            if (errno == EINTR)
                continue;
            assert(errno == EAGAIN || errno == EWOULDBLOCK);
            blocked = true;
            break;
        }
        assert(n > 0);
        sent += static_cast<size_t>(n);
    }
    close(sockets[0]);
    close(sockets[1]);
    assert(blocked && sent < payload.size());
}
static int fds() {
    int n = 0;
    for (int i = 0; i < 512; i++)
        if (fcntl(i, F_GETFD) >= 0)
            n++;
    return n;
}
int main(int argc, char** argv) {
    if (argc > 1 && std::string(argv[1]) == "--fixture") {
        std::string mode = argv[2];
        if (mode == "hang") {
            // Test-only orphan safety if the executor itself regresses.
            // The test asserts timeout cleanup, never this elapsed bound.
            alarm(15);
            for (;;)
                pause();
        }
        std::ofstream out(argv[3]);
        if (mode == "exit9")
            return 9;
        if (mode == "signal") {
            raise(SIGTERM);
            return 20;
        }
        if (mode == "close") {
            close(0);
            return 0;
        }
        std::string input;
        char buf[8192];
        ssize_t n;
        while ((n = read(0, buf, sizeof(buf))) != 0) {
            if (n < 0) {
                if (errno == EINTR)
                    continue;
                return 20;
            }
            input.append(buf, n);
        }
        json result = {
            {"argv0", argv[0]},
            {"input", input},
            {"env", getenv("HOOK_TEST") ? getenv("HOOK_TEST") : "absent"}};
        out << result;
        return 0;
    }
    assert(argc == 2);
    fs::path root = argv[1];
    auto self = fs::canonical(argv[0]).string();
    main_app app;
    runtime_state state;
    state.value = {{"id", "container"}};
    auto config = [&](std::string mode, std::string file) {
        return json{
            {"path", self},
            {"args",
             {"custom-zero", "--fixture", mode, (root / file).string()}},
            {"env", {"HOOK_TEST=exact"}}};
    };
    {
        auto c = config("echo", "echo");
        assert(hook(c).run(app, state) == 0);
        json output;
        std::ifstream(root / "echo") >> output;
        assert(output["argv0"] == "custom-zero" && output["env"] == "exact");
        assert(json::parse(output["input"].get<std::string>()) == state.value);
    }
    for (auto c : std::vector<json>{
             {{"path", "relative"}},
             {{"path", 42}},
             {{"path", "/usr/bin/true"}, {"timeout", 0}},
             {{"path", "/usr/bin/true"}, {"timeout", -1}},
             {{"path", "/usr/bin/true"}, {"timeout", 1.5}},
             {{"path", "/usr/bin/true"}, {"timeout", true}},
             {{"path", "/usr/bin/true"}, {"args", {std::string("a\0b", 3)}}}}) {
        try {
            hook x(c);
            assert(false);
        } catch (const std::runtime_error&) {
        }
    }
    {
        json c = {{"path", "/usr/bin/true"}};
        assert(hook(c).run(app, state) == 0);
    }
    {
        auto c = config("echo", "emptyenv");
        c["env"] = json::array();
        assert(hook(c).run(app, state) == 0);
        json out;
        std::ifstream(root / "emptyenv") >> out;
        assert(out["env"] == "absent");
    }
    {
        auto c = config("signal", "signaled");
        assert(hook(c).run(app, state) == 128 + SIGTERM);
    }
    {
        struct sigaction ignored{}, old{}, current{};
        ignored.sa_handler = SIG_IGN;
        sigemptyset(&ignored.sa_mask);
        assert(sigaction(SIGCHLD, &ignored, &old) == 0);
        json c = {{"path", "/usr/bin/true"}};
        assert(hook(c).run(app, state) == 0);
        assert(sigaction(SIGCHLD, nullptr, &current) == 0);
        assert(current.sa_handler == SIG_IGN);
        assert(sigaction(SIGCHLD, &old, nullptr) == 0);
    }
    for (auto phase :
         {"prestart", "createRuntime", "createContainer", "startContainer"}) {
        fs::remove(root / "later");
        json hooks = {
            {phase, {config("exit9", "failed"), config("echo", "later")}}};
        try {
            hook::run_hooks(app, hooks, phase, state);
            assert(false);
        } catch (const std::runtime_error& e) {
            assert(std::string(e.what()).find("status 9") != std::string::npos);
        }
        assert(!fs::exists(root / "later"));
    }
    for (auto phase : {"poststart", "poststop"}) {
        fs::remove(root / "later");
        json hooks = {
            {phase, {config("exit9", "failed"), config("echo", "later")}}};
        hook::run_hooks(app, hooks, phase, state);
        assert(fs::exists(root / "later"));
        assert(app.output.str().find("warning:") != std::string::npos);
    }
    {
        auto c = config("close", "closed");
        state.value = {{"large", std::string(4 * 1024 * 1024, 'x')}};
        assert(hook(c).run(app, state) == 0);
    }
    const std::string large_input(4 * 1024 * 1024, 'x');
    check_payload_exceeds_socket_capacity(large_input);
    for (bool large : {false, true}) {
        std::vector<char*> args{const_cast<char*>("custom-zero"),
                                const_cast<char*>("--fixture"),
                                const_cast<char*>("hang"), nullptr};
        char* env[] = {nullptr};
        captured_child = -1;
        try {
            hook_detail::execute(self, args, env,
                                 large ? large_input : "small", 1,
                                 capture_fork);
            assert(false);
        } catch (const std::runtime_error& e) {
            assert(std::string(e.what()).find("timeout") != std::string::npos);
        }
        // This identity comes from the parent's fork return, even if the
        // child never reached exec or wrote any userspace fixture marker.
        assert(captured_child > 0);
        int status;
        assert(waitpid(captured_child, &status, WNOHANG) == -1 &&
               errno == ECHILD);
    }
    {
        int before = fds();
        std::vector<char*> args{const_cast<char*>("true"), nullptr};
        char* env[] = {nullptr};
        try {
            hook_detail::execute("/usr/bin/true", args, env, "", 1, badfork);
            assert(false);
        } catch (const std::system_error& e) {
            assert(e.code().value() == EAGAIN);
        }
        assert(fds() == before);
    }
    {
        json c = {{"path", "/nonexistent-hook"}};
        assert(hook(c).run(app, state) == 127);
    }
    std::cout << "hook validation/argv/env/state/phase/stdin/timeout/fork/exec "
                 "cases PASS\n";
}
