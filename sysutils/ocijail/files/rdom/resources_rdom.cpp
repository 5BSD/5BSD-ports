#include <sys/types.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <fcntl.h>
#include <unistd.h>
#include <algorithm>
#include <ctime>
#include <fstream>
#include <sstream>
#include <string_view>

#include "ocijail/resources_rdom.h"

namespace fs = std::filesystem;

using nlohmann::json;

namespace ocijail {

namespace {

class rdom_controller : public resource_controller {
   public:
    std::vector<std::string> unsupported(
        const resource_request& request) override;
    void prepare(runtime_state& state,
                 const resource_request& request,
                 jail::config& jconf) override;
    void update(runtime_state& state,
                jail& j,
                const resource_request& request) override;
    void release(runtime_state& state) override;
    void stopping(runtime_state& state, int signum) override;
    void stopped(runtime_state& state) override;
    void features(json& features) override;

   private:
    std::unique_ptr<resource_controller> rctl_{make_rctl_controller()};
    // The jail is bound to this, which has to stay open until it is created.
    std::optional<rdom::domain> domain_;
};

struct limits {
    uint64_t cpu_quota{RDOM_CPU_UNLIMITED};
    uint64_t cpu_period{0};
    uint64_t memory{RDOM_MEM_UNLIMITED};
};

}  // namespace

static bool is_limit(const std::optional<int64_t>& value) {
    return value && *value > 0;
}

// What is left for rctl
static resource_request without_rdom(resource_request request) {
    request.cpu_quota.reset();
    request.cpu_period.reset();
    request.memory_limit.reset();
    request.memory_swap.reset();
    return request;
}

static limits get_limits(const resource_request& request) {
    limits res;
    if (is_limit(request.cpu_quota)) {
        // From microseconds to nanoseconds. No machine has enough CPUs to use
        // more than the largest quota.
        res.cpu_quota = std::min<unsigned __int128>(
            static_cast<unsigned __int128>(*request.cpu_quota) * 1000,
            RDOM_CPU_QUOTA_MAX);
        if (__builtin_mul_overflow(
                request.cpu_period.value_or(default_cpu_period),
                1000,
                &res.cpu_period)) {
            res.cpu_period = UINT64_MAX;
        }
        if (res.cpu_quota < RDOM_CPU_QUOTA_MIN ||
            res.cpu_period < RDOM_CPU_PERIOD_MIN ||
            res.cpu_period > RDOM_CPU_PERIOD_MAX) {
            std::stringstream ss;
            ss << "resources: cpu.quota has to be at least "
               << RDOM_CPU_QUOTA_MIN / 1000 << " and cpu.period from "
               << RDOM_CPU_PERIOD_MIN / 1000 << " to "
               << RDOM_CPU_PERIOD_MAX / 1000 << " microseconds";
            throw std::runtime_error(ss.str());
        }
    }
    if (is_limit(request.memory_limit)) {
        res.memory = *request.memory_limit;
    }
    return res;
}

static bool has_swap() {
    int devices;
    size_t len = sizeof(devices);
    return ::sysctlbyname("vm.nswapdev", &devices, &len, nullptr, 0) == 0 &&
           devices > 0;
}

static void set_memory(const rdom::tree& tree,
                       const rdom::domain& d,
                       uint64_t limit) {
    for (;;) {
        try {
            tree.set_memory(d, limit);
            return;
        } catch (const std::system_error& e) {
            if (e.code().value() != EBUSY) {
                throw;
            }
        }
        // Either there is swap space or more memory in use than the limit.
        // The kernel also says this if a process only tries to get more, and
        // expects to be asked again then.
        auto st = tree.get_state(d);
        if (st.mem_limit == RDOM_MEM_UNLIMITED && has_swap()) {
            throw std::runtime_error(
                "there can't be memory limits on a system with swap space");
        }
        auto used = st.mem_committed + st.mem_reserved;
        if (used > limit) {
            throw std::runtime_error(
                "can't set the memory limit to " + std::to_string(limit) +
                " bytes, " + std::to_string(used) + " are in use");
        }
    }
}

static void set_limits(const rdom::tree& tree,
                       const rdom::domain& d,
                       const limits& limits) {
    auto st = tree.get_state(d);
    if (st.cpu_quota != limits.cpu_quota ||
        st.cpu_period != limits.cpu_period) {
        tree.set_cpu(d, limits.cpu_quota, limits.cpu_period);
    }
    if (st.mem_limit != limits.memory) {
        set_memory(tree, d, limits.memory);
    }
    st = tree.get_state(d);
    if (st.cpu_quota != limits.cpu_quota ||
        st.cpu_period != limits.cpu_period || st.mem_limit != limits.memory) {
        throw std::runtime_error(
            "the kernel has other limits than those which were set");
    }
}

static rdom::tree open_tree() {
    auto tree = rdom::tree::open();
    if (!tree) {
        throw std::runtime_error("there are no resource domains");
    }
    return std::move(*tree);
}

std::string rdom_database_key(const fs::path& state_db) {
    return rdom::make_key(fs::weakly_canonical(state_db).native());
}

// The domain of a state database is retired with everything below it. To add a
// container to it takes a shared lock until the container's domain exists, and
// to retire it an exclusive one. Returns nothing if there is no such directory
// (any more).
static unique_fd lock_database(const fs::path& state_db, int operation) {
    unique_fd fd{
        ::open(state_db.c_str(), O_RDONLY | O_DIRECTORY | O_CLOEXEC)};
    if (!fd && errno == ENOENT) {
        return fd;
    }
    while (!fd || ::flock(fd.get(), operation) < 0) {
        if (!fd || errno != EINTR) {
            throw std::system_error{errno,
                                    std::system_category(),
                                    "locking " + state_db.native()};
        }
    }
    return fd;
}

void retire_rdom_database(const rdom::tree& tree, const fs::path& state_db) {
    // Wait for it: if two containers are deleted at the same time, the last one
    // has to see that it is the last one.
    auto lock = lock_database(state_db, LOCK_EX);
    auto d = tree.open(tree.root(), rdom_database_key(state_db));
    if (d && tree.get_children(*d).empty()) {
        tree.retire(*d);
    }
}

std::optional<rdom_record> get_rdom_record(const json& state) {
    if (!state.contains("rdom")) {
        return std::nullopt;
    }
    const auto& entry = state["rdom"];
    rdom_record record{{}, entry.value("id", uint64_t{0})};
    if (entry.contains("keys")) {
        record.keys = entry["keys"];
    } else {
        std::stringstream ss{entry["key_path"].get<std::string>()};
        for (std::string key; std::getline(ss, key, '/');) {
            record.keys.push_back(key);
        }
    }
    return record;
}

static std::optional<rdom_record> get_rdom_record(const runtime_state& state) {
    return state.contains("rdom") ? get_rdom_record(json{{"rdom", state["rdom"]}})
                                  : std::nullopt;
}

// The parent jail doesn't have to be a container, and might not have a domain.
static std::vector<std::string> get_parent_keys(const runtime_state& state) {
    auto state_db = state.get_state_dir().parent_path();
    if (state.contains("parent_jail")) {
        // This can itself be the child of another one
        std::string name = state["parent_jail"];
        auto id = name.substr(name.rfind('.') + 1);
        for (const auto& candidate : {name, id}) {
            if (!runtime_state::is_valid_id(candidate)) {
                continue;
            }
            runtime_state parent{state_db, candidate};
            if (parent.exists()) {
                parent.load();
                if (auto record = get_rdom_record(parent)) {
                    return record->keys;
                }
            }
        }
    }
    return {rdom_database_key(state_db)};
}

static fs::path stop_file(const runtime_state& state) {
    return state.get_state_dir() / "stop_requested";
}

std::vector<std::string> rdom_controller::unsupported(
    const resource_request& request) {
    auto features = rdom::kernel_features();
    auto res = rctl_->unsupported(without_rdom(request));
    if (is_limit(request.cpu_quota) && !(features & RDOM_CAP_CPU_BANDWIDTH)) {
        res.push_back("cpu.quota");
    }
    bool has_memory = features & RDOM_CAP_MEMORY;
    if (is_limit(request.memory_limit) && !has_memory) {
        res.push_back("memory.limit");
    }
    // There can be a limit for memory only if there is no swap space, and then
    // it is a limit for the sum too.
    if (is_limit(request.memory_swap) &&
        !(has_memory && is_limit(request.memory_limit) &&
          *request.memory_limit <= *request.memory_swap)) {
        res.push_back("memory.swap");
    }
    return res;
}

void rdom_controller::prepare(runtime_state& state,
                              const resource_request& request,
                              jail::config& jconf) {
    auto new_limits = get_limits(request);
    rctl_->prepare(state, without_rdom(request), jconf);

    // A kill which was too late for the previous container with this name
    fs::remove(stop_file(state));

    auto tree = open_tree();
    auto keys = get_parent_keys(state);
    auto lock = lock_database(state.get_state_dir().parent_path(), LOCK_SH);
    auto parent = tree.open(keys);
    if (!parent) {
        if (keys.size() > 1) {
            throw std::runtime_error(
                "the resource domain of the parent jail does not exist");
        }
        parent = tree.create(tree.root(), keys[0]);
    }
    keys.push_back(rdom::make_key(state.get_id()));

    // From here on, release knows what to look for
    state["rdom"] = {{"keys", keys}};
    state.save();
    // Nobody else uses this name while we have the state, but there can be
    // the domain of a container whose state was lost
    if (auto old = tree.open(*parent, keys.back())) {
        if (tree.get_state(*old).prisons > 0) {
            throw std::runtime_error("the resource domain of " +
                                     state.get_id() + " is in use");
        }
        tree.retire(*old);
    }
    domain_ = tree.create(*parent, keys.back());
    state["rdom"]["id"] = domain_->id;
    state.save();
    set_limits(tree, *domain_, new_limits);
    jconf.set("rdom_fd", domain_->fd.get());
}

void rdom_controller::update(runtime_state& state,
                             jail& j,
                             const resource_request& request) {
    auto new_limits = get_limits(request);
    rctl_->update(state, j, without_rdom(request));

    std::optional<rdom::domain> d;
    auto tree = open_tree();
    if (auto record = get_rdom_record(state)) {
        d = tree.open(record->keys, record->id);
    }
    if (d) {
        set_limits(tree, *d, new_limits);
    } else if (new_limits.cpu_quota != RDOM_CPU_UNLIMITED ||
               new_limits.memory != RDOM_MEM_UNLIMITED) {
        throw std::runtime_error("container " + state.get_id() +
                                 " has no resource domain");
    }
}

void rdom_controller::release(runtime_state& state) {
    rctl_->release(state);
    if (auto record = get_rdom_record(state)) {
        auto tree = open_tree();
        if (auto d = tree.open(record->keys, record->id)) {
            tree.retire(*d);
        }
        retire_rdom_database(tree, state.get_state_dir().parent_path());
    }
}

// This is a file and not a part of the state, since kill doesn't have the lock.
void rdom_controller::stopping(runtime_state& state, int signum) {
    auto s = json{{"signal", signum}, {"time", ::time(nullptr)}}.dump();
    // The first one counts
    unique_fd fd{::open(stop_file(state).c_str(),
                        O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC,
                        0600)};
    if (!fd && errno != EEXIST && errno != ENOENT) {
        throw std::system_error{
            errno, std::system_category(), "recording the signal"};
    }
    if (fd && ::write(fd.get(), s.data(), s.size()) != ssize_t(s.size())) {
        throw std::system_error{
            errno, std::system_category(), "recording the signal"};
    }
}

static json get_stop_requested(const runtime_state& state) {
    if (state.contains("stop_requested")) {
        // From an older version
        return state["stop_requested"];
    }
    std::ifstream f{stop_file(state)};
    if (!f) {
        return nullptr;
    }
    // If it is not complete, there was a signal nevertheless
    auto res = json::parse(f, nullptr, false);
    return res.is_discarded() ? json::object() : res;
}

static json to_json(const rdom_state& st) {
    auto number = [](uint64_t value, uint64_t unlimited, uint64_t unit) {
        return value == unlimited ? json(-1) : json(value / unit);
    };
    return {
        {"key", rdom::get_key(st)},
        {"id", st.id},
        {"members", st.members},
        {"cpu",
         {{"quota_us", number(st.cpu_quota, RDOM_CPU_UNLIMITED, 1000)},
          {"period_us", st.cpu_period / 1000},
          {"usage_ns", st.cpu_usage_ns},
          {"nr_periods", st.cpu_nr_periods},
          {"nr_throttled", st.cpu_nr_throttled},
          {"throttled_ns", st.cpu_throttled_ns},
          {"overdraw_max_ns", st.cpu_overdraw_max_ns}}},
        {"memory",
         {{"limit", number(st.mem_limit, RDOM_MEM_UNLIMITED, 1)},
          {"committed", st.mem_committed},
          {"reserved", st.mem_reserved},
          {"failcnt", st.mem_failcnt},
          // Processes of this domain which got SIGBUS since there was no more
          // memory for them
          {"oomerr", st.mem_oomerr + st.mem_oomerr_foreign}}},
    };
}

json read_rdom(runtime_state& state) {
    json res{{"version", 1},
             {"id", state.get_id()},
             {"source", "gone"},
             {"cpu", nullptr},
             {"memory", nullptr},
             {"chain", json::array()},
             {"stop_requested", get_stop_requested(state)}};
    auto record = get_rdom_record(state);
    if (!record) {
        return res;
    }
    auto tree = open_tree();
    // The first one is not that of a container
    for (auto keys = record->keys; keys.size() > 1; keys.pop_back()) {
        auto d = tree.open(keys, keys == record->keys ? record->id : 0);
        if (!d) {
            break;
        }
        res["chain"].push_back(to_json(tree.get_state(*d)));
    }
    if (!res["chain"].empty()) {
        res["source"] = "live";
        res["cpu"] = res["chain"][0]["cpu"];
        res["memory"] = res["chain"][0]["memory"];
    }
    return res;
}

// Leave what happened to the container in the bundle, since the domain is gone
// after delete: "rdom-final.json" and, if a process of the container could not
// get memory, "oom", which is what conmon does on Linux.
void rdom_controller::stopped(runtime_state& state) {
    fs::path bundle{state["bundle"].get<std::string>()};
    auto path = bundle / "rdom-final.json";
    if (!state.contains("rdom") || !fs::is_directory(bundle) ||
        fs::exists(path)) {
        return;
    }
    auto final = read_rdom(state);
    bool out_of_memory =
        final["source"] == "live" && final["memory"]["oomerr"] > 0;
    final["memory_evidence"] = out_of_memory;
    final["decision_time"] = ::time(nullptr);

    if (out_of_memory) {
        unique_fd fd{::open((bundle / "oom").c_str(),
                            O_WRONLY | O_CREAT | O_CLOEXEC | O_NOFOLLOW,
                            0600)};
        if (!fd) {
            throw std::system_error{
                errno, std::system_category(), "creating oom"};
        }
    }
    // Complete or not at all, also if there is someone else doing the same
    auto temp = path.native() + ".XXXXXX";
    unique_fd fd{::mkostemp(temp.data(), O_CLOEXEC)};
    auto s = final.dump();
    if (!fd || ::write(fd.get(), s.data(), s.size()) != ssize_t(s.size()) ||
        ::rename(temp.c_str(), path.c_str()) < 0) {
        int error = errno;
        if (fd) {
            ::unlink(temp.c_str());
        }
        throw std::system_error{
            error, std::system_category(), "writing " + path.native()};
    }
}

// CRI-O looks for this, to find out which limits it can offer.
void rdom_controller::features(json& features) {
    auto kernel = rdom::kernel_features();
    auto enforce = json::array();
    if (kernel & RDOM_CAP_CPU_BANDWIDTH) {
        enforce.push_back("cpu.quota");
        if (kernel & RDOM_CAP_CPU_NESTED) {
            enforce.push_back("cpu.nested");
        }
    }
    if (kernel & RDOM_CAP_MEMORY) {
        enforce.push_back("memory.limit");
    }
    json res{
        {"version", 1},
        {"client", {"resources", "rdom-sweep", "readback", "stop_requested"}},
        {"enforce", enforce},
        {"ignored", {"process.oomScoreAdj"}},
        {"readback_version", 1},
        {"cpu",
         {{"quota_min_us", RDOM_CPU_QUOTA_MIN / 1000},
          {"period_min_us", RDOM_CPU_PERIOD_MIN / 1000},
          {"period_max_us", RDOM_CPU_PERIOD_MAX / 1000}}},
        {"kernel_features", kernel},
    };
    features["annotations"]["io.5bsd.resources.rdom"] = res.dump();
}

std::unique_ptr<resource_controller> make_rdom_controller() {
    if (!(rdom::kernel_features() &
          (RDOM_CAP_CPU_BANDWIDTH | RDOM_CAP_MEMORY)) ||
        !rdom::tree::open()) {
        return nullptr;
    }
    return std::make_unique<rdom_controller>();
}

}  // namespace ocijail
