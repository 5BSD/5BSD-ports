#!/usr/bin/env python3.12
"""Compare reviewed pins to upstream refs; never merge or alter package pins."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys

def check(record, fetch_root=None):
    if fetch_root is not None:
        raise ValueError("fetch cache is disabled pending secure cache design")
    started = datetime.now(timezone.utc).isoformat()
    if not re.fullmatch(r"[0-9a-f]{40}", record["commit"]):
        raise ValueError("invalid pin for " + record["name"])
    url, ref = record["url"], record["ref"]
    if not re.fullmatch(r"https://github.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\.git", url) or not re.fullmatch(r"refs/heads/[A-Za-z0-9_./-]+", ref):
        raise ValueError("unexpected upstream/ref")
    result = subprocess.run(["git", "ls-remote", "--exit-code", url, ref],
                            check=True, capture_output=True, text=True, timeout=90)
    rows = [line.split() for line in result.stdout.splitlines()]
    matches = [sha for sha, name in rows if name == ref]
    if len(matches) != 1 or not re.fullmatch(r"[0-9a-f]{40}", matches[0]):
        raise ValueError("missing or ambiguous upstream ref")
    head = matches[0]
    evidence = {}
    return {**record, **evidence, "observed": head,
            "observation_started_at": started, "observation_finished_at": datetime.now(timezone.utc).isoformat(),
            "status": "UNCHANGED" if head == record["commit"] else "UPDATE_AVAILABLE"}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path(__file__).with_name("upstreams.json"))
    parser.add_argument("--fetch-root", type=Path,
                        help="fetch observed commits into separate bare repos under /usr/obj")
    args = parser.parse_args()
    if args.fetch_root is not None:
        parser.error("fetch cache is disabled pending secure cache design")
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
