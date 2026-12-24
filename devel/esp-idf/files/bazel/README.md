# Bazel ESP-IDF integration (development)

This local action invokes the installed ESP-IDF CMake/Ninja build for a
RISC-V firmware project. It is not a native Bazel C/C++ toolchain. The SDK,
Python packages, and compiler must first be installed and configured. A clean
package installation remains unverified. Hello-world firmware has built
through this action for all ten ESP-IDF 6.1.1 RISC-V targets using the staged
SDK, native compiler, and private host dependencies; image IDs and checksums
were verified. The target names are `esp32c2`, `esp32c3`, `esp32c5`,
`esp32c6`, `esp32c61`, `esp32h2`, `esp32h21`, `esp32h4`, `esp32p4`, and
`esp32s31`. H21 and H4 are preview targets. ESP-IDF 6.1.1 does not list an
`esp32p3` target; check the device's exact chip name before selecting P4.

With the SDK package installed, add the module from `/usr/local/share/esp-idf-bazel`:

```starlark
# MODULE.bazel
bazel_dep(name = "esp_idf_5bsd", version = "0.1.0")
local_path_override(module_name = "esp_idf_5bsd", path = "/usr/local/share/esp-idf-bazel")
```

```starlark
# BUILD.bazel, in an ESP-IDF project directory
load("@esp_idf_5bsd//:esp_idf.bzl", "esp_idf_firmware")

esp_idf_firmware(
    name = "firmware",
    srcs = glob(["CMakeLists.txt", "main/**", "components/**", "sdkconfig.defaults*"]),
    target = "esp32c3",
)
```

Include every project input in `srcs`; the action copies only declared files.
The target's output is a tree artifact containing the ESP-IDF build directory.
For a serial-connected board, list ports and identify the device, then flash
from the output directory (replace the device and chip with your board):

```sh
pyserial-ports -v
esptool --port /dev/cuaU0 chip-id
cd bazel-bin/firmware.firmware
esptool --chip esp32c3 --port /dev/cuaU0 write-flash @flash_args
```

`write-flash` writes the bootloader, partition table and application at the
addresses in `flash_args`. Device access may require appropriate permissions.
To use its generated GDB scripts, change to that output directory first;
their build-output paths are relative to that directory. Source
`gdbinit/symbols` to load the firmware symbols. The full `gdbinit/gdbinit`
also attempts to connect to an OpenOCD server and continue the target.
The action's `sdk_path`, `toolchain_bin`, `python`, `python_site`, and
`tools_path` attributes can select the installed local tools. By default the
SDK-installed interpreter is used, and the private Python path
is derived from the SDK location and selected Python version; `python_site` overrides it. ESP-IDF's Python checker also needs its
constraints file and Python dependencies installed at those locations. ESP32-H21
and ESP32-H4 are preview targets in ESP-IDF 6.1.1.

The SDK, compiler, Python environment and host programs are absolute-path host
inputs. Without the optional host-state input below, Bazel does not track them
and may reuse a local incremental result; run `bazel clean` after they change.
It is intended for local builds and is not hermetic. ESP-IDF component manager behavior and network access are not yet constrained by this
prototype. Avoid relying on it for reproducible or offline builds until those
inputs are packaged and tracked. Never use Linux binaries as native 5BSD tools.

## Tracking selected installed inputs

The rule can track selected installed trees through a local Bazel repository.
Add this to `MODULE.bazel` (choose the actual SDK and compiler directories):

```starlark
idf_host_state = use_repo_rule("@esp_idf_5bsd//:host_state.bzl", "host_state_repository")
idf_host_state(
    name = "idf_installed_inputs",
    roots = ["/usr/local/share/esp-idf", "/usr/local/riscv32-esp-elf-idf61"],
    python = "/usr/local/bin/python3.12",
)
```

Add `host_state = "@idf_installed_inputs//:state.txt"` to `esp_idf_firmware`.
Bazel watches the listed directory trees and fingerprints their contents,
including symlink targets; a change to those inputs causes the action to run
again. The Python executable is also tracked. The fingerprint rejects broken
links, directory cycles and special files rather than silently omitting them.
Scanning large trees can take time. List directories containing all other host
inputs as well, including the Python environment, host tools and their data
and libraries. The example only covers the SDK and target compiler. Changes
outside the listed trees remain untracked: run `bazel clean` after those
changes. Bazel may not notice permission- or ownership-only changes in a
watched tree. After those changes run `bazel shutdown` before building again;
the local repository is then re-evaluated. This mechanism does not make the
build hermetic or prevent inputs changing during an action.
