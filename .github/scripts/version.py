#!/usr/bin/env python3
"""Compute the next version from the git tags (used by the beta and release workflows).

Tags: regular releases ``vX.Y.Z``, betas ``vX.Y.ZbN`` (PEP 440, sorted correctly by
Home Assistant and the Marketplace: 1.2.1b3 < 1.2.1 < 1.3.0).

  version.py beta <commit>              → next patch + "b" + commits since the last release
  version.py release <patch|minor|major|X.Y.Z>

Prints ``version=…`` and ``previous=…`` (last regular release tag, empty if none) for
$GITHUB_OUTPUT. Exits with an error if the requested release is not newer.
"""
import re
import subprocess
import sys

STABLE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout.strip()


def parse(tag: str) -> tuple[int, int, int] | None:
    m = STABLE.match(tag)
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def last_release() -> tuple[str, tuple[int, int, int]]:
    releases = {t: v for t in git("tag", "--list", "v*").splitlines() if (v := parse(t))}
    if not releases:
        return "", (0, 0, 0)
    best = max(releases, key=releases.__getitem__)
    return best, releases[best]


def main() -> None:
    mode, arg = sys.argv[1], sys.argv[2]
    prev, (ma, mi, pa) = last_release()
    if mode == "beta":
        count = git("rev-list", "--count", f"{prev}..{arg}" if prev else arg)
        version = f"{ma}.{mi}.{pa + 1}b{count}"
    elif mode == "release":
        bumps = {"major": (ma + 1, 0, 0), "minor": (ma, mi + 1, 0), "patch": (ma, mi, pa + 1)}
        if arg in bumps:
            new = bumps[arg]
        else:
            m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", arg)
            if not m:
                sys.exit(f"invalid version {arg!r} (expected patch, minor, major or X.Y.Z)")
            new = (int(m[1]), int(m[2]), int(m[3]))
            if new <= (ma, mi, pa):
                sys.exit(f"{arg} is not newer than the last release {prev}")
        version = "{}.{}.{}".format(*new)
    else:
        sys.exit(f"unknown mode {mode!r}")
    print(f"version={version}")
    print(f"previous={prev}")


if __name__ == "__main__":
    main()
