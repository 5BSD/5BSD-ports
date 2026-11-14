#!/usr/bin/env python3.12
"""Compare reviewed pins to upstream refs; never merge or alter package pins."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

def check(record, fetch_root=None):
    if not re.fullmatch(r"[0-9a-f]{40}", record["commit"]):
        raise ValueError("invalid pin for " + record["name"])
    url, ref = record["url"], record["ref"]
    if not url.startswith("https://github.com/") or not ref.startswith("refs/heads/"):
        raise ValueError("unexpected upstream/ref")
    result = subprocess.run(["git", "ls-remote", "--exit-code", url, ref],
                            check=True, capture_output=True, text=True, timeout=90)
    rows = [line.split() for line in result.stdout.splitlines()]
    matches = [sha for sha, name in rows if name == ref]
    if len(matches) != 1 or not re.fullmatch(r"[0-9a-f]{40}", matches[0]):
        raise ValueError("missing or ambiguous upstream ref")
    head = matches[0]
    if fetch_root is not None:
        name = record["name"]
        if not re.fullmatch(r"[a-z0-9-]+", name):
            raise ValueError("invalid repository name")
        repo = fetch_root / (name + ".git")
        new_cache = not repo.exists()
        if new_cache:
            subprocess.run(["git", "init", "--bare", str(repo)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "fetch", "--no-tags",
                        *(["--depth=1"] if new_cache else []), url, head], check=True, capture_output=True, timeout=300)
    return {**record, "observed": head,
            "status": "UNCHANGED" if head == record["commit"] else "UPDATE_AVAILABLE"}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path(__file__).with_name("upstreams.json"))
    parser.add_argument("--fetch-root", type=Path,
                        help="fetch observed commits into separate bare repos under /usr/obj")
    args = parser.parse_args()
    if args.fetch_root is not None:
        args.fetch_root = args.fetch_root.resolve()
        if not args.fetch_root.is_relative_to(Path("/usr/obj")):
            parser.error("fetch staging must be under /usr/obj")
        args.fetch_root.mkdir(parents=True, exist_ok=True)
    records = json.loads(args.manifest.read_text())
    results = []
    for record in records:
        try:
            results.append(check(record, args.fetch_root))
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            results.append({**record, "status": "ERROR", "error": str(error)})
    print(json.dumps(results, indent=2))
    return 2 if any(r["status"] == "ERROR" for r in results) else (1 if any(
        r["status"] == "UPDATE_AVAILABLE" for r in results) else 0)

if __name__ == "__main__":
    sys.exit(main())
