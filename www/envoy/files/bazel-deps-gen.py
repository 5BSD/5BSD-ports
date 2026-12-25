#!/usr/bin/env -S python3 -I
"""Generate the www/envoy per-file distfile list from one Bazel fetch.

usage: bazel-deps-gen.py rules.jsonl MODULE.bazel.lock repository-cache \
           gomodcache-download outdir

Inputs (all produced by one "bazel fetch" of //source/exe:envoy-static with
--experimental_workspace_rules_log_file, decoded by rules-log-dump.py):

  rules.jsonl          every repository-rule download and execute event
  MODULE.bazel.lock    the patched lock; registryFileHashes names every
                       registry file with its sha256
  repository-cache     the --repository_cache that fetch filled
  gomodcache-download  $GOPATH/pkg/mod/cache/download of gazelle's
                       go_repository cache (Go modules are fetched by
                       fetch_repo, outside Bazel's downloader)

Every file in the repository cache must be explained by a URL list from one
of: a download event, a registry file hash, or a module's source.json
(archive, patches, overlay).  An unexplained file, a content hash that does
not match, or an id marker that is not sha256(" ".join(urls)) is an error.

Outputs in outdir:

  Makefile.bazeldeps      MASTER_SITES/DISTFILES, one group per file
  bazel-inputs.manifest   what files/bazel-seed.sh seeds from the distfiles
  expected.distinfo       name, size, sha256 the fetch really used
  urls.tsv                name, class, size, source, urls
  executes.tsv            every program a repository rule ran
"""
import base64
import collections
import hashlib
import json
import os
import re
import sys
import urllib.parse

SUBDIR = "envoy-bazel"

# URL classes.  "generated" means the server builds the file on request from
# a repository reference, so its bytes are not a published artefact.
GENERATED = [
    re.compile(r"^https://github\.com/[^/]+/[^/]+/archive/"),
    re.compile(r"^https://codeload\.github\.com/"),
    re.compile(r"^https://api\.github\.com/repos/[^/]+/[^/]+/(tar|zip)ball/"),
    re.compile(r"^https://gitlab\.[^/]+/.*/-/archive/"),
    re.compile(r"^https://[^/]*googlesource\.com/.*\+archive/"),
    re.compile(r"^https://bitbucket\.org/[^/]+/[^/]+/get/"),
]


def i2s(s):
    if not s.startswith("sha256-"):
        raise SystemExit("integrity is not sha256: " + s)
    return base64.b64decode(s[7:]).hex()


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def url_class(u):
    for r in GENERATED:
        if r.match(u):
            return "generated"
    return "published"


def dist_name(sha, url):
    p = urllib.parse.urlsplit(url).path.rstrip("/")
    parts = [x for x in p.split("/") if x]
    m = re.search(r"/modules/([^/]+)/([^/]+)/(.+)$", p)
    if m:
        base = "-".join([m.group(1), m.group(2), m.group(3).replace("/", "-")])
    else:
        base = parts[-1] if parts else "file"
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base)[-80:].lstrip(".-")
    return sha[:16] + "-" + (base or "file")


def mk_site(u):
    if any(c in u for c in " \t$\\#\"'`"):
        raise SystemExit("URL has a character make or sh would mangle: " + u)
    return u + ("&dummy=/" if "?" in u else "?dummy=/")


def go_escape(s):
    return re.sub(r"[A-Z]", lambda m: "!" + m.group(0).lower(), s)


def main():
    rules, lockf, cache, gomod, outdir = sys.argv[1:6]
    cas = os.path.join(cache, "content_addressable", "sha256")
    found = collections.OrderedDict()      # sha -> list of url lists

    def add(sha, urls, src):
        e = found.setdefault(sha, {"urlsets": [], "src": []})
        if urls not in e["urlsets"]:
            e["urlsets"].append(urls)
        if src not in e["src"]:
            e["src"].append(src)

    gomods = []
    executes = []
    for line in open(rules):
        r = json.loads(line)
        ev = r.get("event")
        d = r.get("data", {})
        if ev in ("download", "download_and_extract"):
            sha = (d.get("3") or [None])[0]
            integ = (d.get("5" if ev == "download" else "6") or [None])[0]
            if not sha and integ:
                sha = i2s(integ)
            if not sha:
                raise SystemExit("download without a checksum: %r" % d.get("1"))
            add(sha, d.get("1", []), ev)
        elif ev == "execute":
            argv = d.get("2", [])
            executes.append((r.get("context"), argv))
            at = [i for i, x in enumerate(argv) if x.endswith("/fetch_repo")
                  and any(y.startswith("-importpath=") for y in argv[i + 1:])]
            if at:
                a = dict(x[1:].split("=", 1) for x in argv[at[0] + 1:]
                         if x.startswith("-") and "=" in x)
                if "version" not in a or "sum" not in a:
                    raise SystemExit("fetch_repo not in module mode: %r" % argv)
                gomods.append((a["importpath"], a["version"], a["sum"]))
    lock = json.load(open(lockf))
    for url, sha in lock["registryFileHashes"].items():
        if sha == "not found":
            continue
        add(sha, [url], "registry")
        if not url.endswith("/source.json"):
            continue
        p = os.path.join(cas, sha, "file")
        if not os.path.exists(p):
            continue
        sj = json.load(open(p))
        if sj.get("type", "archive") != "archive":
            raise SystemExit("source.json type not handled: " + url)
        base = url[:-len("source.json")]
        add(i2s(sj["integrity"]), [sj["url"]] + sj.get("mirror_urls", []),
            "module-archive")
        for kind in ("patches", "overlay"):
            for n, integ in sj.get(kind, {}).items():
                add(i2s(integ), [base + kind + "/" + n], "module-" + kind)

    entries = []
    names = {}
    errors = []
    for sha in sorted(os.listdir(cas)):
        p = os.path.join(cas, sha, "file")
        if sha_file(p) != sha:
            errors.append("content does not match its name: " + sha)
            continue
        if sha not in found:
            errors.append("in the cache but no URL explains it: " + sha)
            continue
        e = found[sha]
        want = {"id-" + hashlib.sha256(" ".join(u).encode()).hexdigest()
                for u in e["urlsets"]}
        ids = sorted(f for f in os.listdir(os.path.join(cas, sha))
                     if f.startswith("id-"))
        for i in ids:
            if i not in want:
                errors.append("id marker not explained: %s %s" % (sha, i))
        urls = []
        for us in e["urlsets"]:
            for u in us:
                if u not in urls:
                    urls.append(u)
        name = dist_name(sha, urls[0])
        if name in names:
            errors.append("distfile name collision: " + name)
        names[name] = sha
        entries.append({"name": name, "sha": sha, "size": os.path.getsize(p),
                        "urls": urls, "ids": ids, "src": e["src"],
                        "kind": "cas"})
    if errors:
        raise SystemExit("\n".join(errors))

    goinfo = []
    for imp, ver, h1 in sorted(set(gomods)):
        esc = go_escape(imp)
        for ext in ("zip", "mod"):
            rel = "%s/@v/%s.%s" % (esc, ver, ext)
            p = os.path.join(gomod, rel)
            sha = sha_file(p)
            name = "%s-%s-%s.%s" % (sha[:16], re.sub(r"[^A-Za-z0-9._-]", "_",
                                                     imp), ver, ext)
            entries.append({"name": name, "sha": sha,
                            "size": os.path.getsize(p),
                            "urls": ["https://proxy.golang.org/" + rel],
                            "ids": [], "src": ["go-module " + h1],
                            "kind": "gomod", "rel": rel})
        goinfo.append(("%s/@v/%s.info" % (esc, ver), ver))

    os.makedirs(outdir, exist_ok=True)
    with open(os.path.join(outdir, "Makefile.bazeldeps"), "w") as mk, \
            open(os.path.join(outdir, "bazel-inputs.manifest"), "w") as mf, \
            open(os.path.join(outdir, "expected.distinfo"), "w") as ex, \
            open(os.path.join(outdir, "urls.tsv"), "w") as tsv:
        mk.write("# Generated by files/bazel-deps-gen.py; do not edit.\n"
                 "# One distfile per file that Bazel's repository rules read"
                 " for\n# //source/exe:envoy-static, each from its upstream"
                 " URLs.\n# See README.5BSD, \"Dependency closure\"."
                 "\n\n")
        mf.write("# Generated by files/bazel-deps-gen.py; do not edit.\n"
                 "# cas <distfile> <sha256> [id marker]...\n"
                 "# gomod <distfile> <sha256> <path under the Go module proxy>\n"
                 "# goinfo <path under the Go module proxy> <version>\n")
        for n, e in enumerate(entries, 1):
            g = "bz%04d" % n
            mk.write("MASTER_SITES+=\t%s\n" % " \\\n\t\t".join(
                mk_site(u) + ":" + g for u in e["urls"]))
            mk.write("DISTFILES+=\t${BAZEL_DIST_SUBDIR}/%s:%s\n"
                     % (e["name"], g))
            if e["kind"] == "cas":
                mf.write(" ".join(["cas", e["name"], e["sha"]] + e["ids"])
                         + "\n")
            else:
                mf.write("gomod %s %s %s\n" % (e["name"], e["sha"], e["rel"]))
            ex.write("%s/%s %d %s\n" % (SUBDIR, e["name"], e["size"],
                                        e["sha"]))
            cls = ("published" if any(url_class(u) == "published"
                                      for u in e["urls"]) else "generated")
            tsv.write("\t".join([e["name"], cls, str(e["size"]),
                                 ",".join(e["src"])] + e["urls"]) + "\n")
        for rel, ver in goinfo:
            mf.write("goinfo %s %s\n" % (rel, ver))
    with open(os.path.join(outdir, "executes.tsv"), "w") as f:
        for ctx, argv in executes:
            f.write("%s\t%s\n" % (ctx, " ".join(argv)))
    print("distfiles %d (repository cache %d, go module files %d), bytes %d"
          % (len(entries), sum(1 for e in entries if e["kind"] == "cas"),
             sum(1 for e in entries if e["kind"] == "gomod"),
             sum(e["size"] for e in entries)))
    print("known to the lock or log but not needed by this fetch:",
          sum(1 for s in found if s not in set(names.values())))


if __name__ == "__main__":
    main()
