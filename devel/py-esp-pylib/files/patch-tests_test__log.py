--- tests/test_log.py.orig
+++ tests/test_log.py
@@ -1379,7 +1379,9 @@
         with pytest.raises(TypeError):
             logger.set_console_options(theme='dracula')
 
-    def test_highlight_enables_auto_highlighting(self):
+    def test_highlight_enables_auto_highlighting(self, monkeypatch):
+        monkeypatch.setenv("TERM", "xterm-256color")
+        monkeypatch.delenv("NO_COLOR", raising=False)
         EspLog._reset()
         logger = EspLog()
         logger.set_console_options(highlight=True, force_terminal=True)
