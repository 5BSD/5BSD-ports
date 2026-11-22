#pragma once
namespace ocijail {
extern int* effects;
struct fake_jail {int jid(){return 42;}void attach(){effects[0]++;if(effects[4])throw std::runtime_error("attach failed");}};
template<class State> fake_jail checked_container_jail(State&,const std::string&) {if(effects[5])throw std::runtime_error("identity mismatch");return{};}
inline void check_attached_jid(int jid){if(jid!=42)throw std::runtime_error("wrong jid");effects[1]++;}
}
