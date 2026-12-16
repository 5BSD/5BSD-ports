/*
 * burner: CPU load fixture for the Kubernetes limits-pod end-to-end.
 *
 *   burner [--threads N] [--duration S] [--mode busy|idle]
 *
 * busy (default): N threads spin forever (or for S seconds).
 * idle: the process sleeps instead (same exit behaviour).
 * SIGTERM and SIGINT stop it cleanly with status 0.  Prints one line to
 * stdout when the threads are running ("burner: ready threads=N") so a
 * test can tell the start from a failed exec.  No allocation after start,
 * no file or network access, no shell.
 */
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define MAX_THREADS 1024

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
	    "usage: burner [--threads N] [--duration S] [--mode busy|idle]\n");
	exit(2);
}

int
main(int argc, char **argv)
{
	unsigned long threads = 1, duration = 0;
	int idle = 0;
	static pthread_t tid[MAX_THREADS];
	struct sigaction sa;
	struct timespec start, now, ts;

	for (int i = 1; i < argc; i++) {
		const char *a = argv[i], *v;

		if (strcmp(a, "--threads") == 0 || strcmp(a, "--duration") == 0 ||
		    strcmp(a, "--mode") == 0) {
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
			} else if (strcmp(v, "idle") == 0) {
				idle = 1;
			} else if (strcmp(v, "busy") != 0) {
				usage();
			}
		} else {
			usage();
		}
	}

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

	printf("burner: ready threads=%lu mode=%s\n", idle ? 0UL : threads,
	    idle ? "idle" : "busy");
	fflush(stdout);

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
	return (0);
}
