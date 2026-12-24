// Fake-versus-kernel conformance suite (design 6.1, review M8).
//
// One set of scenarios runs against a device and writes a normalised
// transcript: every call, its errno by name, and the fields of its answer, with
// domain identities replaced by their order of first appearance.  `fake` runs
// it against the in-process emulation, `real` against /dev/rdom (root, in a
// guest whose kernel has rdom), and `diff` runs both and compares them line by
// line.  A mismatch means the fake is wrong (fix the fake) or the kernel
// changed (the design and the tests move with it); it is never papered over.
//
//   rdom-conformance fake          transcript of the emulation
//   rdom-conformance real          transcript of /dev/rdom
//   rdom-conformance diff          both, compared; exit 1 on any difference
//
// The real run creates its domains under one fresh root-level key and retires
// it at the end; it lowers kern.rdom.max_per_uid and kern.rdom.max for the
// limit scenarios and restores them (guest only: never run it on a host that
// runs pods).
#include <errno.h>
#include <sys/sysctl.h>
#include <sys/types.h>
#include <unistd.h>

#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <map>
#include <string>
#include <vector>

#include "ocijail/rdom_apply.h"
#include "ocijail/rdom_client.h"
#include "ocijail/rdom_runtime.h"
#include "fake_rdom.h"

using namespace ocijail::rdom;

namespace {

const char* errname(int e) {
    switch (e) {
        case 0: return "ok";
        case EPERM: return "EPERM";
        case ENOENT: return "ENOENT";
        case EBADF: return "EBADF";
        case EBUSY: return "EBUSY";
        case EINVAL: return "EINVAL";
        case ENOSPC: return "ENOSPC";
        case EDQUOT: return "EDQUOT";
        case EOPNOTSUPP: return "EOPNOTSUPP";
        case ESTALE: return "ESTALE";
        case ENOTTY: return "ENOTTY";
        default: return "E?";
    }
}

// What a scenario needs from outside the device.
struct env {
    virtual ~env() = default;
    // Make the next k creations succeed and the one after fail with EDQUOT /
    // ENOSPC.  Restored by restore().
    virtual void limit_uid(unsigned k) = 0;
    virtual void limit_entries(unsigned k) = 0;
    virtual void restore() = 0;
    virtual bool memory_supported() = 0;
    // kern.rdom.features of the device under test.
    virtual uint64_t features() = 0;
    // RDOM_CAP_CPU_NESTED (E2N): a quota on a domain and on its ancestors or
    // descendants.  Without it one quota per chain (dev E2) and the nesting
    // probes answer EBUSY; the transcript has those lines only without it.
    virtual bool nested() = 0;
};

struct fake_env final : env {
    fake_device& dev;
    explicit fake_env(fake_device& d) : dev(d) {}
    void limit_uid(unsigned k) override { dev.max_per_uid = dev.uid_made() + k; }
    void limit_entries(unsigned k) override { dev.max_entries = dev.count() + k; }
    void restore() override {
        dev.max_per_uid = 1024;
        dev.max_entries = 16384;
    }
    bool memory_supported() override { return dev.memory_supported; }
    uint64_t features() override { return dev.features; }
    bool nested() override { return (dev.features & RDOM_CAP_CPU_NESTED) != 0; }
};

struct real_env final : env {
    unsigned saved_uid{}, saved_max{};
    bool saved{false};
    static unsigned get(const char* name) {
        unsigned v = 0;
        size_t len = sizeof(v);
        sysctlbyname(name, &v, &len, nullptr, 0);
        return v;
    }
    static void set(const char* name, unsigned v) {
        if (sysctlbyname(name, nullptr, nullptr, &v, sizeof(v)) != 0)
            std::perror(name);
    }
    void save() {
        if (!saved) {
            saved_uid = get("kern.rdom.max_per_uid");
            saved_max = get("kern.rdom.max");
            saved = true;
        }
    }
    // The guest is quiescent: every live domain was made by this uid.
    void limit_uid(unsigned k) override {
        save();
        set("kern.rdom.max_per_uid", get("kern.rdom.count") + k);
    }
    void limit_entries(unsigned k) override {
        save();
        set("kern.rdom.max", get("kern.rdom.count") + k);
    }
    void restore() override {
        if (!saved) return;
        set("kern.rdom.max_per_uid", saved_uid);
        set("kern.rdom.max", saved_max);
        saved = false;
    }
    bool memory_supported() override {
        uint64_t bits = 0;
        size_t len = sizeof(bits);
        sysctlbyname("kern.rdom.features", &bits, &len, nullptr, 0);
        return (bits & RDOM_CAP_MEMORY) != 0;
    }
    uint64_t features() override {
        uint64_t bits = 0;
        size_t len = sizeof(bits);
        sysctlbyname("kern.rdom.features", &bits, &len, nullptr, 0);
        return bits;
    }
    bool nested() override {
        return (features() & RDOM_CAP_CPU_NESTED) != 0;
    }
};

struct transcript {
    std::vector<std::string> lines;
    std::map<uint64_t, int> ids;
    int next_id{1};
    std::string tag;

    std::string id(uint64_t v) {
        if (v == 0) return "#0";
        auto it = ids.find(v);
        if (it == ids.end()) it = ids.emplace(v, next_id++).first;
        return "#" + std::to_string(it->second);
    }
    void add(const char* fmt, ...) __attribute__((format(printf, 2, 3))) {
        char buf[512];
        va_list ap;
        va_start(ap, fmt);
        vsnprintf(buf, sizeof(buf), fmt, ap);
        va_end(ap);
        lines.push_back(tag + " " + buf);
    }
    void info(const char* what, const domain_info& d) {
        add("%s id=%s parent=%s depth=%u key=%s retired=%d children=%ju handles=%ju "
            "members=%ju prisons=%ju cpu_quota=%s cpu_period=%ju mem_limit=%s",
            what, id(d.id).c_str(), id(d.parent_id).c_str(), d.depth,
            d.key.empty() ? "-" : d.key.substr(0, 12).c_str(), d.retired,
            (uintmax_t)d.children, (uintmax_t)d.handles, (uintmax_t)d.members,
            (uintmax_t)d.prisons,
            d.cpu_quota == RDOM_CPU_UNLIMITED ? "none"
                                              : std::to_string(d.cpu_quota).c_str(),
            (uintmax_t)d.cpu_period,
            d.mem_limit == RDOM_MEM_UNLIMITED ? "none" : "set");
    }
};

// One run of every scenario against dev.
struct runner {
    device& dev;
    env& ev;
    transcript& t;
    client c;
    std::string base;  // this run's private root-level key

    runner(device& d, env& e, transcript& tr) : dev(d), ev(e), t(tr), c(d) {}

    int open(const handle& parent, const std::string& key, bool create,
             uint64_t expected, handle* out, uint64_t* id = nullptr) {
        uint64_t got = 0;
        int e = c.open_key(parent, key, create, expected, out, &got);
        if (id != nullptr) *id = got;
        const std::string shown =
            key == base ? "BASE"
                        : key.size() > 12 ? key.substr(0, 12) + "..." : key;
        t.add("open %s%s%s -> %s id=%s", shown.c_str(),
              create ? " create" : "", expected ? " expected" : "",
              errname(e), e == 0 ? t.id(got).c_str() : "-");
        return e;
    }
    void show(const char* what, const handle& h) {
        domain_info d;
        int e = c.info(h, &d);
        if (e != 0)
            t.add("%s info -> %s", what, errname(e));
        else
            t.info(what, d);
    }
    int raw_open(rdom_open req, const char* what) {
        int e = dev.ioctl(RDOM_OPEN, &req);
        t.add("raw open %s -> %s", what, errname(e));
        if (e == 0) (void)dev.close(req.fd);
        return e;
    }

    void run() {
        handle root;
        uint64_t root_id = 0;
        t.tag = "S1";
        int e = c.open_root(&root, &root_id);
        t.add("root -> %s", errname(e));
        if (e != 0) return;
        handle root2;
        e = c.open_root(&root2);
        t.add("root again -> %s", errname(e));
        {
            domain_info d;
            c.info(root, &d);
            t.add("root depth=%u parent=%s key_len=%zu retired=%d", d.depth,
                  t.id(d.parent_id).c_str(), d.key.size(), d.retired);
        }
        // Everything below lives under one private key of the root domain.
        base = "conf-" + std::to_string(::getpid());
        handle b;
        t.tag = "S2";
        open(root, base, false, 0, &b);
        open(root, base, true, 0, &b);
        scenario_keys(root, b);
        t.tag = "S3";
        scenario_listing(b);
        t.tag = "S4";
        scenario_retire(b);
        t.tag = "S5";
        scenario_cpu(b);
        t.tag = "S6";
        scenario_limits(b);
        t.tag = "S7";
        scenario_depth(b);
        t.tag = "S8";
        scenario_badfd();
        t.tag = "S10";
        scenario_e51(b);
        scenario_e52(b);
        t.tag = "S12";
        scenario_e53_memory(b);
        // Clean up the private key.
        domain_info d;
        c.info(b, &d);
        t.tag = "S9";
        e = c.retire(b, d.id);
        t.add("retire base -> %s", errname(e));
        b.reset();
        handle gone;
        e = open(root, base, false, 0, &gone);
    }

    void scenario_keys(const handle& root, const handle& b) {
        handle a;
        uint64_t aid = 0;
        open(b, "a", true, 0, &a, &aid);
        show("a", a);
        handle again;
        uint64_t again_id = 0;
        open(b, "a", true, 0, &again, &again_id);
        t.add("same identity on reopen: %d", aid == again_id);
        handle k64;
        const std::string key64(64, 'k');
        uint64_t kid = 0;
        open(a, key64, true, 0, &k64, &kid);
        show("k64", k64);
        handle x;
        open(a, std::string(65, 'k'), true, 0, &x);
        open(a, "", true, 0, &x);
        // expected_id
        open(a, key64, false, kid, &x);
        open(a, key64, false, aid, &x);          // wrong identity: ESTALE
        open(a, key64, false, kid + 100000, &x);  // never issued: EINVAL
        open(a, key64, true, kid, &x);            // create with expected: EINVAL
        open(a, "missing", false, 0, &x);
        // Request hygiene against the real validator.
        const boot_id boot = c.boot();
        rdom_open good = make_open_request(a.fd(), boot, "h1", true, 0);
        raw_open(good, "good");
        rdom_open r = good;
        r.version = 2;
        raw_open(r, "version 2");
        r = good;
        r.size = sizeof(r) - 8;
        raw_open(r, "short size");
        r = good;
        r.flags = 0x2;
        raw_open(r, "unknown flag");
        r = good;
        r.reserved[1] = 1;
        raw_open(r, "reserved set");
        r = make_open_request(a.fd(), boot, "h2", true, 0);
        r.key[5] = 'x';  // garbage after key_len
        raw_open(r, "key padding not zero");
        r = make_open_request(a.fd(), {boot[0] ^ 1, boot[1]}, "h3", true, 0);
        raw_open(r, "wrong boot");
        show("a after raw", a);
        (void)root;
    }

    void scenario_listing(const handle& b) {
        handle p, q, r;
        open(b, "p", true, 0, &p);
        open(b, "q", true, 0, &q);
        open(b, "r", true, 0, &r);
        std::vector<domain_info> kids;
        int e = c.children(b, &kids);
        t.add("children -> %s n=%zu", errname(e), kids.size());
        for (const auto& k : kids) t.info("child", k);
        uint64_t cursor = UINT64_MAX;
        domain_info d;
        e = c.next(b, &cursor, &d);
        t.add("next from max -> %s", errname(e));
        cursor = 0;
        rdom_next bad = make_next_request(b.fd(), 0);
        bad.reserved[0] = 1;
        e = dev.ioctl(RDOM_NEXT, &bad);
        t.add("next reserved -> %s", errname(e));
    }

    void scenario_retire(const handle& b) {
        handle p, q, ch;
        uint64_t pid = 0, qid = 0, cid = 0;
        open(b, "rp", true, 0, &p, &pid);
        open(p, "child", true, 0, &ch, &cid);
        open(b, "rq", true, 0, &q, &qid);
        int e = c.retire(p, qid);
        t.add("retire wrong id -> %s", errname(e));
        rdom_retire req = make_retire_request(p.fd(), {c.boot()[0] ^ 1, c.boot()[1]}, pid);
        e = dev.ioctl(RDOM_RETIRE, &req);
        t.add("retire wrong boot -> %s", errname(e));
        e = c.retire(p, pid);
        t.add("retire pod -> %s", errname(e));
        e = c.retire(p, pid);
        t.add("retire pod again -> %s", errname(e));
        show("child after pod retire", ch);
        show("pod after retire", p);
        handle x;
        open(b, "rp", false, 0, &x);
        open(p, "child", false, 0, &x);
        handle again;
        uint64_t again_id = 0;
        open(b, "rp", true, 0, &again, &again_id);
        t.add("new identity above old: %d", again_id > pid);
        ch.reset();
        p.reset();
        std::vector<domain_info> kids;
        c.children(b, &kids);
        t.add("children after reclaim n=%zu", kids.size());
        for (const auto& k : kids) t.info("child", k);
        // The runtime root key is never retire-able through the base.
        domain_info bi;
        c.info(b, &bi);
        (void)qid;
    }

    void scenario_cpu(const handle& b) {
        handle p, ch, sib;
        open(b, "cp", true, 0, &p);
        open(p, "c1", true, 0, &ch);
        open(p, "c2", true, 0, &sib);
        auto set = [&](const char* what, const handle& h, uint64_t q, uint64_t per) {
            int e = c.set_cpu(h, q, per);
            t.add("cpu %s -> %s", what, errname(e));
        };
        set("quota 50ms/100ms", ch, 50000000, 100000000);
        show("c1", ch);
        set("same pair", ch, 50000000, 100000000);
        set("change", ch, 60000000, 100000000);
        set("change period", ch, 60000000, 200000000);
        show("c1", ch);
        // One quota per chain is dev E2; a nested kernel (E2N) allows these, which
        // its own design pins.  The probes are made only without the capability.
        if (!ev.nested()) set("ancestor over limited child", p, 60000000, 100000000);
        set("sibling", sib, 10000000, 100000000);
        set("quota below min", ch, 999999, 100000000);
        set("quota at min", ch, 1000000, 100000000);
        set("quota at max", ch, RDOM_CPU_QUOTA_MAX, 100000000);
        set("quota above max", ch, RDOM_CPU_QUOTA_MAX + 1, 100000000);
        set("period below min", ch, 50000000, 999999);
        set("period at max", ch, 50000000, RDOM_CPU_PERIOD_MAX);
        set("period above max", ch, 50000000, RDOM_CPU_PERIOD_MAX + 1);
        set("period zero", ch, 50000000, 0);
        set("unlimited with period", ch, RDOM_CPU_UNLIMITED, 100000000);
        set("clear", ch, RDOM_CPU_UNLIMITED, 0);
        show("c1 cleared", ch);
        set("clear again", ch, RDOM_CPU_UNLIMITED, 0);
        if (!ev.nested()) {
            set("ancestor now", p, 60000000, 100000000);
            set("child under limited ancestor", ch, 10000000, 100000000);
            set("clear ancestor", p, RDOM_CPU_UNLIMITED, 0);
        }
        // Other knobs.
        auto knob = [&](const char* what, const handle& h, uint32_t k, uint64_t v,
                        uint64_t v2) {
            rdom_policy req = make_policy_request(h.fd(), k, v, v2);
            int e = dev.ioctl(RDOM_POLICY, &req);
            t.add("policy %s -> %s", what, errname(e));
        };
        knob("weight", ch, RDOM_KNOB_CPU_WEIGHT, 100, 0);
        knob("weight value2", ch, RDOM_KNOB_CPU_WEIGHT, 100, 1);
        knob("memory", ch, RDOM_KNOB_MEMORY, 1 << 26, 0);
        knob("memory value2", ch, RDOM_KNOB_MEMORY, 1 << 26, 1);
        knob("memory clear", ch, RDOM_KNOB_MEMORY, RDOM_MEM_UNLIMITED, 0);
        t.add("memory supported by this kernel: %d", ev.memory_supported());
        knob("unknown knob", ch, 99, 0, 0);
        rdom_policy rq = make_policy_request(ch.fd(), RDOM_KNOB_CPU_BANDWIDTH,
                                             50000000, 100000000);
        rq.reserved[0] = 1;
        t.add("policy reserved -> %s", errname(dev.ioctl(RDOM_POLICY, &rq)));
        rq.reserved[0] = 0;
        rq.version = 0;
        t.add("policy version -> %s", errname(dev.ioctl(RDOM_POLICY, &rq)));
        // The root domain cannot carry a quota.
        handle root;
        c.open_root(&root);
        set("root quota", root, 50000000, 100000000);
    }

    void scenario_limits(const handle& b) {
        handle lp;
        open(b, "lim", true, 0, &lp);
        for (int which = 0; which < 2; which++) {
            if (which == 0)
                ev.limit_uid(2);
            else
                ev.limit_entries(2);
            std::vector<handle> keep;
            for (int i = 0; i < 4; i++) {
                handle h;
                int e = c.open_key(lp, "l" + std::to_string(which) + std::to_string(i),
                                   true, 0, &h);
                t.add("%s create %d -> %s", which == 0 ? "uid-limit" : "max-limit",
                      i, errname(e));
                if (e == 0) keep.push_back(std::move(h));
            }
            ev.restore();
            // Retiring frees the slot again.
            if (!keep.empty()) {
                domain_info d;
                c.info(keep[0], &d);
                c.retire(keep[0], d.id);
                keep.clear();
                handle h;
                int e = c.open_key(lp, "again" + std::to_string(which), true, 0, &h);
                t.add("create after free -> %s", errname(e));
            }
        }
    }

    void scenario_depth(const handle& b) {
        std::vector<handle> chain;
        chain.emplace_back();
        open(b, "deep0", true, 0, &chain.back());
        int made = 0;
        for (int i = 1; i < 40; i++) {
            handle h;
            int e = c.open_key(chain.back(), "d" + std::to_string(i), true, 0, &h);
            if (e != 0) {
                t.add("depth stops at level %d -> %s", i, errname(e));
                break;
            }
            made++;
            chain.push_back(std::move(h));
        }
        t.add("levels made=%d", made);
    }

    // E5-1: the sequences the runtime makes for a container's CPU quota (create
    // under a pod domain, update with readback, retire), through the same
    // functions ocijail calls, so a difference between the emulation and the
    // kernel in any call they make shows up here.  Everything is under `b`.
    void scenario_e51(const handle& b) {
        using ocijail::cpu_request;
        const std::string pod_key(64, 'p');
        const std::string ctr_key(64, 'c');
        const std::string ctr2_key(64, 'd');
        auto req = [](int64_t q, uint64_t p) {
            cpu_request r;
            r.quota_us = q;
            if (p != 0) r.period_us = p;
            return r;
        };
        auto show_cpu = [&](const char* what, const handle& h) {
            domain_info d;
            if (c.info(h, &d) != 0) return;
            t.add("%s cpu_quota=%s cpu_period=%ju", what,
                  d.cpu_quota == RDOM_CPU_UNLIMITED ? "none"
                                                    : std::to_string(d.cpu_quota).c_str(),
                  (uintmax_t)d.cpu_period);
        };
        created_domain pod, ctr, ctr2, bad;
        std::string msg;
        // The infra container's pod domain: unlimited, no quota ever applied (3.3).
        int e = create_domain(c, b, make_target(pod_key, "", 0), cpu_request{}, &pod, &msg);
        t.add("create pod -> %s", errname(e));
        if (e != 0) return;
        show_cpu("pod", pod.domain);
        // A container under it: its own quota.
        e = create_domain(c, b, make_target(ctr_key, pod_key, pod.id), req(50000, 100000), &ctr, &msg);
        t.add("create container 50ms/100ms -> %s", errname(e));
        show_cpu("container", ctr.domain);
        e = create_domain(c, b, make_target(ctr2_key, pod_key, pod.id), req(20000, 50000), &ctr2, &msg);
        t.add("create sibling 20ms/50ms -> %s", errname(e));
        show_cpu("sibling", ctr2.domain);
        // One quota per chain on dev E2: a quota on the pod over limited children is EBUSY;
        // with RDOM_CAP_CPU_NESTED (E2N) it is accepted and scenario S11 covers nesting.
        if (!ev.nested())
            t.add("pod quota over limited children -> %s",
                  errname(c.set_cpu(pod.domain, 100000000, 100000000)));
        // Refusals leave nothing behind.
        const unsigned kids = [&] {
            std::vector<domain_info> v;
            c.children(pod.domain, &v);
            return static_cast<unsigned>(v.size());
        }();
        e = create_domain(c, b, make_target(std::string(64, 'e'), pod_key, pod.id), req(999, 100000), &bad, &msg);
        t.add("create quota 999us -> %s", errname(e));
        e = create_domain(c, b, make_target(std::string(64, 'e'), pod_key, pod.id), req(5000, 999), &bad, &msg);
        t.add("create period 999us -> %s", errname(e));
        e = create_domain(c, b, make_target(std::string(64, 'e'), pod_key, pod.id), req(5000, 0), &bad, &msg);
        t.add("create quota without period -> %s", errname(e));
        e = create_domain(c, b, make_target(std::string(64, 'e'), pod_key, pod.id + 1000), req(5000, 10000), &bad, &msg);
        t.add("create under a pod id never issued -> %s", errname(e));
        e = create_domain(c, b, make_target(std::string(64, 'e'), pod_key, ctr.id), req(5000, 10000), &bad, &msg);
        t.add("create under another domain's identity -> %s", errname(e));
        std::vector<domain_info> v;
        c.children(pod.domain, &v);
        t.add("children unchanged by the refusals: %d", v.size() == kids);
        // A quota above the kernel maximum is clamped, and says so.
        created_domain big;
        e = create_domain(c, b, make_target(std::string(64, 'f'), pod_key, pod.id), req(INT64_MAX, 100000), &big, &msg);
        t.add("create huge quota -> %s clamped=%d", errname(e), big.clamped);
        show_cpu("huge", big.domain);
        // Update: resolve against the live values, verify, restore on mismatch.
        nlohmann::json rec = {{"version", 1}, {"phase", "ready"},
                              {"boot", {c.boot()[0], c.boot()[1]}},
                              {"key_path", "5bsd-cri/" + pod_key + "/" + ctr_key},
                              {"id", ctr.id}, {"quota_us", 50000}, {"period_us", 100000}};
        e = update_cpu(c, rec, req(20000, 0), &msg, &b);
        t.add("update quota alone -> %s", errname(e));
        show_cpu("container", ctr.domain);
        cpu_request p;
        p.period_us = 50000;
        e = update_cpu(c, rec, p, &msg, &b);
        t.add("update period alone -> %s", errname(e));
        show_cpu("container", ctr.domain);
        e = update_cpu(c, rec, req(-1, 0), &msg, &b);
        t.add("update clear -> %s", errname(e));
        show_cpu("container", ctr.domain);
        t.add("period remembered: %ju", (uintmax_t)rec["period_us"].get<uint64_t>());
        e = update_cpu(c, rec, req(10000, 0), &msg, &b);
        t.add("update back to finite, remembered period -> %s", errname(e));
        show_cpu("container", ctr.domain);
        e = update_cpu(c, rec, req(10000, 0), &msg, &b);
        t.add("update same pair -> %s", errname(e));
        e = update_cpu(c, rec, req(900, 0), &msg, &b);
        t.add("update quota 900us -> %s", errname(e));
        show_cpu("container", ctr.domain);
        // Retire by identity; again is success; a later update is refused.
        e = retire_record_domain(c, rec, &msg, &b);
        t.add("retire -> %s", errname(e));
        e = retire_record_domain(c, rec, &msg, &b);
        t.add("retire again -> %s", errname(e));
        e = update_cpu(c, rec, req(20000, 0), &msg, &b);
        t.add("update after retire -> %s", errname(e));
        // A new domain under the same key is not retired by the old identity.
        ctr.domain.reset();
        created_domain again;
        e = create_domain(c, b, make_target(ctr_key, pod_key, pod.id), req(30000, 100000), &again, &msg);
        t.add("recreate the key -> %s new identity=%d", errname(e), again.id != rec["id"].get<uint64_t>());
        e = retire_record_domain(c, rec, &msg, &b);
        t.add("retire by the old identity -> %s", errname(e));
        show_cpu("recreated", again.domain);
        // The pod goes last and takes the rest with it.
        nlohmann::json pod_rec = {{"version", 1}, {"phase", "ready"},
                                  {"boot", {c.boot()[0], c.boot()[1]}},
                                  {"key_path", "5bsd-cri/" + pod_key}, {"id", pod.id}};
        pod.domain.reset();
        ctr2.domain.reset();
        big.domain.reset();
        again.domain.reset();
        e = retire_record_domain(c, pod_rec, &msg, &b);
        t.add("retire pod -> %s", errname(e));
        handle rt, gone;
        e = c.open_key(b, "5bsd-cri", false, 0, &rt);
        t.add("runtime root still there -> %s", errname(e));
        if (e == 0) {
            e = c.open_key(rt, pod_key, false, 0, &gone);
            t.add("pod key after retire -> %s", errname(e));
        }
    }

    // E5-2: pod-level quota.  The sequences the runtime makes for a pod quota
    // (the infra container's own create applies it), the containers under it,
    // updates of the pod quota with limited containers below, the outer quota
    // cleared, and the depth bound, through the same functions ocijail calls.
    // The caps are what the device's own bits give, as the runtime decides.
    void scenario_e52(const handle& b) {
        using ocijail::cpu_request;
        const auto caps = caps_for_features(ev.features());
        const std::string pod_key(64, 'q');
        const std::string c1_key(64, 'r');
        const std::string c2_key(64, 's');
        const std::string c3_key(64, 't');
        auto req = [](int64_t q, uint64_t p) {
            cpu_request r;
            r.quota_us = q;
            if (p != 0) r.period_us = p;
            return r;
        };
        auto show_cpu = [&](const char* what, const handle& h) {
            domain_info d;
            if (c.info(h, &d) != 0) return;
            t.add("%s cpu_quota=%s cpu_period=%ju", what,
                  d.cpu_quota == RDOM_CPU_UNLIMITED ? "none"
                                                    : std::to_string(d.cpu_quota).c_str(),
                  (uintmax_t)d.cpu_period);
        };
        t.tag = "S11";
        created_domain pod, c1, c2, c3;
        std::string msg;
        int e = create_domain(c, b, make_target(pod_key, "", 0), req(100000, 100000), &pod, &msg, caps);
        t.add("create pod with quota 100ms/100ms -> %s", errname(e));
        if (e != 0) return;
        show_cpu("pod", pod.domain);
        e = create_domain(c, b, make_target(c1_key, pod_key, pod.id), req(50000, 100000), &c1, &msg, caps);
        t.add("create container 50ms/100ms under the pod quota -> %s", errname(e));
        e = create_domain(c, b, make_target(c2_key, pod_key, pod.id), req(300000, 100000), &c2, &msg, caps);
        t.add("create container 300ms/100ms (above the pod quota) -> %s", errname(e));
        e = create_domain(c, b, make_target(c3_key, pod_key, pod.id), cpu_request{}, &c3, &msg, caps);
        t.add("create container without a quota -> %s", errname(e));
        show_cpu("pod", pod.domain);
        if (c1.domain.fd() >= 0) show_cpu("container 1", c1.domain);
        if (c2.domain.fd() >= 0) show_cpu("container 2", c2.domain);
        std::vector<domain_info> kids;
        c.children(pod.domain, &kids);
        t.add("children of the pod: %zu", kids.size());
        nlohmann::json prec = {{"version", 1}, {"phase", "ready"},
                               {"boot", {c.boot()[0], c.boot()[1]}},
                               {"key_path", "5bsd-cri/" + pod_key},
                               {"id", pod.id}, {"quota_us", 100000}, {"period_us", 100000}};
        e = update_cpu(c, prec, req(200000, 0), &msg, &b);
        t.add("update the pod quota to 200ms -> %s", errname(e));
        show_cpu("pod", pod.domain);
        e = update_cpu(c, prec, req(20000, 0), &msg, &b);
        t.add("update the pod quota to 20ms (below a container's) -> %s", errname(e));
        show_cpu("pod", pod.domain);
        e = update_cpu(c, prec, req(-1, 0), &msg, &b);
        t.add("clear the pod quota -> %s", errname(e));
        show_cpu("pod", pod.domain);
        if (c1.domain.fd() >= 0) show_cpu("container 1", c1.domain);
        t.add("pod record quota_us=%lld", (long long)prec["quota_us"].get<int64_t>());
        e = update_cpu(c, prec, req(80000, 0), &msg, &b);
        t.add("set the pod quota again -> %s", errname(e));
        show_cpu("pod", pod.domain);
        // The bound on limited levels on one chain.
        handle h[6];
        const char* keys[] = {"n0", "n1", "n2", "n3", "n4", "n5"};
        int made = 0;
        for (int i = 0; i < 6; i++) {
            if (c.open_key(i == 0 ? b : h[i - 1], keys[i], true, 0, &h[i]) != 0) break;
            made++;
        }
        t.add("nest chain levels made=%d", made);
        for (int i = made - 1; i >= 1; i--) {
            e = c.set_cpu(h[i], 50000000, 100000000);
            t.add("limit level %d from the bottom -> %s", made - i, errname(e));
        }
        e = c.set_cpu(h[0], 50000000, 100000000);
        t.add("limit the level above those -> %s", errname(e));
        e = c.clear_cpu(h[made > 2 ? 2 : 1]);
        t.add("clear one inside -> %s", errname(e));
        e = c.set_cpu(h[0], 50000000, 100000000);
        t.add("limit the level above again -> %s", errname(e));
        for (int i = made - 1; i >= 0; i--) (void)c.clear_cpu(h[i]);
        // The pod goes with its children.
        pod.domain.reset();
        c1.domain.reset();
        c2.domain.reset();
        c3.domain.reset();
        nlohmann::json pod_rec = {{"version", 1}, {"phase", "ready"},
                                  {"boot", {c.boot()[0], c.boot()[1]}},
                                  {"key_path", "5bsd-cri/" + pod_key}, {"id", pod.id}};
        e = retire_record_domain(c, pod_rec, &msg, &b);
        t.add("retire pod -> %s", errname(e));
    }

    // E5-3 (review 1 L10): the memory-knob rows the runtime depends on, ready
    // for the RDOM_CAP_MEMORY flip.  Until the kernel has the bit, both sides
    // print the same one "deferred" line; with it they run the sequence the
    // runtime uses (create with a limit, raise, lower, clear, out of range, the
    // two oomerr counters of a fresh domain) and are diffed like every scenario.
    // A refusal below the usage needs charged pages, so it is the guest
    // suite's (guest-e51.sh MEM_LIMIT_ENFORCED), not a row here.
    void scenario_e53_memory(const handle& b) {
        if (!ev.memory_supported()) {
            t.add("memory rows deferred: the kernel has no RDOM_CAP_MEMORY");
            return;
        }
        handle m;
        if (open(b, "e53mem", true, 0, &m) != 0) return;
        auto show = [&](const char* what) {
            domain_info d;
            if (c.info(m, &d) != 0) return;
            t.add("%s mem_limit=%s committed=%ju reserved=%ju failcnt=%ju oomerr=%ju "
                  "oomerr_foreign=%ju",
                  what, d.mem_limit == RDOM_MEM_UNLIMITED ? "none"
                                                          : std::to_string(d.mem_limit).c_str(),
                  (uintmax_t)d.mem_committed, (uintmax_t)d.mem_reserved,
                  (uintmax_t)d.mem_failcnt, (uintmax_t)d.mem_oomerr,
                  (uintmax_t)d.mem_oomerr_foreign);
        };
        show("fresh");
        t.add("set 64 MiB -> %s", errname(c.set_memory(m, uint64_t{64} << 20)));
        show("limited");
        t.add("raise to 128 MiB -> %s", errname(c.set_memory(m, uint64_t{128} << 20)));
        t.add("lower to 32 MiB (no usage) -> %s", errname(c.set_memory(m, uint64_t{32} << 20)));
        t.add("same value again -> %s", errname(c.set_memory(m, uint64_t{32} << 20)));
        t.add("above RDOM_MEM_MAX -> %s", errname(c.set_memory(m, RDOM_MEM_MAX + 1)));
        show("after the refusal");
        t.add("clear -> %s", errname(c.clear_memory(m)));
        t.add("clear again -> %s", errname(c.clear_memory(m)));
        show("cleared");
        domain_info d;
        c.info(m, &d);
        t.add("retire -> %s", errname(c.retire(m, d.id)));
    }

    void scenario_badfd() {
        rdom_info req = make_info_request(987);
        t.add("info on a closed fd -> %s", errname(dev.ioctl(RDOM_INFO, &req)));
        req = make_info_request(-1);
        t.add("info on fd -1 -> %s", errname(dev.ioctl(RDOM_INFO, &req)));
        rdom_retire rr = make_retire_request(987, c.boot(), 1);
        t.add("retire on a closed fd -> %s", errname(dev.ioctl(RDOM_RETIRE, &rr)));
    }
};

// `bits` are the kernel's kern.rdom.features that the fake takes on (a stand-alone
// `fake` run models the E2N kernel).
std::vector<std::string> run_fake(bool memory_supported = false,
                                  uint64_t bits = RDOM_CAP_CPU_BANDWIDTH | RDOM_CAP_CPU_NESTED,
                                  unsigned nswapdev = 0) {
    fake_device dev;
    dev.features = bits;
    dev.memory_supported = memory_supported;
    dev.nswapdev = nswapdev;
    fake_env ev(dev);
    transcript t;
    runner r(dev, ev, t);
    r.run();
    return t.lines;
}

std::vector<std::string> run_real(int* err) {
    auto dev = open_real_device(err);
    if (!dev) return {};
    real_env ev;
    transcript t;
    runner r(*dev, ev, t);
    r.run();
    ev.restore();
    return t.lines;
}

}  // namespace

// Helpers for the end-to-end sweep check in the guest (the ocijail CLI against
// the real kernel): `seed` leaves the domains 5bsd-cri/<pod>/<ctr> behind (the
// state a crashed create leaves), `list` prints what is under 5bsd-cri.
int seed(device& dev, const std::vector<std::string>& keys) {
    client c(dev);
    handle root, rt;
    if (c.open_root(&root) != 0) return 1;
    if (c.open_key(root, runtime_root_key, true, 0, &rt) != 0) return 1;
    for (const auto& path : keys) {
        std::vector<std::string> parts;
        if (!split_key_path(path, &parts)) return 2;
        handle h;
        if (c.open_path(rt, parts, true, 0, &h) != 0) return 1;
    }
    return 0;
}

int list_tree(device& dev) {
    client c(dev);
    handle root, rt;
    if (c.open_root(&root) != 0) return 1;
    int e = c.open_key(root, runtime_root_key, false, 0, &rt);
    if (e == ENOENT) {
        std::puts("(no 5bsd-cri)");
        return 0;
    }
    if (e != 0) return 1;
    std::vector<domain_info> pods;
    c.children(rt, &pods);
    for (const auto& p : pods) {
        if (p.retired) continue;
        std::printf("pod %s members=%ju prisons=%ju\n", p.key.c_str(),
                    (uintmax_t)p.members, (uintmax_t)p.prisons);
        handle ph;
        if (c.open_key(rt, p.key, false, p.id, &ph) != 0) continue;
        std::vector<domain_info> ctrs;
        c.children(ph, &ctrs);
        for (const auto& k : ctrs)
            if (!k.retired) std::printf("  ctr %s\n", k.key.c_str());
    }
    return 0;
}

int main(int argc, char** argv) {
    const std::string mode = argc > 1 ? argv[1] : "fake";
    if (mode == "seed" || mode == "list") {
        int err = 0;
        auto dev = open_real_device(&err);
        if (!dev) return 2;
        if (mode == "list") return list_tree(*dev);
        return seed(*dev, std::vector<std::string>(argv + 2, argv + argc));
    }
    if (mode == "fake") {
        for (const auto& l : run_fake()) std::puts(l.c_str());
        return 0;
    }
    int err = 0;
    auto real = run_real(&err);
    if (real.empty()) {
        std::fprintf(stderr, "cannot open /dev/rdom: %s\n", std::strerror(err));
        return 2;
    }
    if (mode == "real") {
        for (const auto& l : real) std::puts(l.c_str());
        return 0;
    }
    uint64_t bits = 0;
    size_t blen = sizeof(bits);
    sysctlbyname("kern.rdom.features", &bits, &blen, nullptr, 0);
    // The fake takes on the guest's swap state too: the first memory limit is
    // EBUSY while swap is configured (rdom_mem_set_limit).
    int nswap = 0;
    size_t nlen = sizeof(nswap);
    if (sysctlbyname("vm.nswapdev", &nswap, &nlen, nullptr, 0) != 0) nswap = 0;
    auto fake = run_fake((bits & RDOM_CAP_MEMORY) != 0, bits, nswap > 0 ? unsigned(nswap) : 0u);
    int diffs = 0;
    for (size_t i = 0; i < std::max(real.size(), fake.size()); i++) {
        const std::string r = i < real.size() ? real[i] : "<missing>";
        const std::string f = i < fake.size() ? fake[i] : "<missing>";
        if (r != f) {
            diffs++;
            std::printf("DIFF line %zu\n  kernel: %s\n  fake:   %s\n", i, r.c_str(),
                        f.c_str());
        }
    }
    if (diffs != 0) {
        std::printf("FAIL conformance: %d of %zu lines differ\n", diffs, real.size());
        return 1;
    }
    std::printf("PASS conformance: %zu lines identical (fake and /dev/rdom)\n",
                real.size());
    return 0;
}
