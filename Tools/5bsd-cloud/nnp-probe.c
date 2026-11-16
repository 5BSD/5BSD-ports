#include <sys/types.h>
#include <sys/procctl.h>
#include <stdio.h>
#include <unistd.h>
int main(void) {
 int state = 0;
 if (procctl(P_PID, 0, PROC_NO_NEW_PRIVS_STATUS, &state) != 0) { perror("procctl"); return 1; }
 printf("uid=%u euid=%u nnp=%d\n", (unsigned)getuid(), (unsigned)geteuid(), state);
 return 0;
}
