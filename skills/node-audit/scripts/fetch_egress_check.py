#!/usr/bin/env python3
"""Fetch egress-check.py (optional deep-detection tool) from GitHub.

Keeps the repo light: the 2182-line checker is downloaded on demand into
the local cache (~/.cache/ocspeed-node-audit/tools/egress-check.py) rather
than vendored. Standard library only.

Usage:
    python fetch_egress_check.py            # download if missing
    python fetch_egress_check.py --force    # re-download
    python fetch_egress_check.py --path     # print path only
"""
import argparse
import hashlib
import os
import sys
import urllib.request

URL = ("https://raw.githubusercontent.com/LiHuan02/egress-check/main/"
       "egress-check.py")
DEST_DIR = os.path.join(os.path.expanduser("~"), ".cache",
                        "ocspeed-node-audit", "tools")
DEST = os.path.join(DEST_DIR, "egress-check.py")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--path", action="store_true")
    args = ap.parse_args()
    if args.path:
        print(DEST)
        return
    if os.path.exists(DEST) and not args.force:
        print(DEST + " (already present)")
        return
    req = urllib.request.Request(URL, headers={"User-Agent": "ocspeed-node-audit/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read()
    except Exception as exc:
        print("[error] download failed: %s" % exc, file=sys.stderr)
        sys.exit(1)
    digest = hashlib.sha256(body).hexdigest()[:12]
    os.makedirs(DEST_DIR, exist_ok=True)
    with open(DEST, "wb") as fh:
        fh.write(body)
    print("%s (%d bytes, sha256:%s)" % (DEST, len(body), digest))
    print("Usage: python %s --subscription <clash.yaml> --verdicts --history <history.jsonl>" % DEST)


if __name__ == "__main__":
    main()