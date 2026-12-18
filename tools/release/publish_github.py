#!/usr/bin/env python3
"""Publish a built NOVA release on GitHub: the tag's release page gets the NOVA zip and its .sha256, and the
script checks afterwards that both are really there (a release without the zip has no NOVA in it: users who
download the source get the installer but nothing to put on the card).

    python tools/release/publish_github.py 1.0.4-g80                     # create or update release v1.0.4-g80
    python tools/release/publish_github.py 1.0.4-g80 --notes notes.md --prerelease

Uses the GitHub CLI with its own login (GH_CONFIG_DIR, default ~/.config/gh-nova), so it never uses or changes
the computer's global gh account. One-time setup, as the account that owns the repository:

    GH_CONFIG_DIR=~/.config/gh-nova gh auth login

The repository comes from the `origin` remote; the tag v<version> must already be pushed there. Nothing is built
here: the zip comes from make_release.py (installer/data/nova/NOVA-<version>.zip by default).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run(cmd, env=None, check=True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, env=env, check=check, capture_output=True, text=True, cwd=ROOT)


def origin_repo() -> str:
    url = run(["git", "remote", "get-url", "origin"]).stdout.strip()
    m = re.search(r"[:/]([^/:]+/[^/]+?)(?:\.git)?$", url)
    if not m:
        sys.exit(f"cannot read owner/repo from origin URL {url!r}; pass --repo owner/name")
    return m.group(1)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("version", help="release version without the v, e.g. 1.0.4-g80")
    ap.add_argument("--zip", help="the release zip (default installer/data/nova/NOVA-<version>.zip)")
    ap.add_argument("--repo", help="owner/name (default: from the origin remote)")
    ap.add_argument("--title", help="release title for a new release (default 'NOVA <version>')")
    ap.add_argument("--notes", help="release notes file for a new release (Markdown)")
    ap.add_argument("--prerelease", action="store_true", help="mark a new release as pre-release")
    a = ap.parse_args(argv)

    tag = "v" + a.version
    z = Path(a.zip) if a.zip else ROOT / "installer" / "data" / "nova" / f"NOVA-{a.version}.zip"
    sha_path = z.with_name(z.name + ".sha256")
    if not z.is_file():
        sys.exit(f"release zip not found: {z} (build it with make_release.py first)")
    digest = hashlib.sha256(z.read_bytes()).hexdigest()
    if not sha_path.is_file():
        sha_path.write_text(f"{digest}  {z.name}\n", encoding="ascii")
    elif sha_path.read_text(encoding="ascii").split()[0] != digest:
        sys.exit(f"{sha_path.name} does not match {z.name} (SHA-256 {digest}); rebuild or fix it first")

    repo = a.repo or origin_repo()
    if not run(["git", "ls-remote", "--tags", "origin", f"refs/tags/{tag}"]).stdout.strip():
        sys.exit(f"tag {tag} is not on origin; tag the release commit and push the tag first")

    env = dict(os.environ, GH_CONFIG_DIR=os.environ.get("GH_CONFIG_DIR",
                                                        str(Path.home() / ".config" / "gh-nova")))
    env.pop("GH_TOKEN", None), env.pop("GITHUB_TOKEN", None)    # only this script's own login
    if run(["gh", "auth", "status"], env=env, check=False).returncode != 0:
        sys.exit(f"not logged in. One-time, as the owner of {repo}:\n"
                 f"  GH_CONFIG_DIR={env['GH_CONFIG_DIR']} gh auth login")

    files = [str(z), str(sha_path)]
    exists = run(["gh", "release", "view", tag, "-R", repo], env=env, check=False).returncode == 0
    if exists:
        r = run(["gh", "release", "upload", tag, *files, "--clobber", "-R", repo], env=env, check=False)
    else:
        cmd = ["gh", "release", "create", tag, *files, "-R", repo, "--verify-tag",
               "--title", a.title or f"NOVA {a.version}"]
        cmd += ["--notes-file", a.notes] if a.notes else ["--notes", f"SHA-256 of {z.name}: `{digest}`"]
        cmd += ["--prerelease"] if a.prerelease else []
        r = run(cmd, env=env, check=False)
    if r.returncode != 0:
        sys.exit(f"gh failed: {r.stderr.strip() or r.stdout.strip()}")

    # check: the page must now carry the zip at its exact size
    view = json.loads(run(["gh", "release", "view", tag, "-R", repo, "--json", "assets,url"], env=env).stdout)
    sizes = {x["name"]: x["size"] for x in view["assets"]}
    if sizes.get(z.name) != z.stat().st_size or sha_path.name not in sizes:
        sys.exit(f"CHECK FAILED: {view['url']} lists {sorted(sizes)}; expected {z.name} "
                 f"({z.stat().st_size} bytes) and {sha_path.name}")
    print(f"OK {'updated' if exists else 'created'} {view['url']}\n   {z.name} {z.stat().st_size} bytes, "
          f"SHA-256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
