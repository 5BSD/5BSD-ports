/* SPDX-License-Identifier: BSD-2-Clause */
/* Read-only probe of 5BSD's descriptor-scoped PF jail binding. */
#include <sys/types.h>
#include <sys/ioctl.h>
#include <net/if.h>
#include <net/pfvar.h>
#include <errno.h>
#include <fcntl.h>
#include <jail.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int
main(int argc, char **argv)
{
	struct pf_status status;
	int fd, jid, error;

	if (argc != 3 || (strcmp(argv[2], "vnet") != 0 &&
	    strcmp(argv[2], "shared") != 0))
		return (64);
	jid = jail_getid(argv[1]);
	if (jid <= 0) {
		perror("jail_getid");
		return (1);
	}
	fd = open("/dev/pf", O_RDONLY | O_CLOEXEC);
	if (fd < 0) {
		perror("open pf");
		return (1);
	}
	error = ioctl(fd, DIOCBINDJAIL, &jid);
	if (strcmp(argv[2], "shared") == 0) {
		if (error == -1 && errno == EPERM) {
			puts("SHARED_VNET_BIND_DENIED");
			close(fd);
			return (0);
		}
		fputs("shared VNET bind was not denied with EPERM\n", stderr);
		close(fd);
		return (1);
	}
	if (error < 0) {
		perror("DIOCBINDJAIL");
		close(fd);
		return (1);
	}
	memset(&status, 0, sizeof(status));
	if (ioctl(fd, DIOCGETSTATUS, &status) < 0) {
		perror("DIOCGETSTATUS");
		close(fd);
		return (1);
	}
	printf("BOUND_PF_RUNNING=%u\n", status.running);
	if (ioctl(fd, DIOCBINDJAIL, &jid) != -1 || errno != EBUSY) {
		fputs("used descriptor could be rebound\n", stderr);
		close(fd);
		return (1);
	}
	puts("USED_DESCRIPTOR_REBIND_DENIED");
	close(fd);
	return (0);
}
