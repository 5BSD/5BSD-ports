#pragma once

#include <memory>
#include <string>
#include <vector>

#include "nlohmann/json.hpp"

#include "ocijail/main.h"
#include "ocijail/rdom.h"
#include "ocijail/resources.h"

namespace ocijail {

// Every container has a resource domain, rdom(4), which its jail is bound to,
// so that limits can be set and changed at any time. Domains are named
//
//   <state database>/<container>
//
// or, for a container in the jail of another one like those of a pod,
//
//   <state database>/<parent container>/<container>
//
// This has the memory and CPU limits. The others are up to rctl(8).
//
// In the state, "rdom" has the names in "keys" and the "id". Older versions
// had the names in "key_path" with slashes in between.
struct rdom_record {
    std::vector<std::string> keys;
    uint64_t id;  // 0 if we were interrupted before there was a domain
};
std::optional<rdom_record> get_rdom_record(const nlohmann::json& state);

// The key below which all containers of a state database are.
std::string rdom_database_key(const std::filesystem::path& state_db);

// Retire that domain if there are no containers below it any more.
void retire_rdom_database(const rdom::tree& tree,
                          const std::filesystem::path& state_db);

// Limits, usage and events of the container's domain, and in "chain" those of
// this and of the domains above it which limit it too. "source" says whether
// there is a domain ("live") or not any more ("gone").
nlohmann::json read_rdom(runtime_state& state);

// This returns nothing if the kernel can't enforce limits for domains.
std::unique_ptr<resource_controller> make_rdom_controller();

// Add the commands which only make sense with domains.
void init_rdom_commands(main_app& app);

}  // namespace ocijail
