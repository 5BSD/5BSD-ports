#include <sys/types.h>
#include <dirent.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <stdlib.h>
#include <string.h>

/* Fail after one entry, modelling a mid-stream directory-read error. */
int
virDirRead(DIR *dir, struct dirent **ent, const char *name)
{
    static int calls;
    static int (*next_read)(DIR *, struct dirent **, const char *);
    const char *target = getenv("FW_TEST_DIR");

    if (!next_read)
        next_read = dlsym(RTLD_NEXT, "virDirRead");
    if (!next_read) {
        errno = EIO;
        return -1;
    }
    if (target && name && strcmp(target, name) == 0 && calls++ > 0) {
        const char *marker = getenv("FW_TEST_MARKER");
        if (marker) {
            int fd = open(marker, O_WRONLY | O_CREAT | O_TRUNC, 0600);
            if (fd >= 0)
                close(fd);
        }
        errno = EIO;
        return -1;
    }
    return next_read(dir, ent, name);
}
