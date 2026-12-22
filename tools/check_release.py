"""check_release: what image_promote checks before a release is promoted
(@MiruTubeWorkflow#components#check_release).

    python3 tools/check_release.py <tag> <image config>

run at the repository's root with the tag checked out, the image config being
what `skopeo inspect --config` gives for the `experimental` image. The image
is promoted only if it says exactly the release's version — what MiruTube's
settings show, from its environment, is the tag with no commits after it —
and is that version's: built from the commit that set it, with nothing it is
built from changed between that commit and the tag. Prints each reason it
refuses, as GitHub Actions errors, and exits 1; exits 0 when there is none.

Kept out of what the image is built from, so a change here builds no image.
"""

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from mirutube import version  # noqa: E402 — after the repository is importable

# what the image is built from (@MiruTubeWorkflow#components#image_build),
# which check_image's tests compare too
BUILD_PATHS = ("mirutube", "Containerfile", "image", ".containerignore", "spec/MiruTube.yaml")
REVISION_LABEL = "org.opencontainers.image.revision"
VERSION_LABEL = "org.opencontainers.image.version"


def _git(root, *args):
    return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True)


def said(config):
    """What an image config says of itself: its labels and its environment."""
    inner = config.get("config") or config.get("Config") or {}
    env = dict(e.split("=", 1) for e in inner.get("Env") or [] if "=" in e)
    return inner.get("Labels") or {}, env


def refusals(root, tag, config):
    """Every reason the image of `config` is not the release `tag`'s; none
    when it may be promoted under it."""
    labels, env = said(config)
    revision = labels.get(REVISION_LABEL, "")
    if not revision or revision == "unknown" or revision.endswith("-dirty"):
        return ["the image has no %s label of a commit: it was not built by image_build" % REVISION_LABEL]
    reasons = []
    # what MiruTube's settings will show (version#current)
    shown = (env.get(version.ENVIRONMENT["version"], ""), env.get(version.ENVIRONMENT["commits"], ""))
    if shown != (tag, "0"):
        reasons.append("the image says version %r with %r commits after it, not %s with none"
                       % (shown[0], shown[1], tag))
    if labels.get(VERSION_LABEL, "") != tag:
        reasons.append("the image is labelled version %r, not %s" % (labels.get(VERSION_LABEL, ""), tag))
    if env.get(version.ENVIRONMENT["revision"], "") != revision:
        reasons.append("the image's environment names commit %r, its label %s"
                       % (env.get(version.ENVIRONMENT["revision"], ""), revision))
    if _git(root, "cat-file", "-e", revision + "^{commit}").returncode != 0:
        return reasons + ["the image was built from %s, which this repository does not have" % revision]
    if _git(root, "merge-base", "--is-ancestor", revision, tag).returncode != 0:
        return reasons + ["the image was built from %s, which %s does not contain" % (revision, tag)]
    # the commit itself set the version, as the source counts it
    source = version.of_source(root, revision)
    if (source["version"], source["commits"]) != (tag, 0):
        reasons.append("%s is not the commit that set version %s: it holds %s with %s commits after it"
                       % (revision[:12], tag, source["version"], source["commits"]))
    changed = _git(root, "diff", "--name-only", revision, tag, "--", *BUILD_PATHS).stdout.split()
    if changed:
        reasons.append("what the image is built from changed between %s and %s: %s"
                       % (revision[:12], tag, ", ".join(changed[:10])))
    return reasons


def main(argv):
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    tag, config_path = argv[1], argv[2]
    with open(config_path, encoding="utf-8") as f:
        config = json.load(f)
    reasons = refusals(os.getcwd(), tag, config)
    for reason in reasons:
        print("::error::" + reason)
    if not reasons:
        labels, _ = said(config)
        print("the image says %s and was built from %s, the commit that set it" % (tag, labels[REVISION_LABEL]))
    return 1 if reasons else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
