#include "ocijail/main.h"
#define private public
#include "ocijail/process.h"
#undef private
#include <iostream>
namespace ocijail { void malformed_config(std::string_view s) { throw std::runtime_error(std::string(s)); } }
int main() {
  auto j=nlohmann::json::parse(R"({"cwd":"/","args":["/bin/true"],"rlimits":[{"type":"RLIMIT_NOFILE","soft":32,"hard":32}]})");
  ocijail::process p(j, std::nullopt, false, 0);
  if (p.rlimits_.size()!=1 || p.rlimits_[0].resource!=RLIMIT_NOFILE || p.rlimits_[0].value.rlim_cur!=32) return 1;
  j["rlimits"]=nlohmann::json::array({{{"type","RLIMIT_NOFILE"},{"soft",-1},{"hard",32}}});
  try { ocijail::process bad(j,std::nullopt,false,0); } catch (const std::exception&) { return 0; }
  return 1;
}
