--- source/common/network/io_socket_handle_impl.cc.orig
+++ source/common/network/io_socket_handle_impl.cc
@@ -22,6 +22,19 @@
 
 namespace {
 
+#if defined(__APPLE__) || defined(__FreeBSD__)
+sockaddr_in6 ipv4MappedAddress(const sockaddr_in& address) {
+  sockaddr_in6 mapped{};
+  mapped.sin6_family = AF_INET6;
+  mapped.sin6_port = address.sin_port;
+  mapped.sin6_addr.s6_addr[10] = 0xff;
+  mapped.sin6_addr.s6_addr[11] = 0xff;
+  // Copy network-order bytes without depending on platform-specific in6_addr union members.
+  safeMemcpyUnsafeDst(&mapped.sin6_addr.s6_addr[12], &address.sin_addr);
+  return mapped;
+}
+#endif
+
 constexpr int messageTypeContainsIP() {
 #ifdef IP_RECVDSTADDR
   return IP_RECVDSTADDR;
@@ -190,10 +203,28 @@
   msghdr message;
   message.msg_name = reinterpret_cast<void*>(sock_addr);
   message.msg_namelen = address_base->sockAddrLen();
+#if defined(__APPLE__) || defined(__FreeBSD__)
+  sockaddr_in6 mapped_address{};
+  if (domain_ == AF_INET6 && !socket_v6only_ && sock_addr->sa_family == AF_INET) {
+    // Received IPv4-mapped peers are normalized to IPv4 internally. The kernel requires the
+    // destination sockaddr family to match the dual-stack socket at the syscall boundary.
+    mapped_address = ipv4MappedAddress(*reinterpret_cast<const sockaddr_in*>(sock_addr));
+    message.msg_name = &mapped_address;
+    message.msg_namelen = sizeof(mapped_address);
+  }
+#endif
   message.msg_iov = num_slices_to_write == 0 ? &empty_iov : iov.begin();
   message.msg_iovlen = num_slices_to_write == 0 ? 1 : num_slices_to_write;
   message.msg_flags = 0;
   auto& os_syscalls = Api::OsSysCallsSingleton::get();
+#ifdef IP_SENDSRCADDR
+  // The kernel rejects IP_SENDSRCADDR with EINVAL on a socket that is bound to one address. That
+  // address is the source of the datagram anyway.
+  if (self_ip != nullptr && self_ip->version() == Address::IpVersion::v4 &&
+      boundToSpecificAddress()) {
+    self_ip = nullptr;
+  }
+#endif
   if (self_ip == nullptr) {
     message.msg_control = nullptr;
     message.msg_controllen = 0;
@@ -201,9 +232,8 @@
     return sysCallResultToIoCallResult(result);
   } else {
     const size_t space_v6 = CMSG_SPACE(sizeof(in6_pktinfo));
-    const size_t space_v4 = CMSG_SPACE(sizeof(in_pktinfo));
+    const size_t space_v4 = CMSG_SPACE(sizeof(Ipv4SourceInfo));
 
-    // FreeBSD only needs in_addr size, but allocates more to unify code in two platforms.
     const size_t cmsg_space = (self_ip->version() == Address::IpVersion::v4) ? space_v4 : space_v6;
     // kSpaceForIp should be big enough to hold both IPv4 and IPv6 packet info.
     absl::FixedArray<char> cbuf(cmsg_space);
@@ -229,7 +259,7 @@
 #else
       cmsg->cmsg_type = IP_SENDSRCADDR;
       cmsg->cmsg_len = CMSG_LEN(sizeof(in_addr));
-      *(reinterpret_cast<struct in_addr*>(CMSG_DATA(cmsg))).s_addr = self_ip->ipv4()->address();
+      reinterpret_cast<in_addr*>(CMSG_DATA(cmsg))->s_addr = self_ip->ipv4()->address();
 #endif
     } else if (self_ip->version() == Address::IpVersion::v6) {
       cmsg->cmsg_len = CMSG_LEN(sizeof(in6_pktinfo));
@@ -248,6 +278,17 @@
   }
 }
 
+#ifdef IP_SENDSRCADDR
+bool IoSocketHandleImpl::boundToSpecificAddress() {
+  if (!bound_to_specific_address_.has_value()) {
+    const auto address = localAddress();
+    bound_to_specific_address_ = address.ok() && *address != nullptr &&
+                                 (*address)->ip() != nullptr && !(*address)->ip()->isAnyAddress();
+  }
+  return *bound_to_specific_address_;
+}
+#endif
+
 Address::InstanceConstSharedPtr
 IoSocketHandleImpl::getOrCreateEnvoyAddressInstance(sockaddr_storage ss, socklen_t ss_len) {
   if (!recent_received_addresses_) {
@@ -335,11 +376,11 @@
 
 std::optional<uint8_t> maybeGetTosFromHeader(const cmsghdr& cmsg) {
   if (
-#ifdef __APPLE__
+#if defined(__APPLE__) || defined(__FreeBSD__)
       (cmsg.cmsg_level == IPPROTO_IP && cmsg.cmsg_type == IP_RECVTOS) ||
 #else
       (cmsg.cmsg_level == IPPROTO_IP && cmsg.cmsg_type == IP_TOS) ||
-#endif // __APPLE__
+#endif
       (cmsg.cmsg_level == IPPROTO_IPV6 && cmsg.cmsg_type == IPV6_TCLASS)) {
     return maybeGetUnsignedIntFromHeader<uint8_t>(cmsg);
   }
