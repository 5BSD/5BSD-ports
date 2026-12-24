/* Disposable VM test init; not an installed system init. */
#include <sys/types.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/wait.h>
#include <sys/uio.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
int main(void) {
    int fd, status = 1;
    pid_t child;
    char fstype[] = "fstype", devfs[] = "devfs";
    char fspath[] = "fspath", dev[] = "/dev";
    struct iovec iov[] = {
        {fstype, sizeof(fstype)}, {devfs, sizeof(devfs)},
        {fspath, sizeof(fspath)}, {dev, sizeof(dev)}
    };
    if (getpid() != 1) return 64;
    (void)nmount(iov, 4, 0);
    fd = open("/dev/console", O_RDWR);
    if (fd < 0) reboot(RB_POWEROFF);
    for (int i = 0; i < 3; i++) dup2(fd, i);
    if (fd > 2) close(fd);
    child = fork();
    if (child == 0) {
        execl("/rescue/sh", "sh", "/tests/guest-oci-smoke.sh", (char *)NULL);
        _exit(127);
    }
    if (child < 0) status = 127 << 8;
    if (child > 0) {
        pid_t waited;
        do {
            waited = waitpid(-1, &status, 0);
        } while ((waited < 0 && errno == EINTR) || (waited > 0 && waited != child));
        if (waited < 0) status = 127 << 8;
    }
    printf("OCI_GUEST_EXIT %d\n", WIFEXITED(status) ? WEXITSTATUS(status) : 255);
    fflush(stdout);
    sync();
    reboot(RB_POWEROFF);
    for (;;) pause();
}
