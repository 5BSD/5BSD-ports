/*
 * burner: CPU load fixture for the Kubernetes limits-pod end-to-end.
 *
 *   burner [--threads N] [--duration S] [--mode busy|idle]
 *          [--memory-mib N] [--memory-kind anon|tmpfs] [--memory-dir DIR]
 *
 * busy (default): N threads spin forever (or for S seconds).
 * idle: the process sleeps instead (same exit behaviour).
 * SIGTERM and SIGINT stop it cleanly with status 0.  Prints one line to
 * stdout when the workload is ready.  Optional memory mode touches every
 * page of an anonymous mapping or an unlinked file in a mounted tmpfs, then
 * holds the mapping until signalled or its duration expires.  The tmpfs mode
 * is for the Kubernetes memory-backed emptyDir qualification.
 */
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define MAX_THREADS 1024
#define MAX_MEMORY_MIB 512

static volatile sig_atomic_t stop_requested;
static volatile int stop_threads;
static volatile unsigned long sink;

static void
on_signal(int sig)
{
	(void)sig;
	stop_requested = 1;
}

static void *
spin(void *arg)
{
	unsigned long x = (unsigned long)(uintptr_t)arg + 1;

	while (!stop_threads) {
		for (int i = 0; i < 100000; i++)
			x = x * 6364136223846793005UL + 1442695040888963407UL;
		sink = x;
	}
	return (NULL);
}

static int
parse_uint(const char *s, unsigned long max, unsigned long *out)
{
	char *end;
	unsigned long v;

	if (*s < '0' || *s > '9')
		return (-1);
	errno = 0;
	v = strtoul(s, &end, 10);
	if (errno != 0 || *end != '\0' || v > max)
		return (-1);
	*out = v;
	return (0);
}

static void
usage(void)
{
	fprintf(stderr,
	    "usage: burner [--threads N] [--duration S] [--mode busy|idle] "
	    "[--memory-mib N [--memory-kind anon|tmpfs] [--memory-dir DIR]] "
	    "[--memory-delay-ms N]\n");
	exit(2);
}

static void *
hold_memory(unsigned long mib, int tmpfs, const char *dir)
{
	char path[1024];
	volatile unsigned char *p;
	long pagesize;
	size_t len;
	int fd = -1;
	void *mem;

	if (mib == 0)
		return (NULL);
	len = (size_t)mib * 1024 * 1024;
	if (tmpfs) {
		if (snprintf(path, sizeof(path), "%s/%s", dir,
		    "burner-memory-XXXXXX") >= (int)sizeof(path)) {
			fprintf(stderr, "burner: memory path too long\n");
			exit(1);
		}
		fd = mkstemp(path);
		if (fd == -1 || ftruncate(fd, (off_t)len) == -1) {
			perror("burner: create tmpfs memory file");
			if (fd != -1) {
				close(fd);
				unlink(path);
			}
			exit(1);
		}
		mem = mmap(NULL, len, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
		if (mem == MAP_FAILED) {
			perror("burner: mmap tmpfs memory file");
			close(fd);
			unlink(path);
			exit(1);
		}
		if (unlink(path) == -1) {
			perror("burner: unlink tmpfs memory file");
			munmap(mem, len);
			close(fd);
			exit(1);
		}
		close(fd);
	} else {
		mem = mmap(NULL, len, PROT_READ | PROT_WRITE,
		    MAP_PRIVATE | MAP_ANON, -1, 0);
		if (mem == MAP_FAILED) {
			perror("burner: mmap anonymous memory");
			exit(1);
		}
	}

	pagesize = sysconf(_SC_PAGESIZE);
	if (pagesize <= 0) {
		fprintf(stderr, "burner: invalid page size\n");
		munmap(mem, len);
		exit(1);
	}
	p = mem;
	for (size_t off = 0; off < len; off += (size_t)pagesize)
		p[off] = (unsigned char)(off / (size_t)pagesize);
	return (mem);
}

int
main(int argc, char **argv)
{
	unsigned long threads = 1, duration = 0, memory_mib = 0;
	unsigned long memory_delay_ms = 0;
	int idle = 0, memory_tmpfs = 0, memory_kind_set = 0;
	int memory_dir_set = 0;
	const char *memory_dir = "/dev/shm";
	static pthread_t tid[MAX_THREADS];
	struct sigaction sa;
	struct timespec start, now, ts;
	void *memory;

	for (int i = 1; i < argc; i++) {
		const char *a = argv[i], *v;

		if (strcmp(a, "--threads") == 0 || strcmp(a, "--duration") == 0 ||
		    strcmp(a, "--mode") == 0 || strcmp(a, "--memory-mib") == 0 ||
		    strcmp(a, "--memory-delay-ms") == 0 ||
		    strcmp(a, "--memory-kind") == 0 || strcmp(a, "--memory-dir") == 0) {
			if (i + 1 >= argc)
				usage();
			v = argv[++i];
			if (strcmp(a, "--threads") == 0) {
				if (parse_uint(v, MAX_THREADS, &threads) != 0 ||
				    threads < 1)
					usage();
			} else if (strcmp(a, "--duration") == 0) {
				if (parse_uint(v, 31536000UL, &duration) != 0)
					usage();
			} else if (strcmp(a, "--memory-mib") == 0) {
				if (parse_uint(v, MAX_MEMORY_MIB, &memory_mib) != 0 ||
				    memory_mib == 0)
					usage();
			} else if (strcmp(a, "--memory-delay-ms") == 0) {
				if (parse_uint(v, 60000UL, &memory_delay_ms) != 0)
					usage();
			} else if (strcmp(a, "--memory-kind") == 0) {
				if (strcmp(v, "anon") == 0)
					memory_tmpfs = 0;
				else if (strcmp(v, "tmpfs") == 0)
					memory_tmpfs = 1;
				else
					usage();
				memory_kind_set = 1;
			} else if (strcmp(a, "--memory-dir") == 0) {
				memory_dir = v;
				memory_dir_set = 1;
			} else if (strcmp(v, "idle") == 0) {
				idle = 1;
			} else if (strcmp(v, "busy") != 0) {
				usage();
			}
		} else {
			usage();
		}
	}
	if ((memory_kind_set || memory_dir_set || memory_delay_ms != 0) &&
	    memory_mib == 0)
		usage();
	if (!memory_tmpfs && memory_dir_set)
		usage();
	memory = NULL;

	memset(&sa, 0, sizeof(sa));
	sa.sa_handler = on_signal;
	sigemptyset(&sa.sa_mask);
	if (sigaction(SIGTERM, &sa, NULL) != 0 ||
	    sigaction(SIGINT, &sa, NULL) != 0) {
		perror("sigaction");
		return (1);
	}

	unsigned long started = 0;
	if (!idle) {
		sigset_t all, old;

		/* Worker threads must not take the signals: block, create, restore. */
		sigfillset(&all);
		pthread_sigmask(SIG_BLOCK, &all, &old);
		for (; started < threads; started++) {
			int e = pthread_create(&tid[started], NULL, spin,
			    (void *)(uintptr_t)started);
			if (e != 0) {
				fprintf(stderr, "burner: pthread_create: %s\n",
				    strerror(e));
				stop_threads = 1;
				for (unsigned long j = 0; j < started; j++)
					pthread_join(tid[j], NULL);
				return (1);
			}
		}
		pthread_sigmask(SIG_SETMASK, &old, NULL);
	}

	printf("burner: ready threads=%lu mode=%s memory_mib=%lu memory_kind=%s\n",
	    idle ? 0UL : threads, idle ? "idle" : "busy", memory_mib,
	    memory_tmpfs ? "tmpfs" : "anon");
	fflush(stdout);
	if (memory_delay_ms != 0) {
		ts.tv_sec = memory_delay_ms / 1000;
		ts.tv_nsec = (long)(memory_delay_ms % 1000) * 1000000L;
		while (!stop_requested && nanosleep(&ts, &ts) == -1 && errno == EINTR)
			;
	}
	if (!stop_requested)
		memory = hold_memory(memory_mib, memory_tmpfs, memory_dir);

	clock_gettime(CLOCK_MONOTONIC, &start);
	while (!stop_requested) {
		if (duration != 0) {
			clock_gettime(CLOCK_MONOTONIC, &now);
			long long el = (long long)(now.tv_sec - start.tv_sec) *
			    1000000000LL + (now.tv_nsec - start.tv_nsec);
			if (el >= (long long)duration * 1000000000LL)
				break;
		}
		ts.tv_sec = 0;
		ts.tv_nsec = 50 * 1000 * 1000;
		nanosleep(&ts, NULL);	/* interrupted by signals: rechecked */
	}

	stop_threads = 1;
	for (unsigned long j = 0; j < started; j++)
		pthread_join(tid[j], NULL);
	if (memory != NULL)
		munmap(memory, (size_t)memory_mib * 1024 * 1024);
	return (0);
}
