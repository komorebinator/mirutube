"""Which MiruTube this is (version, decisions#version-in-image): the project's
`version`, how many commits came after the one that set it, and the commit.

image_build passes them to the image, which keeps them in its environment;
MiruTube run from its source reads them from `spec/MiruTube.yaml` and git.
Run as `python3 -m mirutube.version` it prints them as the build arguments
image_build and tests#container build the image with, so the two count alike.
"""

import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT = os.path.join("spec", "MiruTube.yaml")
VERSION_LINE = re.compile(r"^version:\s*['\"]?([^'\"\s#]+)", re.M)
# what the image's environment carries, set from the build arguments
ENVIRONMENT = {"version": "MIRUTUBE_VERSION", "commits": "MIRUTUBE_COMMITS",
               "revision": "MIRUTUBE_REVISION"}
SHORT = 7


def _git(root, *args):
    try:
        done = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None


def of_source(root=ROOT, commit=None):
    """version#of_source: `version` from the tree's `spec/MiruTube.yaml`, the
    commits after the one that last changed that line, and the commit checked
    out — or all three as they were at `commit` — each None when it cannot be
    read."""
    if commit is None:
        try:
            with open(os.path.join(root, PROJECT), encoding="utf-8") as f:
                text = f.read()
        except OSError:
            text = None
    else:
        text = _git(root, "show", "%s:%s" % (commit, PROJECT.replace(os.sep, "/")))
    found = VERSION_LINE.search(text) if text else None
    version = found.group(1) if found else None
    at = commit or "HEAD"
    revision = _git(root, "rev-parse", "--short=%d" % SHORT, at)
    commits = None
    if version and revision:
        # the commit that last added or removed a `version:` line
        base = _git(root, "log", "-1", "--format=%H", "-G", r"^version:", at, "--", PROJECT)
        if base:
            counted = _git(root, "rev-list", "--count", "%s..%s" % (base, at))
            commits = int(counted) if counted and counted.isdigit() else None
    return {"version": version, "commits": commits, "revision": revision}


def current(environ=None, root=ROOT):
    """version#current: from the image's environment, else from the source it
    runs from, else none."""
    environ = os.environ if environ is None else environ
    version = environ.get(ENVIRONMENT["version"], "").strip()
    if not version:
        return of_source(root)
    commits = environ.get(ENVIRONMENT["commits"], "").strip()
    revision = environ.get(ENVIRONMENT["revision"], "").strip()
    return {"version": version,
            "commits": int(commits) if commits.isdigit() else None,
            "revision": revision[:SHORT] if revision and revision != "unknown" else None}


def build_args(root=ROOT):
    """The build arguments the image is built with: VERSION, COMMITS and
    REVISION, the last in full as the revision label wants it."""
    found = of_source(root)
    revision = _git(root, "rev-parse", "HEAD")
    return {"VERSION": found["version"] or "",
            "COMMITS": "" if found["commits"] is None else str(found["commits"]),
            "REVISION": revision or "unknown"}


if __name__ == "__main__":
    for name, value in build_args().items():
        print("--build-arg=%s=%s" % (name, value))
