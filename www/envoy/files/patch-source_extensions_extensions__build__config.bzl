--- source/extensions/extensions_build_config.bzl.orig
+++ source/extensions/extensions_build_config.bzl
@@ -575,7 +575,8 @@
     # getaddrinfo DNS resolver extension can be used when the system resolver is desired (e.g., Android)
     "envoy.network.dns_resolver.getaddrinfo":          "//source/extensions/network/dns_resolver/getaddrinfo:config",
     # Hickory DNS resolver extension uses a Rust-based DNS library with support for DoT, DoH, and `DNSSEC`.
-    "envoy.network.dns_resolver.hickory":              "//source/extensions/network/dns_resolver/hickory:config",
+    # 5BSD: not built; it needs a Rust toolchain and crate_universe, which have no FreeBSD host support in rules_rust.
+    # "envoy.network.dns_resolver.hickory":            "//source/extensions/network/dns_resolver/hickory:config",
 
     #
     # Socket interfaces
