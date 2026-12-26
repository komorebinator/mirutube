"""tests#browser: the image under test (tests/image.py) run as service runs
it, and its page used in headless Chromium — from tests/browser, a container
of its own — as devices, each a browser context of its own: moving playback
and what comes with it, a device never touched, full screen and its clock,
subtitles above the bar and their size, an ASS track drawn as typeset — its
dialogue sized and lifted like any subtitles — and shown as plain subtitles
where it cannot be drawn or not in time, Continue watching following another
device, the playlist growing while a video plays, an upload from the page,
search while watching, sound and subtitles following to the next episode,
the details of how a video plays, tracks chosen from another device, the
full-screen bar hiding and staying, the quiet move to HTTPS and Install
over plain HTTP, Space wherever the focus is, the speed test, the
household's language, and the version settings say.

Needs Podman; skipped where there is none."""

import http.client
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
import uuid

from mirutube.library import short_ids
from tests.cdp import Browser
from tests.image import ROOT, have_podman, podman, run_mirutube
from tests.test_media import (FONT_ROWS, LATE_PLATE, MONO_FONT, PLATE, TYPESET_ASS, TYPESET_DRAWING, TYPESET_FONT,
                              TYPESET_LINE, ffmpeg, make_typeset)

CHROMIUM = "localhost/mirutube-chromium:test"
EPISODE_SECONDS = 40


def free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def I(path):
    return short_ids([path])[path]


# the library folder is `media`, so `Show` is a series of its own (library#scan)
EP = [I("media/Show/Show - %02d.mp4" % n) for n in (1, 2, 3)]
SECOND_LINE = "The second episode speaks"
DUB = "STEPonee"
OLD = I("media/Old.avi")
# a name for the computer that is not the browser's own: a page opened at it
# is not a secure context, as on any other device of the home network
HOME_NAME = "mirutube.home"
# a video of its own with an ASS track typeset over a grey picture
# (behaviour#typeset-subtitles)
TYPESET = I("media/Typeset.mkv")
# a video of its own with no font in it, its ASS track and the font that
# track is set in beside it, in a Fonts folder (library#match_fonts)
LETTERED = I("media/Lettered/Lettered.mkv")
MONO_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"  # in the browser's image
# what a browser without requestVideoFrameCallback is, for the page: one
# JASSUB cannot run in, as an old TV's
OLD_BROWSER = "delete HTMLVideoElement.prototype.requestVideoFrameCallback;"
# the boxes of the fixture's dialogue: at the bottom, and at the top
GREEN = lambda c: c[1] > 150 and c[0] < 100 and c[2] < 100
CYAN = lambda c: c[1] > 200 and c[2] > 200 and c[0] < 80
# what a weak device is, for the page: every answer of JASSUB's worker comes
# 150 ms late, so it is still busy when most frames come
SLOW_DEVICE = """(() => {
  const add = Worker.prototype.addEventListener;
  Worker.prototype.addEventListener = function (type, listener, options) {
    if (type !== "message") return add.call(this, type, listener, options);
    return add.call(this, type, (e) => setTimeout(() => listener.call(this, e), 150), options);
  };
})();"""

# what the page is told of an image built three commits past 1.3.0
LATER_IMAGE = """(() => {
  const fetch = window.fetch;
  window.fetch = async (url, options) => {
    const res = await fetch(url, options);
    if (!String(url).endsWith("/api/settings")) return res;
    const data = await res.json();
    data.version = { version: "1.3.0", commits: 3, revision: "07a83e6" };
    return new Response(JSON.stringify(data), { status: res.status, headers: res.headers });
  };
})();"""

@unittest.skipUnless(have_podman(), "no Podman to run the image and the browser with")
class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = podman("build", "-t", CHROMIUM, os.path.join(ROOT, "tests", "browser"), check=False)
        if build.returncode:
            raise RuntimeError("the browser's image did not build:\n" + build.stderr[-3000:])
        cls.tmp = tempfile.mkdtemp(prefix="mirutube-browser-", dir="/tmp")
        cls.show = os.path.join(cls.tmp, "media", "Show")
        os.makedirs(cls.show)
        for n in (1, 2, 3):
            ffmpeg("-f", "lavfi", "-i", "testsrc=size=320x180:rate=25:duration=%d" % EPISODE_SECONDS,
                   "-f", "lavfi", "-i", "sine=frequency=440:duration=%d" % EPISODE_SECONDS,
                   "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", "50",
                   "-c:a", "aac", "-shortest", "-movflags", "+faststart",
                   os.path.join(cls.show, "Show - %02d.mp4" % n))
        for n, line in ((1, "Hello from MiruTube"), (2, SECOND_LINE)):
            with open(os.path.join(cls.show, "Show - %02d.srt" % n), "w", encoding="utf-8") as f:
                f.write("1\n00:00:00,000 --> 00:00:%02d,000\n%s\n" % (EPISODE_SECONDS - 1, line))
        # a dub of the first two episodes, as files beside the series
        # (behaviour#audio-tracks#scenarios#external-dub)
        dubs = os.path.join(cls.show, "[Audio]", DUB)
        os.makedirs(dubs)
        for n in (1, 2):
            ffmpeg("-f", "lavfi", "-i", "sine=frequency=880:duration=%d" % EPISODE_SECONDS, "-c:a", "aac",
                   os.path.join(dubs, "Show - %02d.%s.mka" % (n, DUB)))
        # MPEG-4 Part 2, which no browser decodes: converted as it plays
        ffmpeg("-f", "lavfi", "-i", "testsrc=size=160x90:rate=10:duration=3", "-c:v", "mpeg4",
               os.path.join(os.path.dirname(cls.show), "Old.avi"))
        # DejaVu Sans Mono, which nothing but the video brings to JASSUB
        mono = os.path.join(cls.tmp, "DejaVuSansMono.ttf")
        res = subprocess.run(["podman", "run", "--rm", "--entrypoint", "cat", CHROMIUM, MONO_PATH],
                             capture_output=True, check=True)
        with open(mono, "wb") as f:
            f.write(res.stdout)
        make_typeset(os.path.dirname(cls.show), "Typeset", EPISODE_SECONDS, size="640x360",
                     picture="color=c=gray", fonts=(TYPESET_FONT, mono))
        lettered = os.path.join(os.path.dirname(cls.show), "Lettered")
        os.makedirs(os.path.join(lettered, "Fonts"))
        ffmpeg("-f", "lavfi", "-i", "color=c=gray:size=640x360:rate=25:duration=10",
               "-f", "lavfi", "-i", "sine=frequency=440:duration=10",
               "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", "50", "-c:a", "aac",
               os.path.join(lettered, "Lettered.mkv"))
        with open(os.path.join(lettered, "Lettered.ru.ass"), "w", encoding="utf-8") as f:
            f.write(TYPESET_ASS)
        shutil.copy(mono, os.path.join(lettered, "Fonts", "DejaVuSansMono.ttf"))
        cls.upload = os.path.join(cls.tmp, "to-upload")
        os.makedirs(cls.upload)
        ffmpeg("-f", "lavfi", "-i", "testsrc=size=160x90:rate=10:duration=3", "-c:v", "libx264",
               "-preset", "ultrafast", "-pix_fmt", "yuv420p", os.path.join(cls.upload, "Upload clip.mp4"))
        cls.folders = {name: os.path.join(cls.tmp, name) for name in ("data", "cache", "config")}
        for folder in cls.folders.values():
            os.makedirs(folder)
        cls.port = free_port()
        cls.base = "http://127.0.0.1:%d" % cls.port
        cls.names = ["mirutube-test-" + uuid.uuid4().hex[:8], "mirutube-chromium-" + uuid.uuid4().hex[:8]]
        try:
            run_mirutube(cls.names[0], cls.folders, cls.port)
            cls.media = os.path.dirname(cls.show)
            status, body = cls.post("/api/settings/library-folders", {"action": "add", "folder": cls.media})
            if status != 200:
                raise RuntimeError("the library folder was not added: %s" % body)
            devtools = free_port()
            podman("run", "-d", "--rm", "--name", cls.names[1], "--network", "host",
                   "--security-opt", "label=disable", "-v", cls.tmp + ":" + cls.tmp + ":ro",
                   CHROMIUM, "--remote-debugging-port=%d" % devtools,
                   "--host-resolver-rules=MAP %s 127.0.0.1" % HOME_NAME, "about:blank")
            cls.browser = Browser(devtools)
        except Exception:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        for name in getattr(cls, "names", []):
            podman("rm", "-f", "-t", "2", name, check=False)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def post(cls, path, body):
        conn = http.client.HTTPConnection("127.0.0.1", cls.port, timeout=30)
        try:
            conn.request("POST", path, body=json.dumps(body), headers={"Content-Type": "application/json"})
            res = conn.getresponse()
            return res.status, res.read()
        finally:
            conn.close()

    # ------------------------------------------------------------ devices

    def device(self, name, languages=None, script=None):
        """A device of its own, named `name`, at home and never touched;
        with `languages`, a browser preferring them, `ru-RU,ru`; with
        `script`, one run in every document before the page's own."""
        page = self.browser.new_device()
        if script:
            page.send("Page.addScriptToEvaluateOnNewDocument", source=script)
        if languages:
            ua = page.eval("navigator.userAgent")
            page.send("Emulation.setUserAgentOverride", userAgent=ua, acceptLanguage=languages)
        # it leaves what it plays before it goes: a closed tab stays in the
        # devices list for a few seconds, as a reload must not drop it
        self.addCleanup(page.close)
        self.addCleanup(lambda: page.goto(self.base + "/"))
        page.goto(self.base + "/")
        page.eval("localStorage.setItem('mirutube.device-name', %s)" % json.dumps(name))
        page.goto(self.base + "/")
        return page

    def play_here(self, page, video, at_least=1.0):
        """Opens a video on `page` and starts it by pressing play — the touch
        a browser wants before sound."""
        page.goto(self.base + "/watch/" + video)
        page.wait("document.getElementById('player').readyState >= 1")
        page.click("#np-toggle")
        page.wait("!document.getElementById('player').paused && document.getElementById('player').currentTime > %f"
                  % at_least, message="the video did not play after play was pressed")

    def move(self, page, name):
        """Chooses the device `name` in the devices list on `page`. The list
        is built anew whenever a device's video or pause changes, so a button
        found in one look may be gone by the next: the button is found and
        its place read in one look, pressed there, and pressed again until
        the list — which stays while its buttons are replaced — has seen the
        press land on that device's button."""
        page.eval("""(() => {
            const list = document.getElementById('devices-list');
            if (!list.dataset.watched) {
              list.dataset.watched = '1';
              list.addEventListener('click', (e) => {
                const b = e.target.closest('.device-choose');
                window.__picked = b ? b.querySelector('.device-name').textContent : null;
              }, true);
            }
            window.__picked = null; })()""")
        deadline = time.monotonic() + 20
        while True:
            if page.eval("document.getElementById('devices-list').hidden"):
                page.click("#devices-button")
            box = page.eval("""(() => {
                const b = [...document.querySelectorAll('#devices-list .device-choose')]
                  .find((x) => x.querySelector('.device-name').textContent === %s && !x.disabled);
                if (!b) return null;
                const r = b.getBoundingClientRect();
                return [r.x + r.width / 2, r.y + r.height / 2]; })()""" % json.dumps(name))
            if box:
                page.click_at(*box)
                if page.eval("window.__picked") == name:
                    return
            if time.monotonic() > deadline:
                raise AssertionError("%s is not in the devices list, or not choosable" % name)
            time.sleep(0.2)

    def player(self, page, prop):
        return page.eval("document.getElementById('player').%s" % prop)

    # -------------------------------------------------------------- tests

    def test_moving_carries_volume_and_speed_and_stops_the_source(self):
        # behaviour#devices#scenarios#move and #send-away
        tv, phone = self.device("TV move"), self.device("Phone move")
        tv.click("#library-heading")  # someone touched the TV
        self.play_here(phone, EP[0])
        phone.eval("""(() => { const v = document.getElementById('np-volume'); v.value = '0.4';
            v.dispatchEvent(new Event('input')); v.dispatchEvent(new Event('change')); })()""")
        phone.click("#speed-button")
        phone.wait("""(() => { const b = [...document.querySelectorAll('#speed-list button')]
            .find((x) => x.textContent.includes('1.5×')); if (b) b.id = 'pick-speed'; return !!b; })()""")
        phone.click("#pick-speed")
        phone.wait("document.getElementById('player').playbackRate === 1.5")
        at = self.player(phone, "currentTime")
        self.move(phone, "TV move")
        tv.wait("location.pathname === '/watch/%s' && !document.getElementById('player').paused" % EP[0],
                message="the TV did not play the episode")
        self.assertAlmostEqual(self.player(tv, "volume"), 0.4, places=2)
        self.assertEqual(self.player(tv, "playbackRate"), 1.5)
        self.assertGreaterEqual(self.player(tv, "currentTime"), at - 1)
        self.assertFalse(self.player(tv, "muted"))
        # the phone stays on the episode with its player stopped, acting on the TV
        phone.wait("!document.getElementById('elsewhere').hidden && "
                   "document.getElementById('elsewhere').textContent.includes('TV move')")
        # its player let go of the video: nothing loaded, nothing playing
        phone.wait("document.getElementById('player').readyState === 0 && document.getElementById('player').paused",
                   message="the phone's player still holds the video it sent away")
        phone.wait("document.getElementById('np-where').textContent.includes('TV move')")
        # brought back: the phone plays, the TV goes back to home
        self.move(phone, "Phone move")
        phone.wait("!document.getElementById('player').paused", message="the phone did not play it again")
        tv.wait("location.pathname === '/'", message="the TV did not go back to home")

    def test_a_device_never_touched_stays_paused(self):
        # behaviour#devices#scenarios#untouched, decisions#sound-or-paused
        tv, phone = self.device("TV untouched"), self.device("Phone untouched")
        self.play_here(phone, EP[1])
        self.move(phone, "TV untouched")
        tv.wait("location.pathname === '/watch/%s' && document.getElementById('player').readyState >= 1" % EP[1])
        time.sleep(1.5)
        self.assertTrue(self.player(tv, "paused"), "a TV never touched played")
        self.assertFalse(self.player(tv, "muted"), "the video was muted rather than left paused")
        self.assertIsNone(tv.eval("document.getElementById('tap-for-sound')"))
        phone.wait("document.getElementById('np-where').textContent.includes('Paused')",
                   message="the phone's bar does not show the TV paused")
        tv.click("#np-toggle")
        tv.wait("!document.getElementById('player').paused", message="play pressed on the TV did not start it")
        self.assertFalse(self.player(tv, "muted"))

    def test_full_screen_once_holds_for_what_comes(self):
        # behaviour#full-screen#scenarios#ready-on-tv and #elsewhere
        tv, phone = self.device("TV full"), self.device("Phone full")
        tv.click("#fullscreen-button")
        tv.wait("!!document.fullscreenElement", message="full screen did not start from home")
        # behaviour#full-screen#scenarios#clock: the time on home, none over the video
        clock = "getComputedStyle(document.getElementById('clock')).display !== 'none'"
        tv.wait(clock + " && /\\d:\\d\\d/.test(document.getElementById('clock').textContent)",
                message="the clock is not shown on home in full screen")
        self.assertFalse(phone.eval(clock), "the clock is shown outside full screen")
        self.play_here(phone, EP[0])
        self.move(phone, "TV full")
        tv.wait("document.body.classList.contains('video-full') && !document.getElementById('player').paused",
                message="the video sent did not fill the TV's screen")
        self.assertFalse(tv.eval(clock), "the clock is shown over the video")
        # on the phone the bar acts on the TV and still offers full screen, for the phone
        phone.wait("document.getElementById('np-where').textContent.includes('TV full')")
        self.assertFalse(phone.eval("document.getElementById('fullscreen-button').hidden"))
        self.move(phone, "Phone full")
        tv.wait("location.pathname === '/'")
        self.assertTrue(tv.eval("!!document.fullscreenElement && document.body.classList.contains('page-full')"),
                        "the TV left full screen when the video was moved back")

    def test_subtitles_above_the_bar_and_their_size(self):
        # behaviour#subtitle-size#scenarios#bar-over and #shared-size
        self.addCleanup(self.post, "/api/settings/shared", {"subtitle_size": 100})
        tv = self.device("TV subtitles")
        tv.goto(self.base + "/watch/" + EP[0])
        tv.click("#fullscreen-button")
        tv.click("#np-toggle")
        tv.wait("!document.getElementById('player').paused && document.body.classList.contains('video-full')")
        tv.click("#subs-button")
        tv.wait("""(() => { const b = [...document.querySelectorAll('#subs-list button')]
            .find((x) => x.querySelector('.label').textContent !== 'Off');
            if (b) b.id = 'pick-subs'; return !!b; })()""")
        tv.click("#pick-subs")
        tv.wait("document.getElementById('subtitles-bottom').textContent.includes('Hello from MiruTube')",
                message="the subtitles were not drawn")
        gap = ("document.getElementById('now-playing').getBoundingClientRect().top - "
               "document.getElementById('subtitles-bottom').getBoundingClientRect().bottom")
        tv.mouse(640, 300)
        tv.wait("!document.body.classList.contains('bar-hidden')")
        tv.wait("(%s) >= 0" % gap, timeout=3, message="the bar covers the subtitles")
        tv.wait("document.body.classList.contains('bar-hidden')", timeout=10, message="the bar never hid")
        tv.wait("(%s) < 0" % gap, timeout=3, message="the subtitles did not come back down as the bar hid")
        size = "parseFloat(document.getElementById('subtitle-layer').style.fontSize)"
        before = tv.eval(size)
        self.assertEqual(self.post("/api/settings/shared", {"subtitle_size": 150})[0], 200)
        tv.wait("%s > %f" % (size, before * 1.4), message="the Subtitle size set elsewhere did not reach the TV")

    def choose_subtitles(self, page, label):
        page.click("#subs-button")
        page.wait("""(() => { const b = [...document.querySelectorAll('#subs-list button')]
            .find((x) => x.querySelector('.label').textContent === %s);
            if (b) b.id = 'pick-subs'; return !!b; })()""" % json.dumps(label),
                  message="no subtitle track %s in the menu" % label)
        page.click("#pick-subs")
        page.eval("document.getElementById('pick-subs').removeAttribute('id')")

    def picture_point(self, page, fx, fy):
        """The point at (fx, fy) parts of the picture's width and height, in the
        page's CSS pixels."""
        return page.eval("""(() => { const v = document.getElementById('player');
            const r = v.getBoundingClientRect(), s = Math.min(r.width / v.videoWidth, r.height / v.videoHeight);
            const w = v.videoWidth * s, h = v.videoHeight * s;
            return [r.left + (r.width - w) / 2 + %f * w, r.top + (r.height - h) / 2 + %f * h]; })()""" % (fx, fy))

    def test_ass_track_is_drawn_as_typeset(self):
        # behaviour#typeset-subtitles#scenarios#signs-in-place
        tv = self.device("TV typeset")
        tv.click("#library-heading")  # someone touched the TV
        self.play_here(tv, TYPESET)
        # chosen while paused, when the player shows no new frame to draw on
        tv.click("#np-toggle")
        tv.wait("document.getElementById('player').paused")
        self.choose_subtitles(tv, "Russian")
        tv.wait("!!document.querySelector('.subtitle-canvas')", message="JASSUB put no canvas over the video")
        left, top, right, bottom = PLATE
        inside = self.picture_point(tv, left + (right - left) * 0.2, top + (bottom - top) * 0.2)
        outside = self.picture_point(tv, 0.8, 0.3)
        red = lambda c: c[0] > 200 and c[1] < 60 and c[2] < 60
        deadline = time.monotonic() + 20
        while not red(tv.pixel(*inside)):
            self.assertLess(time.monotonic(), deadline,
                            "the plate is not drawn where the track places it: %r" % (tv.pixel(*inside),))
            time.sleep(0.3)
        self.assertFalse(red(tv.pixel(*outside)), "the plate is drawn beyond its place")
        # the text layer draws nothing of it: the canvas does
        self.assertEqual(tv.eval("document.getElementById('subtitle-layer').textContent.trim()"), "")
        self.assertDrawnInTheMonoFont(tv, "the font the MKV carries")

    def row_width(self, page, fy, test):
        """How wide what `test` takes for its colour is drawn across the row of
        the picture at `fy` parts of its height, in CSS pixels; 0 for none."""
        x0, y = self.picture_point(page, 0.0, fy)
        x1, _ = self.picture_point(page, 1.0, fy)
        xs = [x for x, c in enumerate(page.row(x0, y, x1 - x0)) if test(c)]
        return xs[-1] - xs[0] if xs else 0

    def assertDrawnInTheMonoFont(self, page, which):
        """The row of `i`s set in DejaVu Sans Mono is drawn in it: more than
        twice as wide as the same row in Liberation Sans, which is what it
        comes out as when JASSUB lacks the font."""
        yellow = lambda c: c[0] > 200 and c[1] > 200 and c[2] < 80
        blue = lambda c: c[2] > 200 and c[0] < 80 and c[1] < 80
        deadline = time.monotonic() + 15
        while True:
            narrow, wide = self.row_width(page, FONT_ROWS[0], yellow), self.row_width(page, FONT_ROWS[1], blue)
            if narrow and wide > narrow * 2:
                return
            self.assertLess(time.monotonic(), deadline,
                            "the row set in %s is not drawn in it, %s: %d px against %d px in Liberation Sans"
                            % (MONO_FONT, which, wide, narrow))
            time.sleep(0.3)

    def test_ass_fonts_from_a_fonts_folder(self):
        # behaviour#typeset-subtitles#scenarios#fonts-folder
        tv = self.device("TV fonts folder")
        tv.click("#library-heading")
        self.play_here(tv, LETTERED)
        tv.click("#np-toggle")
        tv.wait("document.getElementById('player').paused")
        self.choose_subtitles(tv, "Russian")
        tv.wait("!!document.querySelector('.subtitle-canvas')", message="JASSUB put no canvas over the video")
        self.assertDrawnInTheMonoFont(tv, "the font of the Fonts folder")

    def test_ass_seek_while_paused(self):
        # player#subtitles: a seek while paused shows what the track has there
        tv = self.device("TV seek")
        tv.click("#library-heading")
        self.play_here(tv, TYPESET)
        tv.click("#np-toggle")
        tv.wait("document.getElementById('player').paused")
        self.choose_subtitles(tv, "Russian")
        tv.wait("!!document.querySelector('.subtitle-canvas')", message="JASSUB put no canvas over the video")
        magenta = lambda c: c[0] > 200 and c[2] > 200 and c[1] < 80
        late = self.picture_point(tv, *LATE_PLATE)
        self.assertFalse(magenta(tv.pixel(*late)), "the plate of 0:20 is drawn before it")
        # the seek bar, as a user drags it, to 0:25
        tv.eval("""(() => { const s = document.getElementById('np-seek'); s.value = '25';
            s.dispatchEvent(new Event('input')); s.dispatchEvent(new Event('change')); })()""")
        tv.wait("document.getElementById('player').currentTime > 24 && document.getElementById('player').paused",
                message="the seek did not reach 0:25, paused")
        deadline = time.monotonic() + 10
        while not magenta(tv.pixel(*late)):
            self.assertLess(time.monotonic(), deadline, "a seek while paused did not draw the plate of 0:20")
            time.sleep(0.3)

    def dialogue(self, tv, colour):
        """Where the box of the track's dialogue in `colour` is drawn, (top,
        bottom) in the page's CSS pixels, read down the middle of the picture;
        None while it is not drawn."""
        x, top = self.picture_point(tv, 0.5, 0.0)
        _, bottom = self.picture_point(tv, 0.5, 1.0)
        rows = [y for y, c in enumerate(tv.column(x, top, bottom - top)) if colour(c)]
        return (top + rows[0], top + rows[-1]) if rows else None

    def wait_dialogue(self, tv, test, message, colour=None):
        colour = colour or GREEN
        deadline = time.monotonic() + 5
        while True:
            box = self.dialogue(tv, colour)
            if box and test(box):
                return box
            self.assertLess(time.monotonic(), deadline, "%s: %r" % (message, box))
            time.sleep(0.2)

    def test_ass_dialogue_sized_and_lifted_like_any_subtitles(self):
        # behaviour#typeset-subtitles#scenarios#dialogue-like-any
        self.addCleanup(self.post, "/api/settings/shared", {"subtitle_size": 100})
        tv = self.device("TV typeset full")
        tv.goto(self.base + "/watch/" + TYPESET)
        tv.click("#fullscreen-button")
        tv.click("#np-toggle")
        tv.wait("!document.getElementById('player').paused && document.body.classList.contains('video-full')")
        self.choose_subtitles(tv, "Russian")
        tv.wait("!!document.querySelector('.subtitle-canvas')", message="JASSUB put no canvas over the video")
        tv.wait("document.body.classList.contains('bar-hidden')", timeout=10, message="the bar never hid")
        low = self.wait_dialogue(tv, lambda box: True, "the dialogue is not drawn")
        top_line = self.wait_dialogue(tv, lambda box: True, "the dialogue at the top is not drawn", colour=CYAN)
        red = lambda c: c[0] > 200 and c[1] < 60 and c[2] < 60
        plate = [self.picture_point(tv, *at) for at in ((0.48, 0.48), (0.52, 0.25), (0.25, 0.52))]
        def plate_as_it_was():
            self.assertTrue(red(tv.pixel(*plate[0])), "the plate is gone from its place")
            self.assertFalse(red(tv.pixel(*plate[1])) or red(tv.pixel(*plate[2])), "the plate grew")
        plate_as_it_was()
        # the bar comes up: the dialogue stands above it, the plate stays
        tv.mouse(640, 300)
        tv.wait("!document.body.classList.contains('bar-hidden')")
        bar_top = tv.eval("document.getElementById('now-playing').getBoundingClientRect().top")
        self.wait_dialogue(tv, lambda box: box[1] < bar_top, "the bar covers the dialogue")
        plate_as_it_was()
        # dialogue at the top stays where it is
        self.wait_dialogue(tv, lambda box: abs(box[0] - top_line[0]) <= 2 and abs(box[1] - top_line[1]) <= 2,
                           "the dialogue at the top moved with the bar", colour=CYAN)
        # and goes down: so does the dialogue
        tv.wait("document.body.classList.contains('bar-hidden')", timeout=10, message="the bar never hid")
        self.wait_dialogue(tv, lambda box: abs(box[1] - low[1]) <= 2,
                           "the dialogue did not come back down as the bar hid")
        # Subtitle size 150% set elsewhere: the dialogue grows by half, the plate does not
        self.assertEqual(self.post("/api/settings/shared", {"subtitle_size": 150})[0], 200)
        height = low[1] - low[0]
        self.wait_dialogue(tv, lambda box: box[1] - box[0] > height * 1.35,
                           "the dialogue did not grow with Subtitle size")
        # so does the dialogue at the top, which stays at the top: its box
        # grows on every side, so its top edge may rise, never sink
        self.wait_dialogue(tv, lambda box: box[1] - box[0] > (top_line[1] - top_line[0]) * 1.35
                           and box[0] <= top_line[0] + 1,
                           "the dialogue at the top did not grow in its place", colour=CYAN)
        plate_as_it_was()

    def test_ass_track_on_a_device_too_slow_for_it(self):
        # behaviour#typeset-subtitles#scenarios#too-slow
        tv = self.device("TV slow", script=SLOW_DEVICE)
        tv.click("#library-heading")
        self.play_here(tv, TYPESET)
        self.choose_subtitles(tv, "Russian")
        tv.wait("!!document.querySelector('.subtitle-canvas')", message="JASSUB never started")
        tv.wait("!document.querySelector('.subtitle-canvas') && "
                "document.getElementById('subtitles-bottom').textContent.includes(%s)" % json.dumps(TYPESET_LINE),
                timeout=40, message="a device that cannot keep up kept drawing the ASS track")
        self.assertFalse(self.player(tv, "paused"), "the video stopped")
        self.assertNotIn(TYPESET_DRAWING[:7], tv.eval("document.getElementById('subtitle-layer').textContent"))
        # for the rest of the video: chosen again, it stays plain
        self.choose_subtitles(tv, "Off")
        self.choose_subtitles(tv, "Russian")
        tv.wait("document.getElementById('subtitles-bottom').textContent.includes(%s)" % json.dumps(TYPESET_LINE))
        time.sleep(1)
        self.assertIsNone(tv.eval("document.querySelector('.subtitle-canvas')"))

    def test_dialogue_set_apart_from_typesetting(self):
        # ass.js, decisions#libass-in-page: what is dialogue and what is
        # typesetting, as libass tells them
        page = self.device("Parser")
        script = "\n".join([
            "[Script Info]", "PlayResX: 1920", "PlayResY: 1080", "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
            "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
            "MarginL, MarginR, MarginV, Encoding",
            "Style: Default,Arial,60,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,3,1,2,20,20,45,1",
            "Style: Top,Arial,50,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,8,20,20,30,1",
            "", "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hello, world, with commas",
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\an8}At the top",
            "Dialogue: 0,0:00:01.00,0:00:02.00,Top,,0,0,0,,The Top style",
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,80,,A margin of its own",
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\pos(100,100)}A sign",
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\move(0,0,10,10)}Moving",
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\clip(0,0,5,5)}Clipped",
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\p1}m 0 0 l 10 0 10 10{\\p0}",
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,Banner;10,Scrolling",
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\pos(1,1)\\b1}Bold sign",
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\b1}Bold line",
        ])
        result = page.eval("import('/static/js/ass.js').then((m) => m.separateDialogue(%s))" % json.dumps(script))
        events = [l for l in result["content"].split("\n") if l.startswith("Dialogue:")]
        style_of = {line.split(",", 9)[9]: line.split(",")[3] for line in events}
        lifted, sized = "Default ‹MiruTube lift›", "Default ‹MiruTube›"
        self.assertEqual(style_of["Hello, world, with commas"], lifted)
        self.assertEqual(style_of["{\\b1}Bold line"], lifted)
        self.assertEqual(style_of["{\\an8}At the top"], sized)
        self.assertEqual(style_of["The Top style"], "Top ‹MiruTube›")
        self.assertEqual(style_of["A margin of its own"], lifted + " 80")
        self.assertIn(",0,0,0,,A margin of its own", result["content"])
        for typeset in ("{\\pos(100,100)}A sign", "{\\move(0,0,10,10)}Moving", "{\\clip(0,0,5,5)}Clipped",
                        "{\\p1}m 0 0 l 10 0 10 10{\\p0}", "{\\pos(1,1)\\b1}Bold sign"):
            self.assertEqual(style_of[typeset], "Default", typeset)
        self.assertIn("Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,Banner;10,Scrolling", events)
        self.assertEqual(result["height"], 1080)
        copies = {c["name"]: c for c in result["styles"]}
        self.assertEqual(sorted(copies), sorted([lifted, sized, "Top ‹MiruTube›", lifted + " 80"]))
        self.assertEqual((copies[lifted]["size"], copies[lifted]["outline"], copies[lifted]["shadow"],
                          copies[lifted]["margin"], copies[lifted]["lift"]), (60, 3, 1, 45, True))
        self.assertEqual((copies[lifted + " 80"]["margin"], copies["Top ‹MiruTube›"]["lift"]), (80, False))
        # the copies are styles of the track, after the styles they copy
        styles = [l for l in result["content"].split("\n") if l.startswith("Style:")]
        self.assertEqual([l.split(",")[0] for l in styles],
                         ["Style: Default", "Style: Top"] + ["Style: " + n for n in copies])

    def test_ass_track_where_jassub_cannot_run(self):
        # behaviour#typeset-subtitles#scenarios#no-drawing-as-text
        tv = self.device("TV old", script=OLD_BROWSER)
        tv.click("#library-heading")
        self.play_here(tv, TYPESET)
        self.choose_subtitles(tv, "Russian")
        tv.wait("document.getElementById('subtitles-bottom').textContent.includes(%s)" % json.dumps(TYPESET_LINE),
                message="the ASS track is not shown as plain subtitles")
        self.assertIsNone(tv.eval("document.querySelector('.subtitle-canvas')"))
        shown = tv.eval("document.getElementById('subtitle-layer').textContent")
        self.assertNotIn(TYPESET_DRAWING[:7], shown)

    def test_continue_watching_follows_another_device(self):
        # behaviour#resume#scenarios#live-row
        self.post("/api/forget", {"playlist": I("media/Show")})
        laptop = self.device("Laptop row")
        first_card = "(document.querySelector('#continue .card') || {dataset: {}}).dataset.id"
        self.post("/api/position", {"video": EP[1], "position": 10})
        laptop.wait("%s === %s" % (first_card, json.dumps(EP[1])), message="the started episode did not appear")
        self.post("/api/position", {"video": EP[1], "position": EPISODE_SECONDS})
        laptop.wait("%s === %s" % (first_card, json.dumps(EP[2])),
                    message="the card did not go on to the next episode without a reload")

    def test_playlist_grows_while_watching(self):
        # behaviour#uploads#scenarios#watching-while-coming
        fourth = os.path.join(self.show, "Show - 04.mp4")
        self.addCleanup(lambda: self.post("/api/rescan", {}))
        self.addCleanup(lambda: os.path.exists(fourth) and os.remove(fourth))
        tv = self.device("TV playlist")
        self.play_here(tv, EP[0])
        items = "document.querySelectorAll('#playlist-items li').length"
        tv.wait("%s === 3" % items, message="the playlist does not show the three episodes")
        shutil.copyfile(os.path.join(self.show, "Show - 03.mp4"), fourth)
        self.post("/api/rescan", {})
        tv.wait("%s === 4" % items, message="the new episode did not appear in the playlist while watching")
        self.assertEqual(tv.eval("document.querySelector('#playlist-items li.current').dataset.id"), EP[0])
        self.assertFalse(self.player(tv, "paused"), "the video stopped when the playlist grew")

    def test_files_chosen_on_the_page_upload(self):
        # behaviour#uploads, from a page
        target = os.path.join(self.media, "Upload clip.mp4")
        self.addCleanup(lambda: os.path.exists(target) and os.remove(target))
        phone = self.device("Phone upload")
        phone.click("#upload-button")
        phone.wait("!document.getElementById('uploads-card').hidden")
        phone.set_files("#upload-files-input", [os.path.join(self.upload, "Upload clip.mp4")])
        deadline = time.monotonic() + 30
        while not os.path.isfile(target):
            self.assertLess(time.monotonic(), deadline, "the file never reached the library")
            time.sleep(0.3)
        with open(os.path.join(self.upload, "Upload clip.mp4"), "rb") as a, open(target, "rb") as b:
            self.assertEqual(a.read(), b.read())
        phone.wait("[...document.querySelectorAll('#jobs .job-state')].some((x) => x.textContent === 'Done')",
                   message="the upload is not shown as done")

    def test_space_plays_and_pauses_wherever_the_focus_is(self):
        # behaviour#keys-anywhere#scenarios#after-a-button, #after-the-volume and #typing
        tv = self.device("TV space")
        tv.click("#library-heading")  # someone touched the TV
        self.play_here(tv, EP[2])
        paused = "document.getElementById('player').paused"
        tv.click("#speed-button")
        tv.wait("document.getElementById('speed-button').getAttribute('aria-expanded') === 'true'")
        tv.click("#speed-button")
        tv.wait("document.getElementById('speed-button').getAttribute('aria-expanded') !== 'true'")
        self.assertEqual(tv.eval("document.activeElement.id"), "speed-button")
        tv.space()
        tv.wait(paused, message="Space on the speed button did not pause")
        time.sleep(0.5)
        self.assertNotEqual(tv.eval("document.getElementById('speed-button').getAttribute('aria-expanded')"),
                            "true", "Space pressed the speed button too")
        tv.eval("document.getElementById('np-volume').focus()")
        tv.space()
        tv.wait("!" + paused, message="Space on the volume slider did not play")
        tv.space()
        tv.wait(paused, message="Space on the volume slider did not pause")
        tv.space()
        tv.wait("!" + paused)
        tv.eval("document.getElementById('search').focus()")
        tv.space()
        time.sleep(0.5)
        self.assertEqual(tv.eval("document.getElementById('search').value"), " ")
        self.assertFalse(self.player(tv, "paused"), "Space typed in search paused the video")

    def wait_time(self, page, low, high, message, timeout=20):
        """Waits until the video on `page` stands between `low` and `high`:
        a jump forward is waited for only briefly, so that the video playing
        on does not pass for it."""
        page.wait("(() => { const t = document.getElementById('player').currentTime; return t >= %f && t <= %f; })()"
                  % (low, high), timeout=timeout, message="%s: at %s" % (message, self.player(page, "currentTime")))

    def test_keys_of_a_video_site_wherever_the_focus_is(self):
        # behaviour#keys-anywhere#scenarios#arrows-on-a-slider and #russian-layout
        tv = self.device("TV keys")
        tv.click("#library-heading")
        self.play_here(tv, EP[0])
        tv.eval("document.getElementById('player').volume = 0.8")
        tv.eval("document.getElementById('player').currentTime = 20")
        self.wait_time(tv, 20, 22, "the episode did not go to 0:20")
        tv.eval("document.getElementById('np-volume').focus()")
        now = self.player(tv, "currentTime")
        tv.press("ArrowRight")
        self.wait_time(tv, now + 4.5, now + 7, "→ on the volume slider did not go on 5 seconds", timeout=1.5)
        tv.press("ArrowDown")
        tv.wait("Math.abs(document.getElementById('player').volume - 0.75) < 0.001",
                message="↓ on the volume slider did not lower the volume by 5%%: %s" % self.player(tv, "volume"))
        tv.wait("Math.abs(Number(document.getElementById('np-volume').value) - 0.75) < 0.001",
                message="the volume slider does not show 75%")
        now = self.player(tv, "currentTime")
        tv.press("ArrowLeft")
        self.wait_time(tv, now - 5.5, now - 3, "← did not go back 5 seconds")
        now = self.player(tv, "currentTime")
        tv.press("j")
        self.wait_time(tv, now - 10.5, now - 8, "J did not go back 10 seconds")
        now = self.player(tv, "currentTime")
        tv.press("l")
        self.wait_time(tv, now + 9.5, now + 12, "L did not go on 10 seconds", timeout=1.5)
        tv.press("ArrowUp")
        tv.wait("Math.abs(document.getElementById('player').volume - 0.8) < 0.001", message="↑ did not raise the volume")
        tv.press("m")
        tv.wait("document.getElementById('player').muted", message="M did not mute")
        tv.press("m")
        tv.wait("!document.getElementById('player').muted", message="M did not unmute")
        self.assertFalse(self.player(tv, "paused"), "a key paused the episode")
        # the key marked F on a Russian keyboard types а
        tv.press("а", code="KeyF")
        tv.wait("!!document.fullscreenElement", message="F on a Russian layout did not go full screen")
        tv.press("f")
        tv.wait("!document.fullscreenElement", message="F did not leave full screen")
        tv.press("N", code="KeyN", shift=True)
        tv.wait("location.pathname === '/watch/%s'" % EP[1], message="Shift+N did not open the next episode")

    def test_keys_act_on_the_device_the_bar_shows(self):
        # behaviour#keys-anywhere#scenarios#on-another-device
        tv, phone = self.device("TV far keys"), self.device("Phone far keys")
        tv.click("#library-heading")
        self.play_here(tv, EP[0])
        tv.eval("document.getElementById('player').currentTime = 25")
        self.wait_time(tv, 25, 27, "the episode did not go to 0:25")
        phone.wait("document.getElementById('np-where').textContent.includes('TV far keys')",
                   message="the phone's bar does not show the TV")
        now = self.player(tv, "currentTime")
        phone.press("j")
        self.wait_time(tv, now - 10.5, now - 7, "J on the phone did not take the TV back 10 seconds")
        phone.press("m")
        tv.wait("document.getElementById('player').muted", message="M on the phone did not mute the TV")
        phone.press("f")
        phone.wait("!!document.fullscreenElement", message="F on the phone did not put the phone in full screen")
        self.assertFalse(tv.eval("!!document.fullscreenElement"), "F on the phone put the TV in full screen")
        phone.press("N", code="KeyN", shift=True)
        tv.wait("location.pathname === '/watch/%s'" % EP[1], message="Shift+N on the phone did not move the TV on")

    def test_arrows_scroll_home_with_nothing_playing(self):
        # behaviour#keys-anywhere#scenarios#home-scrolls
        laptop = self.device("Laptop scroll")
        laptop.send("Emulation.setDeviceMetricsOverride", width=800, height=300, deviceScaleFactor=1, mobile=False)
        laptop.wait("document.scrollingElement.scrollHeight > innerHeight + 100",
                    message="home is not taller than the window")
        laptop.click("#library-heading")
        laptop.press("ArrowDown")
        laptop.press("ArrowDown")
        laptop.wait("scrollY > 0", message="↓ did not scroll home")

    def test_speed_test_on_the_computers_own_network(self):
        # behaviour#speed-test#scenarios#fast-enough: over the computer's own
        # network every video of the test library is light enough
        phone = self.device("Phone speed")
        phone.click("#network-button")
        phone.wait("!document.getElementById('network-card').hidden")
        phone.click("#network-start")
        phone.wait("!document.getElementById('network-verdict').hidden", timeout=60,
                   message="the speed test did not end")
        for meter in ("network-down", "network-up"):
            text = phone.eval("document.getElementById('%s').textContent" % meter)
            self.assertRegex(text, r"^[\d.,\s ]+ Mbit/s$", meter)
        self.assertEqual(phone.eval("document.querySelector('#network-verdict .speed-line').textContent"),
                         "The network looks fast enough for any video in the library.")
        self.assertFalse(phone.eval("document.getElementById('network-upload-time').hidden"))

    def test_the_household_chooses_the_language(self):
        # behaviour#languages#scenarios#browser-language, #household and #message
        self.addCleanup(self.post, "/api/settings/shared", {"language": "auto"})
        self.assertEqual(self.post("/api/settings/shared", {"language": "auto"})[0], 200)
        heading = "document.getElementById('library-heading').textContent"
        tv = self.device("TV language")
        russian = self.device("Phone in Russian", languages="ru-RU,ru")
        tv.wait("document.documentElement.lang === 'en' && %s === 'Library'" % heading,
                message="a browser preferring English does not show MiruTube in English")
        russian.wait("document.documentElement.lang === 'ru' && %s === 'Библиотека'" % heading,
                     message="a browser preferring Russian does not show MiruTube in Russian")
        self.assertEqual(russian.eval("document.getElementById('search').placeholder"), "Поиск")
        laptop = self.device("Laptop language")
        laptop.click("#settings-button")
        laptop.wait("!!document.querySelector('#language button[lang=ru]')")
        # below the fold of the settings card: brought into view, as a user scrolls to it
        laptop.eval("document.getElementById('language').scrollIntoView({block: 'center'})")
        laptop.click("#language button[lang=ru]")
        laptop.wait("document.documentElement.lang === 'ru' && "
                    "document.getElementById('settings-title').textContent === 'Настройки'",
                    message="Russian chosen in settings did not turn the page Russian")
        tv.wait("document.documentElement.lang === 'ru' && %s === 'Библиотека'" % heading,
                message="Russian chosen on another device did not reach the TV")
        # a refusal from the server is said in Russian, what it names kept
        laptop.eval("document.getElementById('folder-path').value = '/no/such/folder/here';"
                    "document.getElementById('add-folder').scrollIntoView({block: 'center'})")
        laptop.click("#add-folder button[type=submit]")
        laptop.wait("document.getElementById('folders-error').textContent === 'Не удалось добавить: нет такой папки'",
                    message="the server's refusal is not said in Russian")

    def test_settings_say_which_version_runs(self):
        # behaviour#which-version#scenarios#released and #experimental
        laptop = self.device("Laptop version")
        said = laptop.eval("fetch('/api/settings').then((r) => r.json()).then((s) => s.version)")
        expected = "MiruTube " + said["version"]
        if said["commits"]:
            expected += " and %d change%s after it · %s" % (said["commits"], "" if said["commits"] == 1 else "s",
                                                            said["revision"])
        laptop.click("#settings-button")
        laptop.wait("document.getElementById('version').textContent === %s" % json.dumps(expected),
                    message="settings do not say %s" % expected)
        later = self.device("Phone version", languages="ru-RU,ru", script=LATER_IMAGE)
        later.click("#settings-button")
        later.wait("document.getElementById('version').textContent === 'MiruTube 1.3.0 и 3 изменения после неё · 07a83e6'",
                   message="settings in Russian do not say how far past its version the image is")

    def test_search_while_watching(self):
        # behaviour#uninterrupted#scenarios#search-while-watching
        tv = self.device("TV search")
        self.play_here(tv, EP[0])
        tv.click("#search")
        tv.type("Typ")
        tv.wait("!document.getElementById('search-results').hidden && "
                "[...document.querySelectorAll('#search-results .result-title')]"
                ".some((x) => x.textContent === 'Typeset')", message="the matches did not drop down under the box")
        time.sleep(1.5)
        self.assertEqual(tv.eval("location.pathname"), "/watch/" + EP[0])
        self.assertFalse(self.player(tv, "paused"), "searching stopped the video")
        self.assertFalse(self.player(tv, "muted"), "searching silenced the video")
        tv.click("#search-results a")
        tv.wait("location.pathname === '/watch/%s'" % TYPESET, message="the match chosen did not open")

    def choose(self, page, menu, label):
        """Chooses `label` in the bar's `menu` — subs, audio — on `page`."""
        page.click("#%s-button" % menu)
        page.wait("""(() => { const b = [...document.querySelectorAll('#%s-list button')]
            .find((x) => x.querySelector('.label').textContent === %s);
            if (b) b.id = 'pick-' + %s; return !!b; })()""" % (menu, json.dumps(label), json.dumps(menu)),
                  message="%s is not in the %s menu" % (label, menu))
        page.click("#pick-" + menu)
        page.eval("document.getElementById('pick-%s').removeAttribute('id')" % menu)

    def wait_checked(self, page, menu, label, message):
        """Opens the bar's `menu` and waits until `label` is checked in it,
        then closes it."""
        page.click("#%s-button" % menu)
        page.wait("(document.querySelector('#%s-list button[aria-checked=true] .label') || {}).textContent === %s"
                  % (menu, json.dumps(label)), message=message)
        page.click("#%s-button" % menu)

    def test_tracks_follow_to_the_next_episode(self):
        # behaviour#audio-tracks#scenarios#external-dub and #next-episode,
        # behaviour#subtitles-follow#scenarios#next-episode
        playlist = self.catalogue()["videos"][EP[0]]["playlist"]
        for kind in ("audio", "subtitle"):
            self.addCleanup(self.post, "/api/%s-choice" % kind, {"playlist": playlist, "label": None, "language": None})
        tv = self.device("TV follow")
        self.play_here(tv, EP[0])
        tv.click("#audio-button")
        tv.wait("document.querySelectorAll('#audio-list button').length === 2",
                message="the audio menu does not offer the file's own track and the dub")
        tv.click("#audio-button")
        before = self.player(tv, "currentTime")
        self.choose(tv, "audio", DUB)
        tv.wait("!document.getElementById('player').paused && document.getElementById('player').currentTime > %f"
                % (before + 0.5), message="the dub chosen did not go on playing")
        self.assertLess(self.player(tv, "currentTime"), before + 10, "the dub did not go on from the same moment")
        self.wait_checked(tv, "audio", DUB, "the dub is not the one checked")
        self.choose(tv, "subs", self.catalogue()["videos"][EP[0]]["subtitles"][0]["label"])
        tv.wait("document.getElementById('subtitles-bottom').textContent.includes('Hello from MiruTube')",
                message="the subtitles chosen were not drawn")
        # to the end, and on after the countdown
        tv.eval("document.getElementById('player').currentTime = %d" % (EPISODE_SECONDS - 2))
        tv.wait("location.pathname === '/watch/%s' && !document.getElementById('player').paused" % EP[1],
                timeout=30, message="the next episode did not start after the countdown")
        tv.wait("document.getElementById('subtitles-bottom').textContent.includes(%s)" % json.dumps(SECOND_LINE),
                message="the next episode did not start with the subtitles chosen on the first")
        self.wait_checked(tv, "audio", DUB, "the next episode did not start with the dub chosen on the first")

    def catalogue(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            conn.request("GET", "/api/catalogue")
            return json.loads(conn.getresponse().read())
        finally:
            conn.close()

    def details(self, page):
        """The details under the video, {label: text}."""
        return page.eval("""Object.fromEntries([...document.querySelectorAll('#media-details dt')]
            .map((dt) => [dt.textContent, dt.nextElementSibling.textContent]))""")

    def test_details_say_how_a_video_plays(self):
        # behaviour#what-plays#scenarios#converted, and a video played as it is
        laptop = self.device("Laptop details")
        laptop.goto(self.base + "/watch/" + EP[0])
        laptop.wait("!!document.querySelector('#media-details dt')", message="no details under the video")
        shown = self.details(laptop)
        self.assertIn("320×180", shown["Video"])
        self.assertIn("H.264", shown["Video"])
        self.assertIn("AAC", shown["Sound"])
        self.assertEqual(shown["Plays"], "played as it is")
        laptop.goto(self.base + "/watch/" + OLD)
        laptop.wait("(document.querySelectorAll('#media-details dt').length > 0) && "
                    "location.pathname === '/watch/%s'" % OLD)
        laptop.wait("""(() => { const d = [...document.querySelectorAll('#media-details dt')]
            .find((x) => x.textContent === 'Plays'); return !!d && d.nextElementSibling.textContent
            .startsWith('converted as it plays — '); })()""",
                    message="the details do not say the video is converted, and by which encoder")
        self.assertIn("160×90", self.details(laptop)["Video"])

    def test_tracks_chosen_on_another_device(self):
        # behaviour#devices#scenarios#remote-tracks
        playlist = self.catalogue()["videos"][EP[0]]["playlist"]
        self.addCleanup(self.post, "/api/subtitle-choice", {"playlist": playlist, "label": None, "language": None})
        tv, phone = self.device("TV tracks"), self.device("Phone tracks")
        self.play_here(tv, EP[0], at_least=2.0)
        phone.wait("document.getElementById('np-where').textContent.includes('TV tracks')",
                   message="the phone's bar does not act on the TV")
        before = self.player(tv, "currentTime")
        self.choose(phone, "subs", self.catalogue()["videos"][EP[0]]["subtitles"][0]["label"])
        phone.eval("""(() => { const v = document.getElementById('np-volume'); v.value = '0.3';
            v.dispatchEvent(new Event('input')); v.dispatchEvent(new Event('change')); })()""")
        tv.wait("document.getElementById('subtitles-bottom').textContent.includes('Hello from MiruTube')",
                message="the subtitles chosen on the phone did not show on the TV")
        tv.wait("Math.abs(document.getElementById('player').volume - 0.3) < 0.01",
                message="the volume lowered on the phone did not reach the TV")
        self.assertFalse(self.player(tv, "paused"))
        now = self.player(tv, "currentTime")
        self.assertTrue(before <= now < before + 10, "the TV did not go on from the same moment: %s, %s" % (before, now))

    def test_full_screen_video_and_its_bar(self):
        # behaviour#full-screen#scenarios#video and #paused
        laptop = self.device("Laptop full")
        laptop.goto(self.base + "/watch/" + EP[2])
        laptop.click("#fullscreen-button")
        laptop.click("#np-toggle")
        laptop.wait("!document.getElementById('player').paused && document.body.classList.contains('video-full')",
                    message="the episode did not fill the screen")
        # the pointer left over the bar, and the mouse alone
        x, y = laptop.center("#np-toggle")
        laptop.mouse(x, y)
        laptop.wait("document.body.classList.contains('bar-hidden')", timeout=10,
                    message="the bar did not hide with the pointer left over it")
        laptop.mouse(640, 300)
        laptop.wait("!document.body.classList.contains('bar-hidden')", timeout=3,
                    message="the bar did not come back when the mouse moved")
        laptop.space()
        laptop.wait("document.getElementById('player').paused")
        time.sleep(7)
        self.assertFalse(laptop.eval("document.body.classList.contains('bar-hidden')"),
                         "the bar hid while the episode stood paused")
        laptop.space()
        laptop.wait("document.body.classList.contains('bar-hidden')", timeout=10,
                    message="the bar did not hide once the episode played again")

    def home_device(self, trusts):
        """A device that opens MiruTube by the computer's name over plain
        HTTP, as a QR code does; `trusts` MiruTube's certificate or not."""
        page = self.browser.new_device()
        self.addCleanup(page.close)
        if trusts:
            page.send("Security.setIgnoreCertificateErrors", ignore=True)
        page.goto("http://%s:%d/" % (HOME_NAME, self.port))
        return page

    def test_https_quietly_where_the_certificate_is_trusted(self):
        # behaviour#secure-at-home#scenarios#trusted and #not-yet,
        # behaviour#installable#scenarios#needs-certificate
        laptop = self.home_device(trusts=False)
        laptop.wait("!!document.getElementById('library-heading').textContent")
        time.sleep(4)  # longer than the probe may take
        self.assertEqual(laptop.eval("location.protocol"), "http:", "a device not trusting it was sent to HTTPS")
        self.assertEqual(laptop.eval("[...document.querySelectorAll('.overlay:not([hidden])')].length"), 0,
                         "something was shown about HTTPS unasked")
        laptop.click("#install-button")
        laptop.wait("!document.getElementById('install-card').hidden && !document.getElementById('install-https').hidden",
                    message="Install did not say HTTPS comes first")
        self.assertTrue(laptop.eval("document.getElementById('certificate-steps').textContent.includes('Linux')"),
                        "the certificate's steps are not this laptop's system's")
        self.assertIn("Once MiruTube is open over HTTPS", laptop.eval("document.getElementById('install-steps').textContent"))
        phone = self.home_device(trusts=True)
        phone.wait("location.protocol === 'https:' && location.host === %s" % json.dumps("%s:%d" % (HOME_NAME, self.port)),
                   message="a device trusting the certificate stayed on plain HTTP")
        phone.wait("!!document.getElementById('library-heading').textContent")
