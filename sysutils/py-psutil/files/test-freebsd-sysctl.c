/* Simulate both FreeBSD counter widths and a missing optional tjmax. */
#include <sys/types.h>
#include <sys/sysctl.h>
#include <dlfcn.h>
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

int
sysctlbyname(const char *name, void *oldp, size_t *oldlenp,
    const void *newp, size_t newlen)
{
    static int (*real_sysctl)(const char *, void *, size_t *, const void *, size_t);
    uint64_t wide = UINT64_C(0x10000002a);
    uint32_t narrow = 42;
    uint16_t invalid = 42;
    int temperature = 3000;
    int frequency = 2400;
    const char *levels;
    const char *suffix;
    const void *value;
    size_t size;

    suffix = strrchr(name, '.');
    if (strncmp(name, "dev.cpu.", 8) == 0 && suffix != NULL &&
        strcmp(suffix, ".freq_levels") == 0) {
        levels = getenv("PSUTIL_TEST_FREQ_LEVELS");
        if (levels == NULL || strcmp(levels, "missing") == 0) {
            errno = ENOENT;
            return (-1);
        }
        if (strcmp(levels, "valid") == 0)
            levels = "3600/0 1200/0";
        else
            levels = "invalid";
        value = levels;
        size = strlen(levels) + 1;
    } else if (strncmp(name, "dev.cpu.", 8) == 0 && suffix != NULL &&
        strcmp(suffix, ".freq") == 0) {
        value = &frequency;
        size = sizeof(frequency);
    } else if (strcmp(name, "dev.cpu.0.coretemp.tjmax") == 0) {
        errno = ENOENT;
        return (-1);
    } else if (strcmp(name, "dev.cpu.0.temperature") == 0) {
        value = &temperature;
        size = sizeof(temperature);
    } else if (strncmp(name, "vm.stats.sys.v_", 15) == 0 ||
        strncmp(name, "vm.stats.vm.v_swap", 18) == 0 ||
        strncmp(name, "vm.stats.vm.v_vnode", 19) == 0) {
        if (getenv("PSUTIL_TEST_WIDTH") &&
            strcmp(getenv("PSUTIL_TEST_WIDTH"), "2") == 0) {
            value = &invalid;
            size = sizeof(invalid);
        } else if (getenv("PSUTIL_TEST_WIDTH") &&
            strcmp(getenv("PSUTIL_TEST_WIDTH"), "4") == 0) {
            value = &narrow;
            size = sizeof(narrow);
        } else {
            value = &wide;
            size = sizeof(wide);
        }
    } else {
        if (real_sysctl == NULL)
            real_sysctl = dlsym(RTLD_NEXT, "sysctlbyname");
        return (real_sysctl(name, oldp, oldlenp, newp, newlen));
    }
    if (oldlenp == NULL || newp != NULL) {
        errno = EINVAL;
        return (-1);
    }
    if (oldp != NULL && *oldlenp < size) {
        *oldlenp = size;
        errno = ENOMEM;
        return (-1);
    }
    if (oldp != NULL)
        memcpy(oldp, value, size);
    *oldlenp = size;
    return (0);
}
