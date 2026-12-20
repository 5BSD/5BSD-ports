--- nova/api/openstack/wsgi_app.py.orig
+++ nova/api/openstack/wsgi_app.py
@@ -105,8 +105,10 @@
 
     # NOTE(gibi): sys.argv is set by the wsgi runner e.g. uwsgi sets it based
     # on the --pyargv parameter of the uwsgi binary
+    # 5BSD: under gunicorn sys.argv is gunicorn's own command line, which
+    # oslo.config would reject; read only the configuration files.
     config.parse_args(
-        sys.argv,
+        sys.argv[:1],
         default_config_files=conf_files,
         prog=prog)
 
