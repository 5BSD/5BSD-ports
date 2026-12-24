// A minimal assertion harness for the rdom test programs (no framework).
#pragma once
#include <cstdio>
#include <cstdlib>
#include <string>

inline int g_checks = 0;
inline int g_failures = 0;

#define CHECK(cond)                                                          \
    do {                                                                     \
        g_checks++;                                                          \
        if (!(cond)) {                                                       \
            g_failures++;                                                    \
            std::fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__,     \
                         #cond);                                             \
        }                                                                    \
    } while (0)

#define CHECK_EQ(a, b)                                                       \
    do {                                                                     \
        g_checks++;                                                          \
        auto&& va_ = (a);                                                    \
        auto&& vb_ = (b);                                                    \
        if (!(va_ == vb_)) {                                                 \
            g_failures++;                                                    \
            std::fprintf(stderr, "FAIL %s:%d: %s == %s\n", __FILE__,         \
                         __LINE__, #a, #b);                                  \
        }                                                                    \
    } while (0)

inline int finish(const char* name) {
    if (g_failures != 0) {
        std::fprintf(stderr, "%s: %d of %d checks FAILED\n", name, g_failures,
                     g_checks);
        return 1;
    }
    std::printf("PASS %d %s checks\n", g_checks, name);
    return 0;
}
