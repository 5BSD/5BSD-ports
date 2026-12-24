"""Create a Bazel input that tracks selected installed host trees."""

def _host_state_impl(ctx):
    if not ctx.attr.roots:
        fail("roots must contain at least one installed input directory")
    if not ctx.attr.python.startswith("/"):
        fail("python must be an absolute path")
    for root in ctx.attr.roots:
        if not root.startswith("/"):
            fail("host input root must be an absolute path: %s" % root)
        ctx.watch_tree(root)
    ctx.watch(ctx.attr.python)
    result = ctx.execute(
        [ctx.attr.python, "-I", ctx.path(ctx.attr._fingerprint), "--python", ctx.attr.python] + ctx.attr.roots,
        timeout = ctx.attr.timeout,
    )
    if result.return_code:
        fail("host input fingerprint failed: %s" % result.stderr)
    ctx.file("state.txt", result.stdout)
    ctx.file("BUILD.bazel", 'exports_files(["state.txt"], visibility = ["//visibility:public"])\n')

host_state_repository = repository_rule(
    implementation = _host_state_impl,
    attrs = {
        "roots": attr.string_list(mandatory = True),
        "python": attr.string(mandatory = True),
        "timeout": attr.int(default = 600),
        "_fingerprint": attr.label(default = Label("//:host_state.py"), allow_single_file = True),
    },
    local = True,
)
