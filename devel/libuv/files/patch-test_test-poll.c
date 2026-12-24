--- test/test-poll.c.orig
+++ test/test-poll.c
@@ -712,11 +712,25 @@
 TEST_IMPL(poll_nested_kqueue) {
   uv_poll_t poll_handle;
   int fd;
+#ifdef __FreeBSD__
+  struct kevent event;
+  struct timespec timeout = {0, 0};
+#endif
 
   fd = kqueue();
   ASSERT_NE(fd, -1);
 
+#ifdef __FreeBSD__
+  EV_SET(&event, 1, EVFILT_USER, EV_ADD | EV_CLEAR, 0, 0, NULL);
+  ASSERT_OK(kevent(fd, &event, 1, NULL, 0, NULL));
+  EV_SET(&event, 1, EVFILT_USER, 0, NOTE_TRIGGER, 0, NULL);
+  ASSERT_OK(kevent(fd, &event, 1, NULL, 0, NULL));
+#endif
   ASSERT_OK(uv_poll_init(uv_default_loop(), &poll_handle, fd));
+#ifdef __FreeBSD__
+  /* The kqueue identification in uv_poll_init must not consume events. */
+  ASSERT_EQ(1, kevent(fd, NULL, 0, &event, 1, &timeout));
+#endif
   ASSERT_OK(uv_poll_start(&poll_handle, UV_READABLE, (uv_poll_cb) abort));
   ASSERT_NE(0, uv_run(uv_default_loop(), UV_RUN_NOWAIT));
 
