from pathlib import Path
import sys
source=Path(sys.argv[1]).read_text()
start=source.index('static int\nvirHostMemGetStatsFreeBSD(')
end=source.index('\n#endif /* __FreeBSD__ */',start)
function=source[start:end]
pre=r'''#include <sys/types.h>
#include <sys/sysctl.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#define BSD_MEMORY_STATS_ALL 4
#define VIR_NODE_MEMORY_STATS_TOTAL "total"
#define VIR_NODE_MEMORY_STATS_FREE "free"
#define VIR_NODE_MEMORY_STATS_CACHED "cached"
#define VIR_NODE_MEMORY_STATS_BUFFERS "buffers"
#define VIR_ERR_INTERNAL_ERROR 1
#define _(s) (s)
typedef struct { char field[80]; unsigned long long value; } Stats;
typedef Stats *virNodeMemoryStatsPtr;
#define virStrcpyStatic(dest, src) (snprintf((dest), sizeof(dest), "%s", (src)) >= (int)sizeof(dest) ? -1 : 0)
#define virReportInvalidArg(...) ((void)0)
#define virReportError(...) ((void)0)
static int captured_errno;
#define virReportSystemError(e, ...) (captured_errno = (e))
static int mode;
static int test_sysctlbyname(const char *name, void *out, size_t *length,
                             const void *newp, size_t newlen) {
  if (!strcmp(name, "vm.stats.vm.v_cache_count")) {
    if (mode == 1 || mode == 2) { errno = mode == 1 ? ENOENT : EACCES; return -1; }
    if (mode == 3) { if (*length < sizeof(unsigned int)) { errno=ENOMEM; return -1; }
      *(unsigned int *)out = 7; *length=sizeof(unsigned int); return 0; }
  }
  if (mode == 4 && !strcmp(name, "vm.stats.vm.v_free_count")) {
    errno=ENOENT; return -1;
  }
  return sysctlbyname(name, out, length, newp, newlen);
}
#define sysctlbyname test_sysctlbyname
'''
post=r'''
static void check(int ok, const char *msg) {
  if (!ok) { fprintf(stderr, "FAIL: %s (errno %d)\n", msg, captured_errno); exit(1); }
}
int main(void) {
  Stats out[4] = {{0}};
  int n=0;
  check(virHostMemGetStatsFreeBSD(out, &n)==0 && n==4, "field count");
  n=3; check(virHostMemGetStatsFreeBSD(out, &n)==-1, "bad count rejected");
  n=4; mode=0;
  check(virHostMemGetStatsFreeBSD(out, &n)==0, "native host sysctls");
  n=4; mode=1;
  check(virHostMemGetStatsFreeBSD(out, &n)==0, "missing optional cache");
  check(!strcmp(out[2].field, "cached") && out[2].value==0, "cache=0");
  check(!strcmp(out[0].field, "total") && out[0].value>0, "native total");
  check(!strcmp(out[1].field, "free"), "native free");
  check(!strcmp(out[3].field, "buffers"), "native buffers");
  mode=2; captured_errno=0;
  check(virHostMemGetStatsFreeBSD(out, &n)==-1 && captured_errno==EACCES, "cache permission denied");
  mode=3;
  check(virHostMemGetStatsFreeBSD(out, &n)==0, "cache present");
  check(out[2].value==7u*(unsigned long)getpagesize()/1024u, "cache unit");
  mode=4; captured_errno=0;
  check(virHostMemGetStatsFreeBSD(out, &n)==-1 && captured_errno==ENOENT, "required free missing");
  puts("all memory-stat cases passed");
  return 0;
}
'''
Path(sys.argv[2]).write_text(pre+function+post)
