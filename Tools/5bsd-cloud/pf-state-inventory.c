/* SPDX-License-Identifier: BSD-2-Clause */
/* Read-only lab collector. Build against the target 5BSD PF headers.
 * This program has no state deletion, import, configuration, or write ioctl.
 * No claim is made that an enumeration is atomic with ruleset replacement.
 */
#include <sys/types.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/tree.h>
#include <sys/endian.h>
#include <net/if.h>
#include <netinet/in.h>
#include <net/pfvar.h>
#include <arpa/inet.h>
#include <err.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define MAX_STATES 65536U
#define INITIAL_STATES 1024U

static void
json_string(const char *s, size_t len)
{
 size_t i;
 unsigned char ch;
 putchar('"');
 for (i = 0; i < len; i++) {
  ch = (unsigned char)s[i];
  if (ch == '"' || ch == '\\')
   printf("\\%c", ch);
  else if (ch < 0x20 || ch >= 0x7f)
   printf("\\u%04x", (unsigned)ch);
  else
   putchar(ch);
 }
 putchar('"');
}

static void
print_address(const struct pf_addr *address, sa_family_t family)
{
 char buf[INET6_ADDRSTRLEN];
 if ((family != AF_INET && family != AF_INET6) ||
     inet_ntop(family, address, buf, sizeof(buf)) == NULL) {
  printf("null");
  return;
 }
 json_string(buf, strlen(buf));
}

static void
print_key(const struct pfsync_state_key *key)
{
 int family = key->af == AF_INET ? 4 : key->af == AF_INET6 ? 6 : 0;
 printf("{\"family\":%d,\"raw_family\":%u,\"rdomain\":%u,\"addresses\":[",
     family, (unsigned)key->af, (unsigned)ntohs(key->rdomain));
 print_address(&key->addr[0], key->af);
 putchar(',');
 print_address(&key->addr[1], key->af);
 printf("],\"ports\":[%u,%u]}", (unsigned)ntohs(key->port[0]),
     (unsigned)ntohs(key->port[1]));
}

static void
print_state(const struct pfsync_state *state)
{
 /* Copy packed fields before passing pointers or using integer conversion. */
 struct pfsync_state_key wire, stack;
 uint64_t id;
 uint32_t creator, creation, expire;
 const char *direction;
 memcpy(&id, &state->id, sizeof(id));
 memcpy(&creator, &state->creatorid, sizeof(creator));
 memcpy(&creation, &state->creation, sizeof(creation));
 memcpy(&expire, &state->expire, sizeof(expire));
 memcpy(&wire, &state->key[PF_SK_WIRE], sizeof(wire));
 memcpy(&stack, &state->key[PF_SK_STACK], sizeof(stack));
 direction = state->direction == PF_IN ? "in" :
     state->direction == PF_OUT ? "out" : "unknown";
 printf("{\"id\":\"%016" PRIx64 "\",\"creator_id\":\"%08" PRIx32
     "\",\"protocol\":%u,\"direction\":\"%s\",\"interface\":",
     be64toh(id), ntohl(creator), (unsigned)state->proto, direction);
 json_string(state->ifname, strnlen(state->ifname, sizeof(state->ifname)));
 printf(",\"age_seconds\":%u,\"expires_in_seconds\":%u,\"timeout_class\":%u",
     (unsigned)ntohl(creation), (unsigned)ntohl(expire),
     (unsigned)state->timeout);
 printf(",\"wire\":");
 print_key(&wire);
 printf(",\"stack\":");
 print_key(&stack);
 putchar('}');
}

int
main(int argc, char **argv)
{
 struct pfioc_states request;
 struct pfsync_state *states;
 struct stat status;
 struct timespec started, finished;
 size_t capacity = INITIAL_STATES, count, i;
 int fd;
 (void)argv;
 if (argc != 1)
  errx(2, "no arguments; inventory only, fixed /dev/pf");
 fd = open("/dev/pf", O_RDONLY | O_CLOEXEC);
 if (fd == -1)
  err(1, "open /dev/pf read-only");
 if (fstat(fd, &status) == -1)
  err(1, "fstat /dev/pf");
 if (!S_ISCHR(status.st_mode))
  errx(1, "/dev/pf is not a character device");
 if (clock_gettime(CLOCK_MONOTONIC, &started) == -1)
  err(1, "clock_gettime start");
 states = NULL;
 for (;;) {
  free(states);
  states = calloc(capacity, sizeof(*states));
  if (states == NULL)
   err(1, "allocate bounded state inventory");
  memset(&request, 0, sizeof(request));
  request.ps_len = capacity * sizeof(*states);
  request.ps_states = states;
  if (ioctl(fd, DIOCGETSTATES, &request) == -1)
   err(1, "DIOCGETSTATES");
  if (request.ps_len > capacity * sizeof(*states) ||
      request.ps_len % sizeof(*states) != 0)
   errx(1, "invalid state inventory length");
  count = request.ps_len / sizeof(*states);
  if (count < capacity)
   break;
  if (capacity == MAX_STATES)
   errx(1, "state inventory may be truncated at %u records", MAX_STATES);
  capacity *= 2;
 }
 if (close(fd) == -1)
  err(1, "close /dev/pf");
 if (clock_gettime(CLOCK_MONOTONIC, &finished) == -1)
  err(1, "clock_gettime finish");
 /* Emit nothing until a non-full, valid enumeration has been obtained. */
 printf("{\"schema_version\":1,\"collector\":\"5bsd-pf-state-inventory-v1\","
     "\"complete\":true,\"atomic_with_rules\":false,\"record_size\":%zu,"
     "\"collection_started\":{\"seconds\":%jd,\"nanoseconds\":%ld},"
     "\"collection_finished\":{\"seconds\":%jd,\"nanoseconds\":%ld},"
     "\"clock\":\"guest-monotonic\",\"states\":[", sizeof(*states),
     (intmax_t)started.tv_sec, started.tv_nsec,
     (intmax_t)finished.tv_sec, finished.tv_nsec);
 for (i = 0; i < count; i++) {
  if (i != 0)
   putchar(',');
  print_state(&states[i]);
 }
 puts("]}");
 free(states);
 if (fflush(stdout) == EOF || ferror(stdout))
  err(1, "write inventory");
 return (0);
}
