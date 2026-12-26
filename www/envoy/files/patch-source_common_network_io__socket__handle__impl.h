--- source/common/network/io_socket_handle_impl.h.orig
+++ source/common/network/io_socket_handle_impl.h
@@ -19,6 +19,13 @@
 namespace Envoy {
 namespace Network {
 
+// Payload of the control message that selects the source address of an IPv4 datagram.
+#ifdef IP_SENDSRCADDR
+using Ipv4SourceInfo = in_addr;
+#else
+using Ipv4SourceInfo = in_pktinfo;
+#endif
+
 using QuicEnvoyAddressPair = std::pair<quic::QuicSocketAddress, Address::InstanceConstSharedPtr>;
 
 /**
@@ -105,7 +112,7 @@
   // The minimum cmsg buffer size to filled in destination address, packets dropped and gso
   // size when receiving a packet. It is possible for a received packet to contain both IPv4
   // and IPV6 addresses.
-  const size_t cmsg_space_{CMSG_SPACE(sizeof(int)) + CMSG_SPACE(sizeof(struct in_pktinfo)) +
+  const size_t cmsg_space_{CMSG_SPACE(sizeof(int)) + CMSG_SPACE(sizeof(Ipv4SourceInfo)) +
                            CMSG_SPACE(sizeof(struct in6_pktinfo)) + CMSG_SPACE(sizeof(uint16_t))};
 
   size_t addressCacheMaxSize() const { return address_cache_max_capacity_; }
@@ -128,6 +135,14 @@
   // Only non-null if address_cache_max_capacity_ is greater than 0.
   std::optional<std::vector<QuicEnvoyAddressPair>> recent_received_addresses_ = std::nullopt;
 
+#ifdef IP_SENDSRCADDR
+  // Whether the socket is bound to one local address. The answer is kept, so the first call must
+  // come after bind().
+  bool boundToSpecificAddress();
+
+  std::optional<bool> bound_to_specific_address_;
+#endif
+
   // For testing and benchmarking non-public methods.
   friend class IoSocketHandleImplTestWrapper;
 };
