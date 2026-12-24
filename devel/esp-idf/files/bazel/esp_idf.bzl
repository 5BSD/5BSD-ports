"""Local Bazel action for an installed 5BSD ESP-IDF SDK.

This action uses the installed native SDK and compiler as host tools. It is
marked for local execution without remote caching. Installed content is
tracked only when an optional host-state input is supplied. Other host inputs
remain untracked, and this is not a hermetic toolchain implementation.
"""

_RISCV_TARGETS = [
    "esp32c2", "esp32c3", "esp32c5", "esp32c6", "esp32c61",
    "esp32h2", "esp32h21", "esp32h4", "esp32p4", "esp32s31",
]

def _firmware_impl(ctx):
    if ctx.attr.target not in _RISCV_TARGETS:
        fail("unsupported ESP-IDF RISC-V target %r" % ctx.attr.target)
    for value, name in [(ctx.attr.sdk_path, "sdk_path"), (ctx.attr.toolchain_bin, "toolchain_bin"), (ctx.attr.python, "python"), (ctx.attr.tools_path, "tools_path")]:
        if not value.startswith("/"):
            fail("%s must be an absolute path" % name)
    if ctx.attr.python_site and not ctx.attr.python_site.startswith("/"):
        fail("python_site must be an absolute path when set")
    prefix = ctx.label.package + "/" if ctx.label.package else ""
    args = ctx.actions.args()
    args.add("--sdk", ctx.attr.sdk_path)
    args.add("--toolchain", ctx.attr.toolchain_bin)
    args.add("--tools-path", ctx.attr.tools_path)
    args.add("--python-site", ctx.attr.python_site)
    args.add("--target", ctx.attr.target)
    output = ctx.actions.declare_directory(ctx.label.name + ".firmware")
    args.add("--output", output.path)
    names = {}
    for src in ctx.files.srcs:
        short = src.short_path
        if not short.startswith(prefix) or short.startswith("../"):
            fail("source %s must belong to this package or its subdirectories" % short)
        rel = short[len(prefix):]
        if rel in names:
            fail("duplicate project path %s" % rel)
        names[rel] = True
        args.add("--source-file", src.path)
        args.add("--source-name", rel)
    if "CMakeLists.txt" not in names:
        fail("srcs must include the project's top-level CMakeLists.txt")
    ctx.actions.run(
        executable = ctx.attr.python,
        arguments = [ctx.file._runner.path, args],
        inputs = depset(ctx.files.srcs + [ctx.file._runner] + ([ctx.file.host_state] if ctx.file.host_state else [])),
        outputs = [output],
        mnemonic = "EspIdfFirmware",
        progress_message = "Building ESP-IDF firmware %{label}",
        execution_requirements = {"no-cache": "1", "no-remote": "1"},
    )
    return [DefaultInfo(files = depset([output]))]

esp_idf_firmware = rule(
    implementation = _firmware_impl,
    attrs = {
        "srcs": attr.label_list(allow_files = True, mandatory = True),
        "host_state": attr.label(allow_single_file = True),
        "target": attr.string(mandatory = True),
        "sdk_path": attr.string(default = "/usr/local/share/esp-idf"),
        "toolchain_bin": attr.string(default = "/usr/local/riscv32-esp-elf-idf61/bin"),
        "python": attr.string(default = "/usr/local/share/esp-idf-python/bin/python"),
        "tools_path": attr.string(default = "/usr/local/share/esp-idf-tools"),
        "python_site": attr.string(default = ""),
        "_runner": attr.label(default = Label("//:esp_idf_runner.py"), allow_single_file = True),
    },
)
