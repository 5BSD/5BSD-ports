/* Bounded plain-jail RCTL experiment workload; no enforcement implementation. */
#if !defined(__FreeBSD__) && !defined(__linux__)
#error "rusage RSS units are defined here only for FreeBSD and Linux"
#endif
#include <sys/types.h>
#ifdef __FreeBSD__
#include <sys/param.h>
#include <sys/sysctl.h>
#include <sys/user.h>
#endif
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static double
seconds(clockid_t clock)
{
 struct timespec ts;
 if (clock_gettime(clock, &ts) != 0) { perror("clock_gettime"); exit(2); }
 return (double)ts.tv_sec + (double)ts.tv_nsec / 1e9;
}
static unsigned long
number(const char *text, unsigned long low, unsigned long high)
{
 char *end; unsigned long n;
 errno = 0; n = strtoul(text, &end, 10);
 if (errno || *text == '\0' || *end || *text == '-' || n < low || n > high) {
  fprintf(stderr, "invalid bounded argument: %s\n", text); exit(2);
 }
 return n;
}
/* FreeBSD and Linux ru_maxrss use KiB. This is the kernel-accounted
 * high-water value, not a continuously sampled instantaneous RSS guarantee. */
static double
timeval_seconds(const struct timeval *tv)
{
 return (double)tv->tv_sec + (double)tv->tv_usec / 1e6;
}
static void
usage(const char *stage)
{
 struct rusage ru;
 if (getrusage(RUSAGE_SELF, &ru) < 0) {
  printf("{\"event\":\"usage_error\",\"stage\":\"%s\",\"pid\":%ld,\"errno\":%d}\n",
      stage, (long)getpid(), errno);
  return;
 }
 printf("{\"event\":\"usage\",\"stage\":\"%s\",\"pid\":%ld,\"maxrss_kib\":%ld,\"user_cpu_seconds\":%.6f,\"system_cpu_seconds\":%.6f,\"minor_faults\":%ld,\"major_faults\":%ld,\"rss_current_bytes\":",
     stage, (long)getpid(), ru.ru_maxrss, timeval_seconds(&ru.ru_utime),
     timeval_seconds(&ru.ru_stime), ru.ru_minflt, ru.ru_majflt);
#ifdef __FreeBSD__
 struct kinfo_proc info;
 size_t size = sizeof(info);
 int mib[] = {CTL_KERN, KERN_PROC, KERN_PROC_PID, getpid()};
 long page = sysconf(_SC_PAGESIZE);
 int error = 0;
 memset(&info, 0, sizeof(info));
 if (page <= 0) error = EINVAL;
 else if (sysctl(mib, 4, &info, &size, NULL, 0) < 0) error = errno;
 else if (size != sizeof(info) || info.ki_pid != getpid()) error = EIO;
 else if ((uintmax_t)info.ki_rssize > UINTMAX_MAX / (uintmax_t)page) error = EOVERFLOW;
 if (error == 0)
  printf("%" PRIuMAX, (uintmax_t)info.ki_rssize * (uintmax_t)page);
 else
  printf("null");
 printf(",\"rss_current_errno\":%d,\"rss_current_source\":\"KERN_PROC_PID.ki_rssize\"}\n", error);
#else
 /* Current RSS is intentionally unavailable outside the native experiment;
  * do not substitute cumulative maxrss for current residency. */
 printf("null,\"rss_current_errno\":%d,\"rss_current_source\":\"unavailable\"}\n", ENOTSUP);
#endif
}
static int
memory(unsigned long mib, unsigned long step_kib, unsigned long pause_ms,
    unsigned long hold)
{
 size_t total = mib * 1024UL * 1024UL, step = step_kib * 1024UL;
 size_t done = 0, page = (size_t)sysconf(_SC_PAGESIZE);
 double start = seconds(CLOCK_MONOTONIC);
 while (done < total) {
  size_t count = step < total - done ? step : total - done;
  volatile unsigned char *p = mmap(NULL, count, PROT_READ | PROT_WRITE,
      MAP_ANON | MAP_PRIVATE, -1, 0);
  if (p == MAP_FAILED) {
   int error = errno;
   printf("{\"event\":\"allocation_failed\",\"pid\":%ld,\"bytes\":%zu,\"errno\":%d,\"wall\":%.6f}\n", (long)getpid(), done, error, seconds(CLOCK_MONOTONIC)-start);
   usage("allocation_failed");
   return error == ENOMEM ? 3 : 4;
  }
  for (size_t i = 0; i < count; i += page) p[i] = 1;
  p[count-1] = 1;
  done += count;
  printf("{\"event\":\"touched\",\"pid\":%ld,\"bytes\":%zu,\"wall\":%.6f}\n", (long)getpid(), done, seconds(CLOCK_MONOTONIC)-start);
  usage("touch");
  if (pause_ms) {
   struct timespec delay = { pause_ms / 1000, (pause_ms % 1000)*1000000 };
   while (nanosleep(&delay, &delay) != 0 && errno == EINTR) {}
  }
 }
 sleep((unsigned int)hold);
 usage("hold_done");
 return 0;
}
static int
cpu(unsigned long duration)
{
 double start = seconds(CLOCK_MONOTONIC), initial = seconds(CLOCK_PROCESS_CPUTIME_ID);
 volatile uint64_t value = 1; uint64_t rounds = 0;
 do {
  for (unsigned int i = 0; i < 100000; i++) value = value * 6364136223846793005ULL + 1;
  rounds++;
 } while (seconds(CLOCK_MONOTONIC)-start < duration);
 printf("{\"event\":\"cpu_done\",\"pid\":%ld,\"wall\":%.6f,\"cpu\":%.6f,\"rounds\":%" PRIu64 "}\n", (long)getpid(), seconds(CLOCK_MONOTONIC)-start, seconds(CLOCK_PROCESS_CPUTIME_ID)-initial, rounds);
 return 0;
}
int
main(int argc, char **argv)
{
 unsigned long workers, duration=0, mib=0, step=0, pause=0, hold=0;
 int mode, failed=0;
 setvbuf(stdout, NULL, _IOLBF, 0);
 if (argc==4 && strcmp(argv[1],"cpu")==0) {
  mode=0; workers=number(argv[2],1,8);duration=number(argv[3],1,60);
 } else if (argc==7 && strcmp(argv[1],"memory")==0) {
  mode=1; workers=number(argv[2],1,8);mib=number(argv[3],1,256);
  step=number(argv[4],4,65536);pause=number(argv[5],0,1000);hold=number(argv[6],0,30);
  if (mib*workers>512) { fputs("aggregate memory exceeds512MiB\n",stderr);return 2; }
 } else { fputs("cpu WORKERS SECONDS | memory WORKERS MiB STEP_KiB PAUSE_ms HOLD_s\n",stderr);return 2; }
 printf("{\"event\":\"start\",\"pid\":%ld,\"workers\":%lu}\n",(long)getpid(),workers);
 for (unsigned long i=0;i<workers;i++) {
  pid_t child=fork();
  if (child<0) {perror("fork");failed=1;break;}
  if (child==0) exit(mode ? memory(mib,step,pause,hold) : cpu(duration));
 }
 for (;;) {
  int status;
  struct rusage ru;
  pid_t child=wait4(-1, &status, 0, &ru);
  if (child<0) {
   if(errno==EINTR)continue;
   if(errno!=ECHILD){perror("wait4");failed=1;}
   break;
  }
  printf("{\"event\":\"reaped\",\"pid\":%ld,\"exit\":%d,\"signal\":%d,\"maxrss_kib\":%ld,\"user_cpu_seconds\":%.6f,\"system_cpu_seconds\":%.6f,\"minor_faults\":%ld,\"major_faults\":%ld}\n",(long)child,WIFEXITED(status)?WEXITSTATUS(status):-1,WIFSIGNALED(status)?WTERMSIG(status):0,ru.ru_maxrss,timeval_seconds(&ru.ru_utime),timeval_seconds(&ru.ru_stime),ru.ru_minflt,ru.ru_majflt);
  if (!WIFEXITED(status)||WEXITSTATUS(status)!=0)failed=1;
 }
 return failed;
}
