#include "pid_map.h"
#include <assert.h>
#include <signal.h>
#include <stdio.h>
static void run_case(pid_t create, pid_t container) {
 volatile sig_atomic_t mutable_create = create, mutable_container = container;
 pid_t create_key = (pid_t)mutable_create, container_key;
 GHashTable *h = g_hash_table_new(pid_hash, pid_equal);
 g_hash_table_insert(h, &create_key, GINT_TO_POINTER(1));
 mutable_create = -1;
 assert(GPOINTER_TO_INT(g_hash_table_lookup(h, &create)) == 1);
 g_hash_table_remove(h, &create);
 container_key = (pid_t)mutable_container;
 g_hash_table_insert(h, &container_key, GINT_TO_POINTER(2));
 mutable_container = -1;
 assert(GPOINTER_TO_INT(g_hash_table_lookup(h, &container)) == 2);
 g_hash_table_remove(h, &container);
 assert(g_hash_table_size(h) == 0);
 g_hash_table_destroy(h);
}
int main(void) {
 run_case(100, 200); run_case(100, 100); run_case(0x1020304, 0x5060708);
 GHashTable *cache = g_hash_table_new_full(pid_hash, pid_equal, g_free, g_free);
 pid_t pid = 0x1020304, *key = g_new(pid_t, 1); int *status = g_new(int, 1);
 *key = pid; *status = 42; g_hash_table_insert(cache,key,status);
 assert(*(int *)g_hash_table_lookup(cache,&pid) == 42); g_hash_table_destroy(cache);
 printf("PASS distinct and reused PIDs, mutable globals, cached status; pid_t=%zu sig_atomic_t=%zu\n", sizeof(pid_t), sizeof(sig_atomic_t));
}
