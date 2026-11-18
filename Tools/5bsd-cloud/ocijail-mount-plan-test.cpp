// Mount planning tests run without root, jails, or filesystem mounts.
// The implementation under test is supplied via the compiler include path.
#include "mount.cpp"

namespace ocijail {
main_app::main_app(const std::string& title) : CLI::App(title) {}
log_entry::~log_entry() = default;
}

using namespace ocijail;

static void check(bool value, const char* message) {
    if (!value) {
        throw std::runtime_error{message};
    }
}

struct fixture {
    fs::path path;
    fs::path root;
    fs::path source;
    main_app app{"mount plan test"};
    runtime_state state;
    static fs::path temporary() {
        char pattern[] = "/tmp/ocijail-mount-plan.XXXXXX";
        auto result = mkdtemp(pattern);
        if (!result) {
            throw std::system_error{errno, std::system_category()};
        }
        return result;
    }
    fixture() : path(temporary()), root(path / "root"),
                source(path / "source"), state(path / "state", "test") {
        fs::create_directories(root / "dev");
        fs::create_directory(path / "state");
        std::ofstream{source} << "source data";
    }
    ~fixture() { fs::remove_all(path); }
    json file(std::string destination = "/dev/termination-log") {
        return {{"destination", destination}, {"type", "bind"},
                {"source", source.string()},
                {"options", json::array({"ro", "rprivate", "bind", "nosuid"})}};
    }
    json devfs(std::string destination = "/dev") {
        return {{"destination", destination}, {"type", "devfs"},
                {"source", "devfs"}, {"options", json::array({"ruleset=4"})}};
    }
    void prepare(json& mounts) {
        prepare_devfs_file_mounts(app, state, root, mounts);
    }
};

int main() {
    int count = 0;
    auto test = [&](const char* name, auto body) {
        fixture f;
        body(f);
        std::cout << "PASS " << name << '\n';
        ++count;
    };
    try {
        test("ordinary mounts unchanged", [](auto& f) {
            auto mounts = json::array({f.file("/data/log")});
            auto before = mounts;
            f.prepare(mounts);
            check(mounts == before, "ordinary mount changed");
            check(!f.state.contains("devfs_file_links"), "unexpected link plan");
        });
        test("preserve source and every file mount option", [](auto& f) {
            auto original = f.file();
            auto mounts = json::array({f.devfs(), original});
            f.prepare(mounts);
            check(mounts.size() == 3, "missing backing mount");
            check(mounts[0]["options"] == json::array({"ro"}), "backing writable");
            check(mounts[1] == f.devfs(), "devfs changed");
            auto changed = mounts[2];
            changed["destination"] = original["destination"];
            check(changed == original, "file mount options changed");
            auto target = mounts[2]["destination"].template get<std::string>();
            check(f.state["devfs_file_links"][target] == "/dev/termination-log",
                  "lost original destination");
            auto backing = fs::path{mounts[0]["source"].template get<std::string>()};
            check(fs::is_regular_file(backing / "0"), "missing placeholder");
            check((fs::status(backing).permissions() & fs::perms::others_exec) !=
                      fs::perms::none, "non-root cannot traverse backing");
        });
        test("multiple files have distinct targets", [](auto& f) {
            auto mounts = json::array({f.devfs(), f.file(), f.file("/dev/another")});
            f.prepare(mounts);
            check(mounts[2]["destination"] != mounts[3]["destination"], "aliased files");
            check(f.state["devfs_file_links"].size() == 2, "missing file");
        });
        test("later nested tmpfs retains ordinary file mounts", [](auto& f) {
            auto mounts = json::array({f.devfs(),
                {{"type", "tmpfs"}, {"source", "tmpfs"}, {"destination", "/dev/shm"}},
                f.file("/dev/shm/log")});
            auto before = mounts;
            f.prepare(mounts);
            check(mounts == before, "tmpfs file rewritten");
        });
        test("later parent mount hides earlier devfs", [](auto& f) {
            auto mounts = json::array({f.devfs("/dev/nested"),
                {{"type", "tmpfs"}, {"source", "tmpfs"}, {"destination", "/dev"}},
                f.file("/dev/nested/log")});
            auto before = mounts;
            f.prepare(mounts);
            check(mounts == before, "hidden devfs selected");
        });
        test("devfs after a file mount does not rewrite it", [](auto& f) {
            auto mounts = json::array({f.file(), f.devfs()});
            auto before = mounts;
            f.prepare(mounts);
            check(mounts == before, "mount order ignored");
        });
        test("path prefix is not ancestry", [](auto& f) {
            auto mounts = json::array({f.devfs(), f.file("/devices/log")});
            auto before = mounts;
            f.prepare(mounts);
            check(mounts == before, "prefix confused with ancestor");
        });
        test("directory binds are unchanged", [](auto& f) {
            auto directory = f.file("/dev/data");
            directory["source"] = f.root.string();
            auto mounts = json::array({f.devfs(), directory});
            auto before = mounts;
            f.prepare(mounts);
            check(mounts == before, "directory bind rewritten");
        });
        test("parent symlinks resolve within container root", [](auto& f) {
            fs::create_symlink("/dev", f.root / "alias");
            auto mounts = json::array({f.devfs(), f.file("/alias/log")});
            f.prepare(mounts);
            check(mounts.size() == 3, "root-relative symlink not resolved");
        });
        test("image final symlink does not redirect devfs file", [](auto& f) {
            fs::create_symlink("/elsewhere", f.root / "dev/termination-log");
            auto mounts = json::array({f.devfs(), f.file()});
            f.prepare(mounts);
            check(mounts.size() == 3, "image final link redirected mount plan");
        });
        test("root overmount fails before allocation", [](auto& f) {
            auto mounts = json::array({f.devfs(), f.file(),
                {{"type", "tmpfs"}, {"source", "tmpfs"}, {"destination", "/"}}});
            bool rejected = false;
            try { f.prepare(mounts); } catch (const std::runtime_error&) { rejected = true; }
            check(rejected, "root overmount accepted");
            check(!fs::exists(f.path / "state/devfs-file-mounts"), "allocation leaked");
        });
        test("pre-existing backing path is not reused or deleted", [](auto& f) {
            auto backing = f.path / "state/devfs-file-mounts";
            fs::create_directory(backing);
            std::ofstream{backing / "sentinel"} << "keep";
            auto mounts = json::array({f.devfs(), f.file()});
            bool rejected = false;
            try { f.prepare(mounts); } catch (const std::runtime_error&) { rejected = true; }
            check(rejected, "backing path reused");
            check(fs::exists(backing / "sentinel"), "existing backing deleted");
        });
        test("actual non-devfs destination fails closed", [](auto& f) {
            auto mounts = json::array({f.devfs(), f.file()});
            f.prepare(mounts);
            bool rejected = false;
            try {
                create_devfs_file_link(f.app, f.state, f.root, mounts[2],
                    resolve_container_path(f.app, f.root, mounts[2]));
            } catch (const std::runtime_error&) { rejected = true; }
            check(rejected, "link created on wrong filesystem");
            check(!fs::exists(f.root / "dev/termination-log"), "unexpected link");
        });
        std::cout << count << " mount-planning tests passed (no mounts performed)\n";
    } catch (const std::exception& error) {
        std::cerr << "FAIL " << error.what() << '\n';
        return 1;
    }
}
