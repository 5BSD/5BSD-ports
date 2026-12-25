#pragma once

#include <string>
#include <vector>

#include "ocijail/main.h"

namespace ocijail {

// `ocijail resources` (read only) and `ocijail rdom sweep` (design
// kubernetes-e5-runtime-enforcement.md, 3.2, 4.3).  E5-0: neither creates a
// domain or sets a limit.
struct rdom_commands {
    static void init(main_app& app);

   private:
    explicit rdom_commands(main_app& app);
    void run_resources();
    void run_sweep();
    void run_check();

    main_app& app_;
    std::string id_;
    bool pod_{false};
    std::vector<std::string> keep_;
    bool dry_run_{false};
};

}  // namespace ocijail
