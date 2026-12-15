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
    const void *value;
    size_t size;

    if (strcmp(name, "dev.cpu.0.coretemp.tjmax") == 0) {
        errno = ENOENT;
        return (-1);
    }
    if (strcmp(name, "dev.cpu.0.temperature") == 0) {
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
