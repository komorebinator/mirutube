"""tests#release: @MiruTubeWorkflow#components#check_release on a scratch
repository, with image configurations as `skopeo inspect --config` gives
them — the release's version on GitHub and the one MiruTube says are the
same, or the image is not promoted (behaviour#which-version)."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tools import check_release

TAG = "1.3.1"


def config(revision, version=TAG, label=None, env_revision=None):
    """An image's configuration as `skopeo inspect --config` gives it."""
    labels = {check_release.REVISION_LABEL: revision,
              check_release.VERSION_LABEL: version if label is None else label}
    env = ["PATH=/usr/bin", "MIRUTUBE_VERSION=" + version,
           "MIRUTUBE_REVISION=" + (revision if env_revision is None else env_revision)]
    return {"architecture": "amd64", "config": {"Env": env, "Labels": labels}}


class CheckRelease(unittest.TestCase):
    def setUp(self):
        self.tree = tempfile.mkdtemp(prefix="mirutube-release-")
        self.addCleanup(shutil.rmtree, self.tree, ignore_errors=True)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Test")
        self.commit({"spec/MiruTube.yaml": "name: MiruTube\nversion: 1.3.0\n", "mirutube/server.py": "a"})
        self.version = self.commit({"spec/MiruTube.yaml": "name: MiruTube\nversion: %s\n" % TAG})

    def git(self, *args):
        return subprocess.run(["git", "-C", self.tree, *args], capture_output=True, text=True,
                              check=True).stdout.strip()

    def commit(self, files):
        for name, text in files.items():
            path = os.path.join(self.tree, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")
        return self.git("rev-parse", "HEAD")

    def refusals(self, image, tag_at):
        self.git("tag", "-f", TAG, tag_at)
        return check_release.refusals(self.tree, TAG, image)

    def test_the_image_of_the_version_commit(self):
        self.assertEqual(self.refusals(config(self.version), self.version), [])

    def test_a_tag_past_it_that_changes_nothing_the_image_is_built_from(self):
        later = self.commit({"README.md": "more words"})
        self.assertEqual(self.refusals(config(self.version), later), [])

    def test_an_image_built_after_the_version_was_raised(self):
        # main's version is the next release's: every experimental built
        # since it was raised says it, and the one used is the one released
        later = self.commit({"mirutube/server.py": "b"})
        self.assertEqual(self.refusals(config(later), later), [])

    def test_an_image_built_while_main_held_another_version(self):
        # built before the version was raised, saying the one it is tagged as
        before = self.git("rev-parse", self.version + "~1")
        reasons = self.refusals(config(before), self.version)
        self.assertTrue(any("holds version 1.3.0, not %s" % TAG in r for r in reasons), reasons)

    def test_an_image_of_another_version(self):
        reasons = self.refusals(config(self.version, version="1.3.0"), self.version)
        self.assertTrue(any("says version '1.3.0'" in r for r in reasons), reasons)
        self.assertTrue(any("labelled version '1.3.0'" in r for r in reasons), reasons)

    def test_label_and_environment_that_disagree(self):
        reasons = self.refusals(config(self.version, label="1.3.0"), self.version)
        self.assertEqual(len(reasons), 1, reasons)
        self.assertIn("labelled version '1.3.0'", reasons[0])
        reasons = self.refusals(config(self.version, env_revision="0" * 40), self.version)
        self.assertEqual(len(reasons), 1, reasons)
        self.assertIn("environment names commit", reasons[0])

    def test_an_image_the_tag_does_not_contain(self):
        self.git("checkout", "-q", "-b", "elsewhere", self.version + "~1")
        aside = self.commit({"spec/MiruTube.yaml": "name: MiruTube\nversion: %s\n" % TAG, "other": "x"})
        self.git("checkout", "-q", "main")
        reasons = self.refusals(config(aside), self.version)
        self.assertTrue(any("does not contain" in r for r in reasons), reasons)

    def test_what_the_image_is_built_from_changed_since(self):
        later = self.commit({"mirutube/server.py": "b"})
        reasons = self.refusals(config(self.version), later)
        self.assertEqual(len(reasons), 1, reasons)
        self.assertIn("mirutube/server.py", reasons[0])

    def test_an_image_with_no_revision(self):
        for revision in ("", "unknown", self.version + "-dirty"):
            reasons = self.refusals(config(revision), self.version)
            self.assertEqual(len(reasons), 1, reasons)
            self.assertIn("not built by image_build", reasons[0])

    def test_run_as_image_promote_runs_it(self):
        self.git("tag", "-f", TAG, self.version)
        path = os.path.join(self.tree, "..", os.path.basename(self.tree) + ".json")
        self.addCleanup(lambda: os.path.exists(path) and os.remove(path))
        for image, code in ((config(self.version), 0), (config(self.version, version="1.3.0"), 1)):
            with open(path, "w") as f:
                json.dump(image, f)
            done = subprocess.run(["python3", os.path.join(check_release.ROOT, "tools", "check_release.py"), TAG, path],
                                  cwd=self.tree, capture_output=True, text=True)
            self.assertEqual(done.returncode, code, done.stdout + done.stderr)
            if code:
                self.assertIn("::error::", done.stdout)


if __name__ == "__main__":
    unittest.main()
