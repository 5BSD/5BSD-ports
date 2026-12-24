#include "ocijail/tmpcopyup_directory.h"
#include <cassert>
#include <cstring>
#include <iostream>
#ifdef NDEBUG
#error Tests require assertions
#endif
static char* fail(char*) { errno = ENOSPC; return nullptr; }
static char* succeed(char* pattern) {
    assert(std::strcmp(pattern, "/tmp/tmpcopyup.XXXXXXXX") == 0);
    std::memcpy(pattern, "/tmp/tmpcopyup.12345678", sizeof("/tmp/tmpcopyup.12345678"));
    return pattern;
}
int main() {
    try {
        (void)ocijail::make_tmpcopyup_directory(fail);
        return 1;
    } catch (const std::system_error& error) {
        assert(error.code().value() == ENOSPC);
    }
    assert(ocijail::make_tmpcopyup_directory(succeed) == "/tmp/tmpcopyup.12345678");
    std::cout << "tmpcopyup mkdtemp handling passed\n";
}
