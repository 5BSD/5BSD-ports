--- main.cpp.orig
+++ main.cpp
@@ -10296,7 +10296,7 @@
                                     fos << bus_device_string(std::get<1>(d), std::get<0>(d)) << description << "\n";
                                 }
                             };
-    #if defined(__linux__) || defined(__APPLE__)
+    #if defined(__linux__) || defined(__APPLE__) || defined(__FreeBSD__)
                             printer(dr_vidpid_bootrom_cant_connect,
                                     " appears to be in BOOTSEL mode, but picotool was unable to connect. Maybe try 'sudo' or check your permissions.");
                             printer(dr_vidpid_stdio_usb_cant_connect,
