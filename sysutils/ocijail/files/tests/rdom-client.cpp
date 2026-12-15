// Unit tests of the rdom client: request hygiene, unit conversion, key paths
// and the sequences the runtime uses, against the in-process fake device.
// The fake is checked against /dev/rdom by rdom-conformance.cpp.
#include <errno.h>

#include "ocijail/rdom_client.h"
#include "rdom_check.h"
#include "fake_rdom.h"

using namespace ocijail::rdom;

static bool all_zero(const void* p, size_t n) {
    const unsigned char* b = static_cast<const unsigned char*>(p);
    while (n-- > 0)
        if (*b++ != 0) return false;
    return true;
}

static void test_request_hygiene() {
    const boot_id boot{7, 9};
    // Open: version, size, boot, key zero-padded, reserved zero.
    rdom_open o = make_open_request(5, boot, "pod", true, 0);
    CHECK_EQ(o.version, uint32_t{RDOM_VERSION});
    CHECK_EQ(o.size, uint32_t{sizeof(rdom_open)});
    CHECK_EQ(o.parent_fd, 5);
    CHECK_EQ(o.flags, uint32_t{RDOM_CREATE});
    CHECK_EQ(o.key_len, 3u);
    CHECK_EQ(o.boot[0], uint64_t{7});
    CHECK_EQ(o.boot[1], uint64_t{9});
    CHECK(all_zero(o.key + 3, RDOM_KEY_MAX - 3));
    CHECK(all_zero(o.reserved, sizeof(o.reserved)));
    // A full-length (64 byte) key: no padding at all, nothing past it.
    std::string k64(64, 'a');
    rdom_open full = make_open_request(5, boot, k64, false, 12);
    CHECK_EQ(full.key_len, 64u);
    CHECK_EQ(full.flags, 0u);
    CHECK_EQ(full.expected_id, uint64_t{12});
    CHECK(std::memcmp(full.key, k64.data(), 64) == 0);
    // An over-long key is built truncated, and the kernel refuses it by its
    // key_len (EINVAL): the builder never writes past the key array.
    std::string k65(65, 'b');
    rdom_open over = make_open_request(5, boot, k65, false, 0);
    CHECK_EQ(over.key_len, 65u);
    CHECK(all_zero(over.reserved, sizeof(over.reserved)));

    rdom_root r = make_root_request();
    CHECK_EQ(r.version, uint32_t{RDOM_VERSION});
    CHECK_EQ(r.size, uint32_t{sizeof(rdom_root)});
    CHECK(all_zero(r.reserved, sizeof(r.reserved)) && r.reserved0 == 0 &&
          r.fd == 0);
    rdom_info i = make_info_request(3);
    CHECK(i.reserved0 == 0 && all_zero(&i.state, sizeof(i.state)));
    rdom_next n = make_next_request(3, 41);
    CHECK_EQ(n.cursor, uint64_t{41});
    CHECK(n.reserved0 == 0 && all_zero(n.reserved, sizeof(n.reserved)) &&
          all_zero(&n.state, sizeof(n.state)));
    rdom_retire t = make_retire_request(3, boot, 99);
    CHECK_EQ(t.id, uint64_t{99});
    CHECK(t.reserved0 == 0 && all_zero(t.reserved, sizeof(t.reserved)));
    rdom_policy p =
        make_policy_request(3, RDOM_KNOB_CPU_BANDWIDTH, 2000000, 100000000);
    CHECK_EQ(p.value, uint64_t{2000000});
    CHECK_EQ(p.value2, uint64_t{100000000});
    CHECK(all_zero(p.reserved, sizeof(p.reserved)));
}

static void test_units() {
    uint64_t ns;
    bool clamped;
    // quota_us: 999 refused, 1000 is 1 ms, the exact maximum is not clamped,
    // one more microsecond is, and so is a product that overflows.
    CHECK_EQ(quota_us_to_ns(999, &ns, &clamped), EINVAL);
    CHECK_EQ(quota_us_to_ns(0, &ns, &clamped), EINVAL);
    CHECK_EQ(quota_us_to_ns(-2, &ns, &clamped), EINVAL);
    CHECK_EQ(quota_us_to_ns(1000, &ns, &clamped), 0);
    CHECK_EQ(ns, uint64_t{1000000});
    CHECK(!clamped);
    CHECK_EQ(quota_us_to_ns(549755813, &ns, &clamped), 0);
    CHECK_EQ(ns, uint64_t{549755813000});
    CHECK(!clamped);
    CHECK_EQ(quota_us_to_ns(549755814, &ns, &clamped), 0);
    CHECK_EQ(ns, uint64_t{RDOM_CPU_QUOTA_MAX});
    CHECK(clamped);
    CHECK_EQ(quota_us_to_ns(INT64_MAX, &ns, &clamped), 0);
    CHECK_EQ(ns, uint64_t{RDOM_CPU_QUOTA_MAX});
    CHECK(clamped);
    CHECK_EQ(quota_us_to_ns(-1, &ns, &clamped), 0);
    CHECK_EQ(ns, uint64_t{RDOM_CPU_UNLIMITED});
    CHECK(!clamped);
    // period_us: 1000 .. 1000000.
    CHECK_EQ(period_us_to_ns(999, &ns), EINVAL);
    CHECK_EQ(period_us_to_ns(0, &ns), EINVAL);
    CHECK_EQ(period_us_to_ns(1000, &ns), 0);
    CHECK_EQ(ns, uint64_t{1000000});
    CHECK_EQ(period_us_to_ns(100000, &ns), 0);
    CHECK_EQ(ns, uint64_t{100000000});
    CHECK_EQ(period_us_to_ns(1000000, &ns), 0);
    CHECK_EQ(ns, uint64_t{1000000000});
    CHECK_EQ(period_us_to_ns(1000001, &ns), EINVAL);
}

static void test_key_paths() {
    std::vector<std::string> parts;
    CHECK(split_key_path("5bsd-cri/pod/ctr", &parts));
    CHECK_EQ(parts.size(), size_t{3});
    CHECK_EQ(join_key_path(parts), std::string("5bsd-cri/pod/ctr"));
    CHECK(!split_key_path("", &parts));
    CHECK(!split_key_path("a//b", &parts));
    CHECK(!split_key_path("/a", &parts));
    CHECK(!split_key_path("a/", &parts));
    CHECK(split_key_path(std::string(64, 'x'), &parts));
    CHECK(!split_key_path(std::string(65, 'x'), &parts));
    CHECK(!split_key_path(std::string("a\0b", 3), &parts));
}

static void test_sequences() {
    fake_device dev;
    client c(dev);
    handle root;
    CHECK_EQ(c.open_root(&root), 0);
    CHECK_EQ(c.boot()[0], uint64_t{0x1122334455667788ULL});

    // Open-only of a missing key is ENOENT; create makes it; a repeat opens it.
    handle rt;
    CHECK_EQ(c.open_key(root, runtime_root_key, false, 0, &rt), ENOENT);
    uint64_t rt_id = 0, again = 0;
    CHECK_EQ(c.open_key(root, runtime_root_key, true, 0, &rt, &rt_id), 0);
    CHECK_EQ(c.open_key(root, runtime_root_key, true, 0, &rt, &again), 0);
    CHECK_EQ(rt_id, again);
    // A pod key is 64 hex characters = RDOM_KEY_MAX.
    const std::string pod(64, 'a'), ctr(64, 'b');
    handle ph, ch;
    uint64_t pod_id = 0, ctr_id = 0;
    CHECK_EQ(c.open_key(rt, pod, true, 0, &ph, &pod_id), 0);
    CHECK_EQ(c.open_key(ph, ctr, true, 0, &ch, &ctr_id), 0);
    domain_info di;
    CHECK_EQ(c.info(ch, &di), 0);
    CHECK_EQ(di.key, ctr);
    CHECK_EQ(di.depth, 3u);
    CHECK_EQ(di.parent_id, pod_id);
    CHECK(!di.retired);
    CHECK_EQ(di.cpu_quota, uint64_t{RDOM_CPU_UNLIMITED});
    CHECK_EQ(di.mem_limit, uint64_t{RDOM_MEM_UNLIMITED});

    // expected_id: the right identity opens, a wrong one is ESTALE, one never
    // issued is EINVAL, and create with it is refused.
    handle x;
    CHECK_EQ(c.open_key(ph, ctr, false, ctr_id, &x), 0);
    CHECK_EQ(c.open_key(ph, ctr, false, ctr_id + 1000, &x), EINVAL);
    CHECK_EQ(c.open_key(ph, ctr, false, pod_id, &x), ESTALE);
    CHECK_EQ(c.open_key(ph, ctr, true, ctr_id, &x), EINVAL);
    // Bad keys.
    CHECK_EQ(c.open_key(ph, "", true, 0, &x), EINVAL);
    CHECK_EQ(c.open_key(ph, std::string(65, 'k'), true, 0, &x), EINVAL);

    // CPU policy: set, same pair no-op, change, clear (period 0), the invalid
    // forms, and one quota per chain.
    CHECK_EQ(c.set_cpu(ch, 50000000, 100000000), 0);
    CHECK_EQ(c.info(ch, &di), 0);
    CHECK_EQ(di.cpu_quota, uint64_t{50000000});
    CHECK_EQ(di.cpu_period, uint64_t{100000000});
    CHECK_EQ(c.set_cpu(ch, 50000000, 100000000), 0);
    CHECK_EQ(c.set_cpu(ch, 60000000, 100000000), 0);
    CHECK_EQ(c.set_cpu(ph, 60000000, 100000000), EBUSY);  // limited descendant
    CHECK_EQ(c.set_cpu(ch, 999999, 100000000), EINVAL);
    CHECK_EQ(c.set_cpu(ch, 50000000, 999999), EINVAL);
    CHECK_EQ(c.set_cpu(ch, RDOM_CPU_UNLIMITED, 100000000), EINVAL);
    CHECK_EQ(c.clear_cpu(ch), 0);
    CHECK_EQ(c.info(ch, &di), 0);
    CHECK_EQ(di.cpu_quota, uint64_t{RDOM_CPU_UNLIMITED});
    CHECK_EQ(di.cpu_period, uint64_t{0});  // the kernel forgets the period
    CHECK_EQ(c.set_cpu(ph, 60000000, 100000000), 0);
    CHECK_EQ(c.set_cpu(ch, 60000000, 100000000), EBUSY);  // limited ancestor
    // Memory is refused before E4a, and its value2 must be 0.
    CHECK_EQ(c.set_memory(ch, 1 << 26), EOPNOTSUPP);
    CHECK_EQ(c.clear_memory(ch), EOPNOTSUPP);

    // Children listing is in id order and includes only direct children.
    std::vector<domain_info> kids;
    CHECK_EQ(c.children(rt, &kids), 0);
    CHECK_EQ(kids.size(), size_t{1});
    CHECK_EQ(kids[0].key, pod);

    // Retire: a wrong id is ESTALE; the right one is recursive, and a second
    // retire of a retired domain is a success (the kernel is idempotent).
    CHECK_EQ(c.retire(ph, pod_id + 5), ESTALE);
    CHECK_EQ(c.retire(ph, pod_id), 0);
    CHECK_EQ(c.retire(ph, pod_id), 0);
    CHECK_EQ(c.info(ch, &di), 0);
    CHECK(di.retired);
    CHECK_EQ(c.open_key(rt, pod, false, 0, &x), ENOENT);  // the key is free
    CHECK_EQ(c.open_key(ph, ctr, false, 0, &x), ESTALE);  // retired parent
    // The key can be created again and gets a new identity.
    handle ph2;
    uint64_t pod_id2 = 0;
    CHECK_EQ(c.open_key(rt, pod, true, 0, &ph2, &pod_id2), 0);
    CHECK(pod_id2 > ctr_id);
    // The root cannot be retired.
    uint64_t root_id = 0;
    handle root2;
    CHECK_EQ(c.open_root(&root2, &root_id), 0);
    CHECK_EQ(c.retire(root2, root_id), EPERM);
}

static void test_limits() {
    fake_device dev;
    dev.max_per_uid = 3;
    client c(dev);
    handle root, a, b, d, e;
    CHECK_EQ(c.open_root(&root), 0);
    CHECK_EQ(c.open_key(root, "a", true, 0, &a), 0);
    CHECK_EQ(c.open_key(a, "b", true, 0, &b), 0);
    CHECK_EQ(c.open_key(b, "c", true, 0, &d), 0);
    CHECK_EQ(c.open_key(b, "d", true, 0, &e), EDQUOT);  // max_per_uid
    // Freeing one (retire with no references left) gives the slot back.
    domain_info di;
    CHECK_EQ(c.info(d, &di), 0);
    CHECK_EQ(c.retire(d, di.id), 0);
    d.reset();
    CHECK_EQ(c.open_key(b, "d", true, 0, &e), 0);

    fake_device dev2;
    dev2.max_entries = 2;
    client c2(dev2);
    handle r2, x, y, z;
    CHECK_EQ(c2.open_root(&r2), 0);
    CHECK_EQ(c2.open_key(r2, "x", true, 0, &x), 0);
    CHECK_EQ(c2.open_key(x, "y", true, 0, &y), 0);
    CHECK_EQ(c2.open_key(y, "z", true, 0, &z), ENOSPC);  // kern.rdom.max
}

int main() {
    test_request_hygiene();
    test_units();
    test_key_paths();
    test_sequences();
    test_limits();
    return finish("rdom client");
}
