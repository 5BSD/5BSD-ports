--- ocijail/mount.cpp.orig
+++ ocijail/mount.cpp
@@ -242,6 +242,140 @@
         app, root_path, root_path, fs::path{mount["destination"]}, 0);
 }
 
+// devfs cannot contain regular files. Keep a real nullfs file mount in a
+// read-only directory and expose it through a devfs symlink. In particular,
+// copying the source would lose writes to Kubernetes termination logs.
+void prepare_devfs_file_mounts(main_app& app,
+                              runtime_state& state,
+                              const fs::path& root_path,
+                              json& mounts) {
+    struct prior_mount {
+        fs::path destination;
+        std::string type;
+    };
+    std::vector<prior_mount> previous;
+    std::vector<std::pair<std::size_t, std::string>> files;
+    bool covers_root = false;
+    for (std::size_t i = 0; i < mounts.size(); ++i) {
+        const auto& mount = mounts[i];
+        fs::path requested{mount["destination"].get<std::string>()};
+        // Resolve the parent, not the final component: a devfs mount will
+        // replace image contents, and existing devices must not be followed.
+        auto parent = resolve_container_path_impl(
+            app, root_path, root_path, requested.parent_path(), 0);
+        auto destination = (parent / requested.filename()).lexically_normal();
+        auto type = mount.value("type", std::string{"nullfs"});
+        if (type == "bind") {
+            type = "nullfs";
+        }
+        auto resolved_mount = resolve_container_path(app, root_path, mount);
+        covers_root |= resolved_mount == root_path;
+        if (type == "nullfs" && fs::is_regular_file(mount["source"])) {
+            // The last covering mount wins, including a later parent mount
+            // that hides an earlier nested filesystem.
+            for (auto it = previous.rbegin(); it != previous.rend(); ++it) {
+                auto relative = destination.lexically_relative(it->destination);
+                if (!relative.empty() && relative != "." &&
+                    *relative.begin() != "..") {
+                    if (it->type == "devfs") {
+                        if (requested.filename().empty() ||
+                            requested.filename() == "." ||
+                            requested.filename() == "..") {
+                            throw std::runtime_error{"invalid devfs file mount destination"};
+                        }
+                        files.emplace_back(i, requested.string());
+                    }
+                    break;
+                }
+            }
+        }
+        previous.push_back({resolved_mount, type});
+    }
+    if (files.empty()) {
+        return;
+    }
+    if (covers_root) {
+        throw std::runtime_error{"devfs file mounts cannot be combined with a mount over the root"};
+    }
+
+    auto backing = state.get_state_dir() / "devfs-file-mounts";
+    if (!fs::create_directory(backing)) {
+        throw std::runtime_error{"devfs file mount backing directory already exists"};
+    }
+    fs::path mount_point;
+    try {
+        fs::permissions(backing, fs::perms::owner_all |
+                                   fs::perms::group_read | fs::perms::group_exec |
+                                   fs::perms::others_read | fs::perms::others_exec);
+        auto pattern = (root_path / ".ocijail-file-mounts.XXXXXX").string();
+        auto created = ::mkdtemp(pattern.data());
+        if (created == nullptr) {
+            throw std::system_error{errno, std::system_category(),
+                                    "creating devfs file mount point"};
+        }
+        mount_point = created;
+        auto container_directory = fs::path{"/"} / mount_point.filename();
+        json links = json::object();
+        auto planned = mounts;
+        for (std::size_t n = 0; n < files.size(); ++n) {
+            auto name = std::to_string(n);
+            std::ofstream placeholder;
+            placeholder.exceptions(std::ios::failbit | std::ios::badbit);
+            placeholder.open(backing / name);
+            placeholder.close();
+            auto destination = (container_directory / name).string();
+            planned[files[n].first]["destination"] = destination;
+            links[destination] = files[n].second;
+        }
+        planned.insert(planned.begin(), json{
+            {"type", "nullfs"}, {"source", backing.string()},
+            {"destination", container_directory.string()},
+            {"options", json::array({"ro"})}});
+        state["remove_on_unmount"].push_back(mount_point.string());
+        state["devfs_file_links"] = std::move(links);
+        mounts = std::move(planned);
+    } catch (...) {
+        // No mounts have been made yet. Remove only our private allocations.
+        std::error_code ignored;
+        if (!mount_point.empty()) {
+            fs::remove(mount_point, ignored);
+        }
+        fs::remove_all(backing, ignored);
+        throw;
+    }
+}
+
+static bool is_devfs_file_mount(runtime_state& state, const json& mount) {
+    return state.contains("devfs_file_links") &&
+           state["devfs_file_links"].contains(mount["destination"].get<std::string>());
+}
+
+static void create_devfs_file_link(main_app& app,
+                                  runtime_state& state,
+                                  const fs::path& root_path,
+                                  const json& mount,
+                                  const fs::path& destination) {
+    fs::path requested{state["devfs_file_links"]
+        [mount["destination"].get<std::string>()].get<std::string>()};
+    auto parent = resolve_container_path_impl(
+        app, root_path, root_path, requested.parent_path(), 0);
+    struct statfs info;
+    if (::statfs(parent.c_str(), &info) < 0) {
+        throw std::system_error{errno, std::system_category(), "checking devfs mount"};
+    }
+    if (std::string_view{info.f_fstypename} != "devfs") {
+        throw std::runtime_error{"file mount destination is no longer on devfs"};
+    }
+    auto link = parent / requested.filename();
+    // Unlike ordinary filesystems, devfs permits symlinks to cover devices.
+    // Reject every existing node, including dangling links, explicitly.
+    if (fs::symlink_status(link).type() != fs::file_type::not_found) {
+        throw std::system_error{EEXIST, std::system_category(),
+                                "devfs file mount destination already exists: " + link.string()};
+    }
+    fs::create_symlink(destination.lexically_relative(parent), link);
+}
+
 void apply_devfs_rule(const fs::path& destination, std::string_view rule) {
     std::vector<std::string> args;
     std::vector<char*> argv;
@@ -300,6 +434,35 @@
     fs::create_directory(path);
 }
 
+// State directories may contain read-only aliases or back nullfs mounts.
+// Never recurse through or remove them while those mounts are still present.
+void require_unmounted_tree(const fs::path& path, bool allow_root_mount) {
+    auto directory = fs::weakly_canonical(path);
+    struct statfs* mounts;
+    int count = ::getmntinfo(&mounts, MNT_NOWAIT);
+    if (count == 0) {
+        throw std::system_error{errno ? errno : EIO, std::system_category(),
+                                "reading mounts before cleanup"};
+    }
+    auto inside = [&](const fs::path& candidate) {
+        if (!candidate.is_absolute()) {
+            return false;
+        }
+        auto relative = candidate.lexically_normal().lexically_relative(directory);
+        return !relative.empty() && *relative.begin() != "..";
+    };
+    for (int i = 0; i < count; ++i) {
+        fs::path target{mounts[i].f_mntonname};
+        fs::path source{mounts[i].f_mntfromname};
+        if ((inside(target) &&
+             !(allow_root_mount && target.lexically_normal() == directory)) ||
+            inside(source)) {
+            throw std::runtime_error{"refusing cleanup of " + directory.string() +
+                                     ": still referenced by mount " + target.string()};
+        }
+    }
+}
+
 int do_mount(
     const std::vector<std::tuple<std::string, std::string>>& mount_opts,
     int mount_flags) {
@@ -357,7 +520,8 @@
                          runtime_state& state,
                          const fs::path& root_path,
                          bool prepare_only,
-                         const json& mount) {
+                         const json& mount,
+                         bool& action_completed) {
     auto destination = resolve_container_path(app, root_path, mount);
 
     std::string type = mount.contains("type") ? mount["type"] : "nullfs";
@@ -411,12 +575,20 @@
         return file_mount_supported;
     }
 
+    const bool devfs_file = is_devfs_file_mount(state, mount);
+    if (devfs_file) {
+        create_devfs_file_link(app, state, root_path, mount, destination);
+    }
+
     for (auto& entry : pseudo_opts) {
         std::get<0>(entry)->before_mount(destination, std::get<1>(entry));
     }
 
 retry:
     if (is_file_mount && !file_mount_supported) {
+        if (devfs_file) {
+            throw std::runtime_error{"devfs file mounts require kernel file-mount support"};
+        }
         // Mimic real file mounts by moving the original to a subdirectory if it
         // existed and copying the source
         if (destination_exists) {
@@ -452,6 +624,7 @@
         }
     }
 
+    action_completed = true;
     for (auto& entry : pseudo_opts) {
         std::get<0>(entry)->after_mount(destination, std::get<1>(entry));
     }
@@ -470,7 +643,8 @@
     bool is_file_mount =
         type == "nullfs" && fs::is_regular_file(mount["source"]);
 
-    if (is_file_mount && !file_mount_supported) {
+    if (is_file_mount && !file_mount_supported &&
+        !is_devfs_file_mount(state, mount)) {
         // Restore the saved path if it exists
         auto [_, save_path] = get_save_path(state, destination);
         if (fs::exists(save_path)) {
@@ -512,6 +686,7 @@
                    const json& mounts) {
     bool file_mount_supported = true;
     std::size_t mounted = 0;
+    bool action_completed = false;
 
     // Publish this before mounting anything. unmount_volumes() reads it back
     // out of the state and the rollback below runs before we would otherwise
@@ -526,15 +701,21 @@
                                                 state,
                                                 root_path,
                                                 prepare_only,
-                                                mount);
+                                                mount,
+                                                action_completed);
             state["file_mount_supported"] = file_mount_supported;
             mounted++;
+            action_completed = false;
         }
     } catch (const std::exception& e) {
         // Attempt to clean up whatever we managed to mount
         try {
-            unmount_volumes(app, state, root_path, mounts, mounted);
-        } catch (...) {
+            // Preparation creates placeholders, never mounts. A post-mount
+            // handler can throw after the current mount has already succeeded.
+            unmount_volumes(app, state, root_path, mounts,
+                            prepare_only ? 0 : mounted + (action_completed ? 1 : 0));
+        } catch (const std::exception& cleanup_error) {
+            app.log() << "mount rollback incomplete: " << cleanup_error.what();
         }
         throw;
     }
