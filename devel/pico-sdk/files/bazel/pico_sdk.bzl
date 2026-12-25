"""Local Pico 2 CMake action with optional installed-input tracking."""

def _firmware_impl(ctx):
    if ctx.attr.board not in ["pico2", "pico2_w"]:
        fail("board must be pico2 or pico2_w")
    if ctx.attr.platform not in ["rp2350-riscv", "rp2350-arm-s"]:
        fail("platform must be rp2350-riscv or rp2350-arm-s")
    for value, name in [(ctx.attr.sdk_path, "sdk_path"), (ctx.attr.toolchain_bin, "toolchain_bin"), (ctx.attr.cmake, "cmake"), (ctx.attr.ninja, "ninja"), (ctx.attr.host_prefix, "host_prefix"), (ctx.attr.python, "python")]:
        if not value.startswith("/"):
            fail("%s must be an absolute path" % name)
    if ctx.attr.platform == "rp2350-riscv" and ctx.attr.triple == "riscv32-esp-elf":
        fail("riscv32-esp-elf selects an incompatible default Pico 2 multilib")
    if not ctx.attr.triple or "/" in ctx.attr.triple or ".." in ctx.attr.triple:
        fail("triple must be a compiler prefix, not a path")
    prefix = ctx.label.package + "/" if ctx.label.package else ""
    args = ctx.actions.args()
    for name in ["sdk_path", "toolchain_bin", "cmake", "ninja", "host_prefix", "board", "platform", "triple"]:
        args.add("--" + name.replace("_", "-"), getattr(ctx.attr, name))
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
        mnemonic = "Pico2Firmware",
        progress_message = "Building Pico 2 firmware %{label}",
        execution_requirements = {"no-cache": "1", "no-remote": "1"},
    )
    return [DefaultInfo(files = depset([output]))]

pico2_firmware = rule(
    implementation = _firmware_impl,
    attrs = {
        "srcs": attr.label_list(allow_files = True, mandatory = True),
        "host_state": attr.label(allow_single_file = True),
        "board": attr.string(default = "pico2"),
        "platform": attr.string(default = "rp2350-riscv"),
        "triple": attr.string(mandatory = True),
        "toolchain_bin": attr.string(mandatory = True),
        "sdk_path": attr.string(default = "/usr/local/share/pico-sdk"),
        "cmake": attr.string(default = "/usr/local/bin/cmake"),
        "ninja": attr.string(default = "/usr/local/bin/ninja"),
        "host_prefix": attr.string(default = "/usr/local"),
        "python": attr.string(mandatory = True),
        "_runner": attr.label(default = Label("//:pico_sdk_runner.py"), allow_single_file = True),
    },
)
