"""Puts JASSUB — libass compiled to WebAssembly — into the page's static files,
at mirutube/static/vendor/jassub (decisions#libass-in-page).

Run by hand from the repository's root when JASSUB is to be updated, and the
result committed: `python3 tools/vendor_jassub.py`. The page has no build step,
so what JASSUB's package leaves to a bundler is done here once, in plain files:
its modules import other packages by bare names (`abslink`), which a browser
resolves only through an import map, and no browser applies an import map
inside a worker, where JASSUB does most of its work. So every bare import is
rewritten to a relative path, and the packages they name are copied beside it
— or, where MiruTube wants none of what they do, replaced by a module of a few
lines:

- `rvfc-polyfill` (GPL-3.0, which MiruTube's MIT licence cannot take in) is
  dropped: the page uses JASSUB only where the browser has
  requestVideoFrameCallback of its own (page#views#watch#components#player#components#subtitles);
- `lfa-ponyfill` looks fonts up in Google Fonts; MiruTube is served on the
  home network and asks nothing of the internet, so it finds none;
- `throughput` (CommonJS, which a browser cannot import) counts frames for
  JASSUB's debug mode, which MiruTube does not turn on.

Every package is fetched at the version pinned below and checked against the
integrity npm published for it, so running this again gives the same files.
"""

import base64
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tarfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEST = os.path.join(ROOT, "mirutube", "static", "vendor", "jassub")

PACKAGES = {
    "jassub": ("2.5.38", "sha512-JlWOEobmIPLlAquiD3kEdzkyNVh8HH9nFnMhBKHmh7ORPLuqBW9VPFpUDub0rwI7KvHXHF01t7EOWo96YfWsvg=="),
    "abslink": ("1.3.1", "sha512-ukFoU6q/RBMjoC7fu0Zx2+eVH2QFMfV+aJ2cI3Ypl0Shm0ikGjZ0T2VN0xvLl0a8imhWqvfVrqu2n2Ml3eSMyQ=="),
}

# what of JASSUB's `dist` the page loads; the WebGPU renderer is never imported
JASSUB_FILES = [
    "jassub.js", "debug.js", "default.woff2",
    "wasm/jassub-worker.js", "wasm/jassub-worker.wasm",
    "wasm/jassub-worker-modern.js", "wasm/jassub-worker-modern.wasm",
    "worker/worker.js", "worker/util.js", "worker/color-conversions.js",
    "worker/renderers/canvas-base.js", "worker/renderers/2d-renderer.js",
    "worker/renderers/webgl-base.js", "worker/renderers/webgl1-renderer.js",
    "worker/renderers/webgl2-renderer.js",
]
ABSLINK_FILES = ["src/abslink.js", "src/types.js", "adapters/w3c.js"]

# modules written here in place of a package (see the module's docstring)
STUBS = {
    "lib/no-remote-fonts.js":
        "// in place of lfa-ponyfill: MiruTube looks no font up on the internet\n"
        "export async function queryRemoteFonts() { return []; }\n",
    "lib/no-throughput.js":
        "// in place of throughput, used only by JASSUB's debug mode, which MiruTube leaves off\n"
        "export default function throughput() { return () => 0; }\n",
}

# bare specifier -> file under DEST it is rewritten to point at
SPECIFIERS = {
    "abslink": "lib/abslink/src/abslink.js",
    "abslink/w3c": "lib/abslink/adapters/w3c.js",
    "lfa-ponyfill": "lib/no-remote-fonts.js",
    "throughput": "lib/no-throughput.js",
}

NOTICE = """JASSUB {jassub}, from https://github.com/ThaUnknown/jassub — put here by
tools/vendor_jassub.py, which rewrites its imports to these files; nothing
else in them is changed.

JASSUB's own code is under the MIT licence (LICENSE). The WebAssembly modules
in wasm/ are libass and the libraries it is built with; the package declares
the whole of it as

    {licence}

and their sources are the submodules of JASSUB's repository at the tag
v{jassub}.

lib/abslink is abslink {abslink}, https://github.com/ThaUnknown/abslink,
under {abslink_licence}.
"""


def fetch(name, version, integrity):
    url = "https://registry.npmjs.org/%s/-/%s-%s.tgz" % (name, name, version)
    with urllib.request.urlopen(url, timeout=300) as r:
        data = r.read()
    algorithm, expected = integrity.split("-", 1)
    if base64.b64encode(hashlib.new(algorithm, data).digest()).decode() != expected:
        sys.exit("%s %s does not match the integrity npm published for it" % (name, version))
    return tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")


def read(archive, path):
    return archive.extractfile("package/" + path).read()


def rewrite(relative, text):
    """`text`, the module at `relative` under DEST, with its bare imports
    pointing at files beside it and its source map comment gone."""
    here = os.path.dirname(relative)

    def to(specifier):
        target = os.path.relpath(SPECIFIERS[specifier], here or ".").replace(os.sep, "/")
        return target if target.startswith(".") else "./" + target

    text = re.sub(r"^import 'rvfc-polyfill';\n", "", text, flags=re.M)
    text = re.sub(r"""from (['"])([^'".][^'"]*)\1""",
                  lambda m: "from '%s'" % to(m.group(2)) if m.group(2) in SPECIFIERS else m.group(0), text)
    # a relative import written without its extension, which only a bundler finds
    text = re.sub(r"""from (['"])(\.{1,2}/[^'"]+?)(?<!\.js)(?<!\.ts)\1""", r"from \1\2.js\1", text)
    text = re.sub(r"\n//# sourceMappingURL=\S+\s*$", "\n", text)
    left = re.findall(r"""(?:from|import)\s*\(?\s*['"]([^'".][^'"]*)['"]""", text)
    if left:
        sys.exit("%s still imports %s" % (relative, ", ".join(sorted(set(left)))))
    return text


def write(relative, data):
    path = os.path.join(DEST, relative)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if relative.endswith(".js"):
        data = rewrite(relative, data.decode("utf-8")).encode("utf-8")
    with open(path, "wb") as f:
        f.write(data)


def main():
    jassub = fetch("jassub", *PACKAGES["jassub"])
    abslink = fetch("abslink", *PACKAGES["abslink"])
    shutil.rmtree(DEST, ignore_errors=True)
    for path in JASSUB_FILES:
        write(path, read(jassub, "dist/" + path))
    for path in ABSLINK_FILES:
        write("lib/abslink/" + path, read(abslink, path))
    for path, text in STUBS.items():
        write(path, text.encode("utf-8"))
    with open(os.path.join(DEST, "LICENSE"), "wb") as f:
        f.write(read(jassub, "LICENSE"))
    with open(os.path.join(DEST, "NOTICE"), "w", encoding="utf-8") as f:
        f.write(NOTICE.format(jassub=PACKAGES["jassub"][0], abslink=PACKAGES["abslink"][0],
                              licence=json.loads(read(jassub, "package.json"))["license"],
                              abslink_licence=json.loads(read(abslink, "package.json"))["license"]))
    print("JASSUB %s is in %s" % (PACKAGES["jassub"][0], os.path.relpath(DEST, ROOT)))


if __name__ == "__main__":
    main()
