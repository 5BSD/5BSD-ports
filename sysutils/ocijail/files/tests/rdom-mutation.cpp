// The mutation build (compiled, with rdom_apply.cpp, under
// -DOCIJAIL_TEST_SKIP_RDOM_POLICY, as ocijail-mut is) against the fake: a
// memory-limited create and update succeed and leave the domain unlimited, and
// a quota leaves it unthrottled, so the guest's enforcement checks run a
// container with no limit and must FAIL on that binary (design 6; E5-3 review
// 2 M-A: before, the memory readback turned the skipped call into EIO, every
// memory-limited create failed, and the guest's memory mutation proof could
// never pass).  This program is red on that code: create_domain returned EIO.
#ifndef OCIJAIL_TEST_SKIP_RDOM_POLICY
#error "build with -DOCIJAIL_TEST_SKIP_RDOM_POLICY, like the mutation build"
#endif
#include "ocijail/rdom_apply.h"
#include "ocijail/rdom_runtime.h"
#include "rdom_check.h"
#include "fake_rdom.h"

using namespace ocijail;
using namespace ocijail::rdom;

int main() {
    const std::string pod(64, 'a'), ctr(64, 'b');
    fake_device dev;
    dev.memory_supported = true;
    client c(dev);
    handle root;
    CHECK_EQ(c.open_root(&root), 0);
    std::string msg;
    created_domain p;
    CHECK_EQ(create_domain(c, root, make_target(pod, "", 0), {}, &p, &msg), 0);

    resource_caps caps;
    caps.cpu_quota = true;
    caps.memory_limit = true;
    memory_request mem;
    mem.limit_bytes = int64_t{64} << 20;
    cpu_request cpu;
    cpu.quota_us = 50000;
    cpu.period_us = 100000;
    created_domain d;
    msg.clear();
    CHECK_EQ(create_domain(c, root, make_target(ctr, pod, p.id), cpu, &d, &msg, caps, mem), 0);
    auto* dom = dev.find(std::string(runtime_root_key) + "/" + pod + "/" + ctr);
    CHECK(dom != nullptr);
    if (dom == nullptr) return finish("rdom mutation");
    CHECK_EQ(dom->mem_limit, RDOM_MEM_UNLIMITED);  // the limit never reached the kernel
    CHECK(!dom->cpu_has);                           // nor the quota

    json record = make_intent_record(c.boot(), std::string(runtime_root_key) + "/" + pod + "/" + ctr);
    make_record_ready(record, d.id);
    mem.limit_bytes = int64_t{32} << 20;
    msg.clear();
    CHECK_EQ(update_memory(c, record, mem, &msg), 0);
    CHECK_EQ(dom->mem_limit, RDOM_MEM_UNLIMITED);
    return finish("rdom mutation");
}
