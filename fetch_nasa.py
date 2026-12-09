"""Fetch the NASA PCoE Li-ion Battery Aging files (B0005, B0006, B0007, B0018) and verify them.

    python fetch_nasa.py            # -> data/nasa/B0005.mat ...

NASA no longer serves these files: the data.nasa.gov entry has no resources, the old DASHlink host
is offline, and the PCoE S3 archive returns 403. This script downloads them from a GitHub mirror
and checks each one against a pinned Git blob hash. Three unrelated GitHub repositories hold
byte-identical copies, which is the evidence these are NASA's originals (MATLAB v5 files, created
1 Oct 2008). A mismatch aborts, so a changed mirror never makes it into the results.
"""
import hashlib
import sys
import urllib.request
from pathlib import Path

MIRROR = "https://raw.githubusercontent.com/XiuzeZhou/RUL/main/datasets/NASA/{}.mat"
GIT_BLOB_SHA1 = {
    "B0005": "8ecf6c78caf437a36fec60cf02470510b46e9162",
    "B0006": "8867cf00c30a521848d83b2d31be3e162710e7ad",
    "B0007": "d6289aa0c6b3126d98cfe7fdecfaec4a78d5eaad",
    "B0018": "13ef3ffda5be655edc2ed08a52073aedf73b548b",
}


def git_blob_sha1(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "data/nasa")
    out.mkdir(parents=True, exist_ok=True)
    for cell, want in GIT_BLOB_SHA1.items():
        dest = out / f"{cell}.mat"
        if dest.exists() and git_blob_sha1(dest.read_bytes()) == want:
            print(f"{cell}: present, verified")
            continue
        with urllib.request.urlopen(MIRROR.format(cell), timeout=300) as r:
            data = r.read()
        got = git_blob_sha1(data)
        if got != want:
            sys.exit(f"{cell}: hash mismatch (got {got[:12]}, want {want[:12]}); not saved")
        dest.write_bytes(data)
        print(f"{cell}: {len(data) / 1e6:.1f} MB, verified")


if __name__ == "__main__":
    main()
