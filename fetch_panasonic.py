"""Fetch the Panasonic 18650PF dataset (Kollmeyer, UW-Madison; Mendeley Data, CC BY 4.0).

    python fetch_panasonic.py        # -> data/panasonic/<temperature>/<test>/<file>.mat

Downloads only what the experiments use: drive cycles and 5-pulse HPPC tests at -20, -10, 0, 10 and
25 C, the 25 C C/20 OCV test and the readme (about 130 MB of the 198 MB record). Each file is
checked against the SHA-256 that Mendeley publishes for it.

Citation: P. Kollmeyer, "Panasonic 18650PF Li-ion Battery Data", Mendeley Data, V1, 2018,
doi:10.17632/wykht8y7tg.1
"""
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

API = "https://data.mendeley.com/public-api/datasets/wykht8y7tg"
WANT_FOLDERS = ("drive cycles", "pulse", "c20 ocv")   # matched case-insensitively against folder names
SKIP_FOLDERS = ("trise",)                             # self-heating variants are not used


UA = {"User-Agent": "battery-state-estimator-fetch/1.0"}   # Mendeley rejects Python's default agent


def fetch(url, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def get_json(url):
    return json.loads(fetch(url))


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "data/panasonic")
    meta = get_json(API)
    folders = {f["id"]: f for f in get_json(f"{API}/folders/{meta['version']}")}

    def path(fid):
        parts = []
        while fid in folders:
            parts.append(folders[fid]["name"])
            fid = folders[fid].get("parent_id")
        return list(reversed(parts))

    todo = []
    for f in meta["files"]:
        p = path(f["folder_id"])
        low = "/".join(p).lower()
        is_readme = f["filename"].lower().startswith("readme")
        if is_readme or (any(w in low for w in WANT_FOLDERS) and not any(s in low for s in SKIP_FOLDERS)):
            todo.append((Path(*p[1:]) / f["filename"], f["content_details"]))
    total = sum(c["size"] for _, c in todo)
    print(f"{len(todo)} files, {total / 1e6:.0f} MB")
    for rel, c in todo:
        dest = out / rel
        if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == c["sha256_hash"]:
            continue
        data = fetch(c["download_url"], timeout=300)
        if hashlib.sha256(data).hexdigest() != c["sha256_hash"]:
            sys.exit(f"{rel}: SHA-256 mismatch, not saved")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    print(f"all {len(todo)} files present and verified under {out}")


if __name__ == "__main__":
    main()
