--- flow/Platform.actor.cpp.orig
+++ flow/Platform.actor.cpp
@@ -151,7 +151,6 @@
 #include <sys/fcntl.h>
 /* Needed for network info */
 #include <net/if.h>
-#include <net/if_mib.h>
 #include <net/if_var.h>
 #include <netinet/in.h>
 #include <netinet/tcp.h>
@@ -334,7 +333,7 @@
 		throw platform_error();
 	}
 
-	rssize = (uint64_t)procstk.ki_rssize;
+	rssize = (uint64_t)procstk.ki_rssize * getpagesize();
 
 	return rssize;
 #elif defined(_WIN32)
@@ -394,7 +393,7 @@
 		throw platform_error();
 	}
 
-	vmsize = (uint64_t)procstk.ki_size >> PAGE_SHIFT;
+	vmsize = (uint64_t)procstk.ki_size;
 
 	return vmsize;
 #elif defined(_WIN32)
@@ -990,29 +989,13 @@
 		TraceEvent(SevError, "GetNetworkTrafficError").GetLastError();
 		throw platform_error();
 	}
-
-	int if_count, i;
-	int mib[6];
-	size_t ifmiblen;
-	struct ifmibdata ifmd;
-
-	mib[0] = CTL_NET;
-	mib[1] = PF_LINK;
-	mib[2] = NETLINK_GENERIC;
-	mib[3] = IFMIB_IFDATA;
-	mib[4] = IFMIB_IFCOUNT;
-	mib[5] = IFDATA_GENERAL;
-
-	ifmiblen = sizeof(ifmd);
 
-	for (i = 1; i <= if_count; i++) {
-		mib[4] = i;
-
-		sysctl(mib, 6, &ifmd, &ifmiblen, (void*)0, 0);
-
-		if (!strcmp(ifmd.ifmd_name, ifa_name)) {
-			bytesSent = ifmd.ifmd_data.ifi_obytes;
-			bytesReceived = ifmd.ifmd_data.ifi_ibytes;
+	for (struct ifaddrs* iter = interfaces; iter; iter = iter->ifa_next) {
+		if (iter->ifa_addr && iter->ifa_addr->sa_family == AF_LINK && iter->ifa_data &&
+		    !strcmp(iter->ifa_name, ifa_name)) {
+			const struct if_data* data = static_cast<const struct if_data*>(iter->ifa_data);
+			bytesSent = data->ifi_obytes;
+			bytesReceived = data->ifi_ibytes;
 			break;
 		}
 	}
@@ -1088,22 +1071,19 @@
 	}
 
 	static struct statinfo dscur;
-	double etime;
-	struct timespec ts;
 	static int num_devices;
 
 	kvm_t* kd = nullptr;
-
-	etime = ts.tv_nsec * 1e-6;
-	;
 
 	int dn;
 	u_int64_t total_transfers_read, total_transfers_write;
-	u_int64_t total_blocks_read, total_blocks_write;
+	u_int64_t total_bytes_read, total_bytes_write;
 	u_int64_t queue_len;
-	long double ms_per_transaction;
+	long double busy_seconds;
 
-	dscur.dinfo = (struct devinfo*)calloc(1, sizeof(struct devinfo));
+	// devstat_getdevs() keeps its buffer in dinfo and reuses it.
+	if (dscur.dinfo == nullptr)
+		dscur.dinfo = (struct devinfo*)calloc(1, sizeof(struct devinfo));
 	if (dscur.dinfo == nullptr) {
 		TraceEvent(SevError, "GetDiskStatisticsStatError").GetLastError();
 		throw platform_error();
@@ -1120,17 +1100,17 @@
 
 		if (devstat_compute_statistics(&dscur.dinfo->devices[dn],
 		                               nullptr,
-		                               etime,
-		                               DSM_MS_PER_TRANSACTION,
-		                               &ms_per_transaction,
+		                               0,
+		                               DSM_TOTAL_BUSY_TIME,
+		                               &busy_seconds,
 		                               DSM_TOTAL_TRANSFERS_READ,
 		                               &total_transfers_read,
 		                               DSM_TOTAL_TRANSFERS_WRITE,
 		                               &total_transfers_write,
-		                               DSM_TOTAL_BLOCKS_READ,
-		                               &total_blocks_read,
-		                               DSM_TOTAL_BLOCKS_WRITE,
-		                               &total_blocks_write,
+		                               DSM_TOTAL_BYTES_READ,
+		                               &total_bytes_read,
+		                               DSM_TOTAL_BYTES_WRITE,
+		                               &total_bytes_write,
 		                               DSM_QUEUE_LENGTH,
 		                               &queue_len,
 		                               DSM_NONE) != 0) {
@@ -1139,11 +1119,12 @@
 		}
 
 		currentIOs += queue_len;
-		IOMilliSecs += (u_int64_t)ms_per_transaction;
+		IOMilliSecs += (u_int64_t)(busy_seconds * 1000);
 		reads += total_transfers_read;
 		writes += total_transfers_write;
-		writeSectors += total_blocks_read;
-		readSectors += total_blocks_write;
+		// Sectors are 512 bytes here, as in /proc/diskstats, whatever the device's block size is.
+		writeSectors += total_bytes_write / 512;
+		readSectors += total_bytes_read / 512;
 	}
 }
 
@@ -1980,6 +1961,9 @@
 }
 
 std::vector<std::string> getEnvironmentKnobOptions() {
+#if defined(__FreeBSD__)
+	extern char** environ;
+#endif
 	constexpr const size_t ENVKNOB_PREFIX_LEN = sizeof(ENVIRONMENT_KNOB_OPTION_PREFIX) - 1;
 	std::vector<std::string> knobOptions;
 #if defined(_WIN32)
@@ -1995,7 +1979,7 @@
 	}
 #else
 	char** e = nullptr;
-#ifdef __linux__
+#if defined(__linux__) || defined(__FreeBSD__)
 	e = environ;
 #elif defined(__APPLE__)
 	e = *_NSGetEnviron();
