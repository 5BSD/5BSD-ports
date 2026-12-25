--- tools/idf_py_actions/debug_ext.py.orig
+++ tools/idf_py_actions/debug_ext.py
@@ -186,6 +186,7 @@
 
     def post_debug(action: str, ctx: Context, args: PropertyDict, **kwargs: str) -> None:
         """Deal with asynchronous targets, such as openocd running in background"""
+        failed_target = None
         if kwargs['block'] == 1:
             for target in ['openocd', 'gdbgui']:
                 if target in processes and processes[target] is not None:
@@ -204,6 +205,8 @@
                         pos = f.tell()
                     if p.poll() is not None:
                         print(f'"{target}" exited with {p.poll()}')
+                        if p.returncode:
+                            failed_target = target
                         break
                     time.sleep(0.5)
             except KeyboardInterrupt:
@@ -212,6 +215,8 @@
             ensure_build_directory(args, ctx.info_name)  # initialize build context for hints
         _terminate_async_target('openocd')
         _terminate_async_target('gdbgui')
+        if failed_target is not None:
+            raise FatalError(f'Action "{failed_target}" failed', ctx)
 
     def get_project_desc(args: PropertyDict, ctx: Context) -> Any:
         desc_path = os.path.join(args.build_dir, 'project_description.json')
