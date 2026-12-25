--- README.md.orig	1979-11-30 00:00:00 UTC
+++ README.md
@@ -1345,6 +1345,8 @@ $ curl 0:6070/
 
 You can specify the debug server address with the `DEBUG_HOST` and `DEBUG_PORT` environment variables. They currently default to `0.0.0.0` and `6070` respectively.
 
+The debug server has no authentication. Set `DEBUG_ENABLED` to `false` to run without it. The default is `true`.
+
 # Local Cache
 
 Ratelimit optionally uses [freecache](https://github.com/coocood/freecache) as its local caching layer, which stores the over-the-limit cache keys, and thus avoids reading the
