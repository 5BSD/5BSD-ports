#include <sys/types.h>
#include <sys/wait.h>
#include <errno.h>
static pid_t next_pid;
static pid_t fake_waitpid(pid_t pid, int *status, int flags) {
 (void)pid; (void)flags; *status = 42; pid_t p = next_pid; next_pid = 0; return p;
}
#define waitpid fake_waitpid
#include "ctr_exit.c"
#undef waitpid
log_level_t log_level;
gboolean use_syslog;
char *log_cid;
GMainLoop *main_loop;
int container_status;
static int seen;
static void runtime_cb(GPid pid, int status, gpointer unused) {
 (void)pid; (void)unused; if (status == 42) seen = 1; create_pid = -1;
}
static void container_cb(GPid pid, int status, gpointer unused) {
 (void)pid; (void)unused; if (status == 42) seen = 2; container_pid = -1;
}
int main(void) {
 GHashTable *h = g_hash_table_new(pid_hash,pid_equal);
 GHashTable *cache = g_hash_table_new_full(pid_hash,pid_equal,g_free,g_free);
 pid_t key = 123, other = 456;
 create_pid = key; g_hash_table_insert(h, &key, runtime_cb);
 next_pid = key; check_child_processes(h, cache);
 if (seen != 1 || create_pid != -1 || g_hash_table_size(h) != 0) return 1;
 container_pid = key; g_hash_table_insert(h, &key, container_cb);
 next_pid = key; check_child_processes(h, cache);
 if (seen != 2 || container_pid != -1 || g_hash_table_size(h) != 0) return 2;
 next_pid = other; check_child_processes(h, cache);
 int *status = g_hash_table_lookup(cache, &other);
 if (!status || *status != 42) return 3;
 g_hash_table_destroy(cache); g_hash_table_destroy(h);
 puts("PASS actual child dispatch, callback mutation, reused PID, unknown-child cache");
 return 0;
}
