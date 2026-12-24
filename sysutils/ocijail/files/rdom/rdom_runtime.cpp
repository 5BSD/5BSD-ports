#include "ocijail/rdom_runtime.h"

#include <errno.h>
#include <fcntl.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <sys/types.h>
#include <unistd.h>

#include <fstream>
#include <system_error>

namespace fs = std::filesystem;

namespace ocijail::rdom {

namespace {

[[noreturn]] void throw_errno(int e, const char* what) {
    throw std::system_error(e, std::system_category(), what);
}

// A non-negative integer.  A literal in memory is signed, the same number
// parsed from a file is unsigned: both are the record's counters.
bool is_u64(const json& j) {
    return j.is_number_unsigned() ||
           (j.is_number_integer() && j.get<int64_t>() >= 0);
}

// Write data to dir/name by temporary file and rename: a reader never sees a
// partial file.  Not a power-loss durability promise, as state.json.
void write_file_atomic(const fs::path& dir, const char* name,
                       const std::string& data) {
    auto tmp = (dir / (std::string(".") + name + ".XXXXXX")).string();
    const int fd = ::mkostemp(tmp.data(), O_CLOEXEC);
    if (fd < 0) throw_errno(errno, "creating temporary readback");
    size_t off = 0;
    while (off < data.size()) {
        const auto n = ::write(fd, data.data() + off, data.size() - off);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) {
            const int e = n < 0 ? errno : EIO;
            ::close(fd);
            ::unlink(tmp.c_str());
            throw_errno(e, "writing readback");
        }
        off += static_cast<size_t>(n);
    }
    if (::fchmod(fd, 0600) < 0 || ::close(fd) < 0) {
        const int e = errno;
        ::unlink(tmp.c_str());
        throw_errno(e, "closing readback");
    }
    if (::rename(tmp.c_str(), (dir / name).c_str()) < 0) {
        const int e = errno;
        ::unlink(tmp.c_str());
        throw_errno(e, "publishing readback");
    }
}

// The marker file CRI-O tests for.  Existing is fine.
void create_marker(const fs::path& path) {
    const int fd = ::open(path.c_str(),
                          O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW,
                          0600);
    if (fd < 0) {
        if (errno == EEXIST) return;
        throw_errno(errno, "creating oom marker");
    }
    ::close(fd);
}

json signed_limit(uint64_t v, uint64_t unlimited) {
    return v == unlimited ? json(-1) : json(v);
}

}  // namespace

// ---- capability report -------------------------------------------------

std::optional<uint64_t> read_kernel_features() {
    uint64_t bits = 0;
    size_t len = sizeof(bits);
    if (::sysctlbyname("kern.rdom.features", &bits, &len, nullptr, 0) != 0 ||
        len != sizeof(bits))
        return std::nullopt;
    return bits;
}

resource_caps caps_for_features(std::optional<uint64_t> kernel_features) {
    resource_caps caps;
    // CPU bandwidth and nesting are independent capabilities; nested quota
    // requires both bits.  Memory is enabled only when the kernel advertises
    // RDOM_CAP_MEMORY, which the owner-controlled kernel flip keeps absent
    // until E4a guest qualification and the exact OOM counter are proven.
    caps.cpu_quota =
        kernel_features && (*kernel_features & RDOM_CAP_CPU_BANDWIDTH) != 0;
    caps.cpu_nested =
        caps.cpu_quota && (*kernel_features & RDOM_CAP_CPU_NESTED) != 0;
    caps.memory_limit =
        kernel_features && (*kernel_features & RDOM_CAP_MEMORY) != 0;
    return caps;
}

resource_caps current_caps() { return caps_for_features(read_kernel_features()); }

runtime_features current_features() { return features_for_kernel(read_kernel_features()); }

runtime_features features_for_kernel(std::optional<uint64_t> kernel_features) {
    runtime_features f;
    f.kernel_features = kernel_features;
    // The runtime lists what it applies on THIS kernel: a kernel without the
    // bit gets the E5-0 behaviour (nothing enforced, the limits rejected).
    const resource_caps caps = caps_for_features(f.kernel_features);
    if (caps.cpu_quota) f.enforce.push_back("cpu.quota");
    if (caps.cpu_nested) f.enforce.push_back("cpu.nested");
    if (caps.memory_limit) f.enforce.push_back("memory.limit");
    return f;
}

json features_json(const runtime_features& f) {
    json j = json::object();
    j["version"] = 1;
    j["client"] = f.client;
    j["enforce"] = f.enforce;
    j["ignored"] = f.ignored;
    j["readback_version"] = readback_version;
    j["kernel_features"] =
        f.kernel_features ? json(*f.kernel_features) : json(nullptr);
    return j;
}

uint64_t needed_bits(const std::vector<std::string>& enforce) {
    uint64_t need = 0;
    for (const auto& c : enforce) {
        if (c == "cpu.quota")
            need |= RDOM_CAP_CPU_BANDWIDTH;
        else if (c == "cpu.nested")
            need |= RDOM_CAP_CPU_BANDWIDTH | RDOM_CAP_CPU_NESTED;
        else if (c == "memory.limit")
            need |= RDOM_CAP_MEMORY;
        else
            need |= ~uint64_t{0};
    }
    return need;
}

std::vector<std::string> check_lines(const runtime_features& f, bool* ok) {
    auto join = [](const std::vector<std::string>& v) {
        std::string out;
        for (const auto& s : v) out += (out.empty() ? "" : ",") + s;
        return out.empty() ? std::string("none") : out;
    };
    const uint64_t need = needed_bits(f.enforce);
    *ok = need == 0 ||
          (f.kernel_features && (*f.kernel_features & need) == need);
    return {"kernel_features=" +
                (f.kernel_features ? std::to_string(*f.kernel_features)
                                   : std::string("none")),
            "needs=" + std::to_string(need),
            "enforce=" + join(f.enforce),
            "client=" + join(f.client),
            std::string("ok=") + (*ok ? "1" : "0")};
}

// ---- record ------------------------------------------------------------

bool has_record(const json& state) {
    return state.is_object() && state.contains("rdom") &&
           state["rdom"].is_object();
}

bool record_is_intent(const json& state) {
    return has_record(state) && state["rdom"].value("phase", "") == "intent";
}

bool state_has_jail(const json& state) {
    return state.is_object() && state.contains("jid") &&
           state["jid"].is_number_integer() && state["jid"].get<int64_t>() > 0;
}

json make_intent_record(const boot_id& boot, const std::string& key_path) {
    json r = json::object();
    r["version"] = 1;
    r["phase"] = "intent";
    r["boot"] = json::array({boot[0], boot[1]});
    r["key_path"] = key_path;
    return r;
}

void make_record_ready(json& record, uint64_t id) {
    record["phase"] = "ready";
    record["id"] = id;
}

// ---- stop_requested ---------------------------------------------------

bool stop_requested(const json& state) {
    return state.is_object() && state.contains("stop_requested") &&
           state["stop_requested"].is_object();
}

bool record_stop(json& state, int signum, int64_t now) {
    if (stop_requested(state)) return false;
    state["stop_requested"] = {{"signal", signum}, {"time", now}};
    return true;
}

std::string format_cpu_ranges(const std::vector<int>& cpus) {
    std::string out;
    for (size_t i = 0; i < cpus.size();) {
        size_t j = i;
        while (j + 1 < cpus.size() && cpus[j + 1] == cpus[j] + 1) j++;
        if (!out.empty()) out += ',';
        out += std::to_string(cpus[i]);
        if (j > i) out += "-" + std::to_string(cpus[j]);
        i = j + 1;
    }
    return out;
}

bool record_stop_if_delivered(json& state, int signum, bool container_running,
                              int kill_errno, int64_t now) {
    if (signum == 0 || !container_running || kill_errno != 0) return false;
    return record_stop(state, signum, now);
}

// ---- readback ---------------------------------------------------------

json build_readback(const std::string& id, const json& state,
                    const chain_t& chain, std::optional<std::string> cpus,
                    const char* source) {
    json r = json::object();
    r["version"] = readback_version;
    r["source"] = source;
    r["id"] = id;
    const bool present = has_record(state);
    json dom = {{"present", present}};
    if (present) {
        const auto& rec = state["rdom"];
        dom["phase"] = rec.value("phase", "");
        dom["key_path"] = rec.value("key_path", "");
        if (rec.contains("id")) dom["id"] = rec["id"];
        if (rec.contains("boot")) dom["boot"] = rec["boot"];
        dom["oom_rule"] = rec.value("oom_rule", "oomerr");
    }
    r["domain"] = dom;

    json cpu = {{"quota_us", nullptr},     {"period_us", nullptr},
                {"usage_ns", nullptr},     {"nr_periods", nullptr},
                {"nr_throttled", nullptr}, {"throttled_ns", nullptr},
                {"overdraw_max_ns", nullptr}, {"clamped", false}};
    json mem = {{"limit", nullptr},
                {"committed", nullptr},
                {"reserved", nullptr},
                {"failcnt", nullptr},
                {"chain", json::array()}};
    if (present && state["rdom"].value("clamped", false)) cpu["clamped"] = true;
    // The last requested period survives a quota clear (design 2.2).
    if (present && state["rdom"].contains("period_us"))
        cpu["period_remembered_us"] = state["rdom"]["period_us"];
    if (!chain.empty()) {
        const auto& own = chain.front().info;
        cpu["quota_us"] = own.cpu_quota == RDOM_CPU_UNLIMITED
                              ? json(-1)
                              : json(own.cpu_quota / 1000);
        cpu["period_us"] = own.cpu_period / 1000;
        cpu["usage_ns"] = own.cpu_usage_ns;
        cpu["nr_periods"] = own.cpu_nr_periods;
        cpu["nr_throttled"] = own.cpu_nr_throttled;
        cpu["throttled_ns"] = own.cpu_throttled_ns;
        cpu["overdraw_max_ns"] = own.cpu_overdraw_max_ns;
        mem["limit"] = signed_limit(own.mem_limit, RDOM_MEM_UNLIMITED);
        mem["committed"] = own.mem_committed;
        mem["reserved"] = own.mem_reserved;
        mem["failcnt"] = own.mem_failcnt;
    }
    for (const auto& e : chain) {
        // The baselines are the values recorded at this container's start.
        // "oomerr" is the decision value of option A, set for the own domain
        // only (the first entry); "oomerr_own" and "oomerr_foreign" are the two
        // kernel counters of every level, for a reader who wants to see why.
        mem["chain"].push_back(
            {{"key", e.info.key},
             {"id", e.info.id},
             {"members", e.info.members},
             {"failcnt", e.info.mem_failcnt},
             {"failcnt_baseline",
              e.failcnt_baseline ? json(*e.failcnt_baseline) : json(nullptr)},
             {"oomerr", e.oomerr ? json(*e.oomerr) : json(nullptr)},
             {"oomerr_own", e.info.mem_oomerr},
             {"oomerr_foreign", e.info.mem_oomerr_foreign},
             {"oomerr_baseline",
              e.oomerr_baseline ? json(*e.oomerr_baseline) : json(nullptr)}});
    }
    // E5-2: every level's CPU bandwidth, container first, and the level that
    // binds (the least quota/period rate on the chain; the innermost on a tie).
    // A quota at an outer level limits the container although the container's
    // own quota is larger, so the container's own number alone would mislead.
    json cpu_chain = json::array();
    const chain_entry* binding = nullptr;
    for (const auto& e : chain) {
        const bool finite = e.info.cpu_quota != RDOM_CPU_UNLIMITED;
        cpu_chain.push_back(
            {{"key", e.info.key},
             {"quota_us", finite ? json(e.info.cpu_quota / 1000) : json(-1)},
             {"period_us", e.info.cpu_period / 1000},
             {"usage_ns", e.info.cpu_usage_ns},
             {"nr_periods", e.info.cpu_nr_periods},
             {"nr_throttled", e.info.cpu_nr_throttled},
             {"throttled_ns", e.info.cpu_throttled_ns}});
        if (!finite || e.info.cpu_period == 0) continue;
        // quota/period < best quota/period, without division or overflow.
        if (binding == nullptr ||
            static_cast<unsigned __int128>(e.info.cpu_quota) * binding->info.cpu_period <
                static_cast<unsigned __int128>(binding->info.cpu_quota) * e.info.cpu_period)
            binding = &e;
    }
    cpu["chain"] = cpu_chain;
    cpu["effective"] =
        binding == nullptr
            ? json(nullptr)
            : json({{"key", binding->info.key},
                    {"quota_us", binding->info.cpu_quota / 1000},
                    {"period_us", binding->info.cpu_period / 1000}});
    r["cpu"] = cpu;
    r["memory"] = mem;
    r["cpus"] = cpus ? json(*cpus) : json(nullptr);
    r["stop_requested"] =
        stop_requested(state) ? state["stop_requested"] : json(nullptr);
    return r;
}

namespace {

// Fill the baselines of an entry from the record.  The container's own domain
// is fresh at create, so its failcnt baseline is 0 when none is stored; an
// ancestor with no stored baseline stays null (unknown, contributes nothing).
void apply_baseline(const json& record, chain_t* chain) {
    const json* base = record.contains("baseline") &&
                               record["baseline"].is_object()
                           ? &record["baseline"]
                           : nullptr;
    for (size_t i = 0; i < chain->size(); i++) {
        auto& e = (*chain)[i];
        if (base != nullptr && base->contains(e.info.key) &&
            (*base)[e.info.key].is_object()) {
            const auto& b = (*base)[e.info.key];
            if (b.contains("failcnt") && is_u64(b["failcnt"]))
                e.failcnt_baseline = b["failcnt"].get<uint64_t>();
            if (b.contains("oomerr") && is_u64(b["oomerr"]))
                e.oomerr_baseline = b["oomerr"].get<uint64_t>();
        } else if (i == 0) {
            e.failcnt_baseline = 0;
            e.oomerr_baseline = 0;
        }
    }
}

int read_path_chain(client& c, const std::vector<std::string>& parts,
                    uint64_t expected_last, chain_t* out) {
    out->clear();
    handle root;
    int e = c.open_root(&root);
    if (e != 0) return e;
    // parts[0] is the runtime root key; the chain is below it.
    std::vector<handle> hs;
    const handle* up = &root;
    chain_t rev;
    for (size_t i = 0; i < parts.size(); i++) {
        const bool last = i + 1 == parts.size();
        handle h;
        uint64_t id = 0;
        e = c.open_key(*up, parts[i], false, last ? expected_last : 0, &h, &id);
        if (e != 0) return e;
        if (i > 0) {  // not the runtime root
            chain_entry ce;
            e = c.info(h, &ce.info);
            if (e != 0) return e;
            rev.push_back(std::move(ce));
        }
        hs.push_back(std::move(h));
        up = &hs.back();
    }
    out->assign(rev.rbegin(), rev.rend());  // container first
    // The OOM evidence of option A (design 3.5) is the own domain's count of
    // BUS_OOMERR deliveries, read from the first entry only: an ancestor's count
    // is its own processes' (a sibling's SIGBUS at the pod limit raises the
    // sibling's domain, never this one).  Both kernel counters are this domain's
    // processes taking the signal, whether the refused page's object belonged to
    // a domain containing them or to another (a shared object at the pod limit),
    // so the evidence is their sum.
    if (!out->empty()) {
        const auto& own = out->front().info;
        const uint64_t sum = own.mem_oomerr + own.mem_oomerr_foreign;
        out->front().oomerr = sum < own.mem_oomerr ? UINT64_MAX : sum;
    }
    return 0;
}

}  // namespace

int read_chain(client& c, const json& record, chain_t* out) {
    if (!record.contains("key_path") || !record["key_path"].is_string())
        return EINVAL;
    std::vector<std::string> parts;
    if (!split_key_path(record["key_path"].get<std::string>(), &parts) ||
        parts.size() < 2 || parts[0] != runtime_root_key)
        return EINVAL;
    const uint64_t id = record.contains("id") && is_u64(record["id"])
                            ? record["id"].get<uint64_t>()
                            : 0;
    int e = read_path_chain(c, parts, id, out);
    if (e != 0) return e;
    apply_baseline(record, out);
    return 0;
}

int read_pod_chain(client& c, const std::string& pod_key, chain_t* out) {
    return read_path_chain(c, {runtime_root_key, pod_key}, 0, out);
}

// ---- OOM evidence -----------------------------------------------------

oom_rule rule_of(const json& record) {
    return record.is_object() && record.value("oom_rule", "oomerr") == "failcnt"
               ? oom_rule::failcnt
               : oom_rule::oomerr;
}

bool memory_evidence(const chain_t& chain, oom_rule rule) {
    if (chain.empty()) return false;
    if (rule == oom_rule::oomerr) {
        // Option A: the count of BUS_OOMERR deliveries to this container's own
        // domain since its start (read_path_chain sets it from the kernel's
        // mem_oomerr + mem_oomerr_foreign).  An entry without the count (a chain
        // built by hand, or none read) is "no evidence", never a guess.
        const auto& own = chain.front();
        return own.oomerr && own.oomerr_baseline &&
               *own.oomerr > *own.oomerr_baseline;
    }
    // Option B: a refusal at any domain on the chain since the start.
    for (const auto& e : chain)
        if (e.failcnt_baseline && e.info.mem_failcnt > *e.failcnt_baseline)
            return true;
    return false;
}

// ---- finalize ---------------------------------------------------------

bool finalize_first_stop(json& state, const std::string& id, const fs::path& bundle,
                         const chain_source& source, int64_t now) {
    if (!has_record(state)) return false;
    auto& rec = state["rdom"];
    if (rec.value("phase", "") != "ready") return false;
    if (rec.contains("final") && rec["final"].is_object() &&
        rec["final"].value("done", false))
        return false;

    chain_t chain;
    const int e = source(rec, &chain);
    bool live = true;
    if (e == ENOENT || e == ESTALE) {
        live = false;  // retired or never there: nothing to read, no evidence
        chain.clear();
    } else if (e != 0) {
        throw_errno(e, "reading rdom chain");
    }
    const bool evidence = live && memory_evidence(chain, rule_of(rec));
    json rb = build_readback(id, state, chain,
                             std::nullopt, "final");
    rb["live"] = live;
    rb["memory_evidence"] = evidence;
    rb["decision_time"] = now;
    write_file_atomic(bundle, "rdom-final.json", rb.dump());
    if (evidence) create_marker(bundle / "oom");
    rec["final"] = {{"done", true}, {"time", now}, {"memory_evidence", evidence}};
    return true;
}

// ---- state lock probe -------------------------------------------------

state_probe::state_probe(state_probe&& o) noexcept
    : kind_(o.kind_), fd_(o.fd_) {
    o.fd_ = -1;
}

state_probe& state_probe::operator=(state_probe&& o) noexcept {
    if (this != &o) {
        if (fd_ >= 0) ::close(fd_);
        kind_ = o.kind_;
        fd_ = o.fd_;
        o.fd_ = -1;
    }
    return *this;
}

state_probe::~state_probe() {
    if (fd_ >= 0) ::close(fd_);
}

state_probe state_probe::probe(const fs::path& state_db,
                               const std::string& id) {
    // Serialise with create's publication of the lock file the same way every
    // ocijail operation does (a short flock on the root-level file, never held
    // across a wait on a container lock).  Absent root: nothing was created.
    int init = ::open((state_db / ".ocijail-state.lock").c_str(),
                      O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    if (init < 0) {
        if (errno == ENOENT) return {kind::absent, -1};
        throw_errno(errno, "opening state initialization lock");
    }
    int r;
    do {
        r = ::flock(init, LOCK_EX);
    } while (r < 0 && errno == EINTR);
    if (r < 0) {
        const int e = errno;
        ::close(init);
        throw_errno(e, "locking state initialization");
    }
    // No O_CREAT: the sweep never creates what it is judging.
    int fd = ::open((state_db / id / "state.lock").c_str(),
                    O_RDWR | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    const int open_errno = errno;
    state_probe result{kind::absent, -1};
    if (fd >= 0) {
        struct stat st;
        if (::fstat(fd, &st) < 0 || !S_ISREG(st.st_mode)) {
            ::close(fd);
            ::close(init);
            throw_errno(EINVAL, "invalid state lock");
        }
        // Explicit LOCK_NB: lock() above is a blocking LOCK_EX, and a probe
        // that blocked behind a create would not be a probe.
        if (::flock(fd, LOCK_EX | LOCK_NB) == 0) {
            result = state_probe{kind::free, fd};
        } else if (errno == EWOULDBLOCK) {
            ::close(fd);
            result = state_probe{kind::busy, -1};
        } else {
            const int e = errno;
            ::close(fd);
            ::close(init);
            throw_errno(e, "probing state lock");
        }
    } else if (open_errno != ENOENT && open_errno != ENOTDIR) {
        ::close(init);
        throw_errno(open_errno, "opening state lock");
    }
    ::close(init);
    return result;
}

// ---- sweep ------------------------------------------------------------

namespace {

struct judged {
    bool orphan{false};
    std::string reason;  // why not, when not an orphan
};

// Rules 2 and 3 for the container whose id is `id`: the lock is free (or there
// is nothing to lock) and its state is absent or jail-less.  The probe is
// returned still holding the lock so the verdict stays true through the retire.
judged judge_owner(const fs::path& db, const std::string& id,
                   state_probe* held) {
    *held = state_probe::probe(db, id);
    if (held->result() == state_probe::kind::busy)
        return {false, "state lock held (create in progress or another operation)"};
    json st;
    std::error_code ec;
    const auto path = db / id / "state.json";
    if (fs::is_regular_file(path, ec)) {
        std::ifstream in(path);
        try {
            in >> st;
        } catch (const std::exception&) {
            // A state file that does not parse is not ours to judge.
            return {false, "state file unreadable"};
        }
        if (state_has_jail(st)) return {false, "container has a jail"};
        // A jail-less state (intent record, or create failed first): this is
        // exactly the crash orphan; the intent record does not protect the
        // domain once nobody holds the lock.
    }
    return {true, ""};
}

// Remove what the sweep may remove of a jail-less container's state: the two
// files it knows.  Anything else (mount points of a create that died after its
// mounts) stays for `ocijail delete`, which unmounts first.
void cleanup_state(const fs::path& db, const std::string& id) {
    const fs::path dir = db / id;
    std::error_code ec;
    if (!fs::is_directory(dir, ec)) return;
    fs::remove(dir / "state.json", ec);
    for (const auto& ent : fs::directory_iterator(dir, ec))
        if (ent.path().filename() != "state.lock") return;
    fs::remove(dir / "state.lock", ec);
    fs::remove(dir, ec);
}

}  // namespace

int sweep(client& c, const sweep_options& opts, sweep_report* report) {
    handle root;
    int e = c.open_root(&root);
    if (e != 0) return e;
    handle rt;
    uint64_t rt_id = 0;
    e = c.open_key(root, runtime_root_key, false, 0, &rt, &rt_id);
    if (e == ENOENT) {
        report->runtime_root_absent = true;
        return 0;
    }
    if (e != 0) return e;
    auto add = [&](std::string path, const char* action, std::string reason) {
        report->entries.push_back({std::move(path), action, std::move(reason)});
    };

    std::vector<domain_info> pods;
    e = c.children(rt, &pods);
    if (e != 0) return e;
    for (const auto& pod : pods) {
        if (pod.retired) continue;  // pinned by a charged page: nothing to do
        const std::string pod_path = std::string(runtime_root_key) + "/" + pod.key;
        handle ph;
        e = c.open_key(rt, pod.key, false, pod.id, &ph);
        if (e == ENOENT || e == ESTALE) continue;  // went away meanwhile
        if (e != 0) return e;

        // Containers first (rule 5): each judged by 2-4 alone.  A dry run
        // counts the children it would have retired, so its report is what
        // the real sweep would do.
        uint64_t would_retire = 0;
        std::vector<domain_info> ctrs;
        e = c.children(ph, &ctrs);
        if (e != 0) return e;
        for (const auto& ctr : ctrs) {
            if (ctr.retired) continue;
            const std::string path = pod_path + "/" + ctr.key;
            state_probe held = state_probe::none();
            judged j;
            try {
                j = judge_owner(opts.state_db, ctr.key, &held);
            } catch (const std::system_error& se) {
                add(path, "skipped", std::string("cannot judge: ") + se.what());
                continue;
            }
            if (!j.orphan) {
                add(path, "skipped", j.reason);
                continue;
            }
            handle ch;
            e = c.open_key(ph, ctr.key, false, ctr.id, &ch);
            if (e == ENOENT || e == ESTALE) continue;
            if (e != 0) return e;
            domain_info now;
            e = c.info(ch, &now);
            if (e != 0) return e;
            if (now.members != 0 || now.prisons != 0 || now.children != 0) {
                add(path, "skipped", "domain has members, jails or children");
                continue;
            }
            if (!opts.dry_run) {
                e = c.retire(ch, now.id);
                if (e != 0 && e != ESTALE && e != ENOENT) return e;
                cleanup_state(opts.state_db, ctr.key);
            }
            would_retire++;
            add(path, "retired", "orphan: no live create, no jail, no members");
        }

        // The pod domain (rule 1 here; 2-5 as above).
        if (opts.keep.count(pod.key) != 0) {
            add(pod_path, "kept", "in the keep list");
            continue;
        }
        state_probe held = state_probe::none();
        judged j;
        try {
            j = judge_owner(opts.state_db, pod.key, &held);
        } catch (const std::system_error& se) {
            add(pod_path, "skipped", std::string("cannot judge: ") + se.what());
            continue;
        }
        if (!j.orphan) {
            add(pod_path, "skipped", j.reason);
            continue;
        }
        domain_info now;
        e = c.info(ph, &now);
        if (e != 0) return e;
        if (now.members != 0 || now.prisons != 0) {
            add(pod_path, "skipped", "domain has members or jails");
            continue;
        }
        const uint64_t left = opts.dry_run ? now.children - would_retire : now.children;
        if (left != 0) {
            // RDOM_RETIRE is recursive: never retire a pod over live children.
            add(pod_path, "skipped", "pod domain has live child domains");
            continue;
        }
        if (!opts.dry_run) {
            e = c.retire(ph, now.id);
            if (e != 0 && e != ESTALE && e != ENOENT) return e;
            cleanup_state(opts.state_db, pod.key);
        }
        add(pod_path, "retired", "orphan: no live create, no jail, no members, no children");
    }
    return 0;
}

json to_json(const sweep_report& report) {
    json r = json::object();
    r["version"] = readback_version;
    r["runtime_root_absent"] = report.runtime_root_absent;
    r["entries"] = json::array();
    for (const auto& e : report.entries)
        r["entries"].push_back(
            {{"key_path", e.key_path}, {"action", e.action}, {"reason", e.reason}});
    return r;
}

}  // namespace ocijail::rdom
