"""downloads: a torrent of a series downloaded from a seeder on this computer
comes in its order and each episode enters the library as it completes, goes
on seeding from there, and stops seeding with its files kept when seeding is
turned off; a torrent paused gets nothing more until resumed and stays paused
across a restart, and so does a link; a torrent that failed writing its files
gets the rest once the cause is gone and it is resumed, after a restart too,
out of the upload mode a full disk leaves it in and with what it had checked
again, as is one added again after a restart in upload mode, and so does a
link whose yt-dlp ended halfway, while a torrent that failed with its files in
place is not resumed; a torrent deleted, unfinished or seeding, takes back
what it brought, its .torrent and resume data included; a plain link to a
video is fetched by yt-dlp into the library (behaviour#uploads); saves made
from many threads at once all succeed, the latest jobs kept.

Needs libtorrent and yt-dlp, which the image has; each part is skipped where
its tool is missing — run them in the image (tests#container)."""

import functools
import http.server
import json
import os
import shutil
import socket
import tempfile
import threading
import time
import unittest

from mirutube import downloads
from mirutube.downloads import Downloads
from mirutube.library import Library
from tests.test_media import ffmpeg

lt = downloads.lt
NO_NETWORK = {"enable_dht": False, "enable_lsd": False, "enable_upnp": False, "enable_natpmp": False}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_videos(folder, names, seconds=2):
    os.makedirs(folder, exist_ok=True)
    for name in names:
        ffmpeg("-f", "lavfi", "-i", "testsrc=size=64x36:rate=10:duration=%d" % seconds, "-c:v", "libx264",
               "-preset", "ultrafast", "-pix_fmt", "yuv420p", os.path.join(folder, name))


def paused(handle):
    """Whether libtorrent holds a torrent paused, across its versions."""
    flags = getattr(lt, "torrent_flags", None)
    status = handle.status()
    return bool(status.flags & flags.paused) if flags is not None else status.paused


def upload_mode(handle):
    """Whether libtorrent holds a torrent in upload mode, across its versions."""
    flags = getattr(lt, "torrent_flags", None)
    status = handle.status()
    return bool(status.flags & flags.upload_mode) if flags is not None else status.upload_mode


def put_in_upload_mode(handle):
    """What libtorrent does to a torrent that meets a full disk."""
    flags = getattr(lt, "torrent_flags", None)
    if flags is not None:
        handle.set_flags(flags.upload_mode)
    else:
        handle.set_upload_mode(True)


def seeding_from(test, handle, port):
    """Waits for a torrent to download from the seeder at `port` and seed,
    telling it of the seeder again on every look: the check of a torrent
    resumed after a failure starts in its own time and drops its peers, and so
    does one told of while it checks."""
    def seeding():
        handle.connect_peer(("127.0.0.1", port))
        return test.dl.job(test.job_id)["state"] == "seeding"
    wait(test, seeding)


def wait(test, what, timeout=60):
    deadline = time.monotonic() + timeout
    while not what():
        if time.monotonic() > deadline:
            raise AssertionError("it did not happen in %d seconds" % timeout)
        time.sleep(0.2)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="mirutube-downloads-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.lib = os.path.join(self.tmp, "library")
        os.makedirs(self.lib)
        self.library = Library([self.lib], probe=lambda path: {"duration": 2.0})
        self.seed = {"seed_torrents": True}
        self.dl = self.start()

    def start(self):
        """Downloads on the test's data folder — again, for a restart."""
        # the seeder is tried again a second after a drop, not libtorrent's minute
        dl = Downloads(os.path.join(self.tmp, "data"), self.library, lambda: dict(self.seed), lambda: None,
                       torrent_settings=dict(NO_NETWORK, listen_interfaces="127.0.0.1:%d" % free_port(),
                                             min_reconnect_time=1))
        self.addCleanup(dl.close)
        return dl

    def kept(self, job_id):
        """What the data folder keeps of a torrent: its .torrent and resume data."""
        folder = os.path.join(self.tmp, "data", "torrents")
        return sorted(n for n in os.listdir(folder) if n.startswith(job_id)) if os.path.isdir(folder) else []


@unittest.skipIf(lt is None, "libtorrent is not installed")
class Torrents(Base):
    def make_torrent(self):
        """A series of three episodes with a subtitles folder, and a seeder
        for it on this computer."""
        source = os.path.join(self.tmp, "source")
        show = os.path.join(source, "Show")
        make_videos(show, ["Show - %02d.mp4" % n for n in (1, 2, 3)])
        os.makedirs(os.path.join(show, "Subs"))
        with open(os.path.join(show, "Subs", "Show - 01.srt"), "w") as f:
            f.write("1\n00:00:00,500 --> 00:00:01,500\nHello\n")
        fs = lt.file_storage()
        lt.add_files(fs, show)
        made = lt.create_torrent(fs, 16 * 1024)
        lt.set_piece_hashes(made, source)
        data = lt.bencode(made.generate())
        seeder = lt.session(dict(NO_NETWORK, listen_interfaces="127.0.0.1:%d" % free_port()))
        params = lt.add_torrent_params()
        params.ti = lt.torrent_info(lt.bdecode(data))
        params.save_path = source
        handle = seeder.add_torrent(params)
        wait(self, lambda: handle.status().is_seeding, 30)
        self.seeder = seeder  # kept alive for the test
        return data, seeder.listen_port()

    def test_episodes_arrive_and_seed(self):
        # behaviour#uploads#scenarios#first-episode
        data, port = self.make_torrent()
        job = self.dl.start_torrent("library", data=data)
        self.assertEqual(job["into"], "library/Show")
        self.dl.live[job["id"]]["handle"].connect_peer(("127.0.0.1", port))
        wait(self, lambda: self.dl.job(job["id"])["state"] == "seeding")
        for name in ("Show - 01.mp4", "Show - 02.mp4", "Show - 03.mp4", "Subs/Show - 01.srt"):
            self.assertTrue(os.path.isfile(os.path.join(self.lib, "Show", name)), name)
        # nothing is left incoming: every file moved into the library
        left = [f for _, _, files in os.walk(os.path.join(self.lib, ".mirutube-incoming")) for f in files]
        self.assertEqual(left, [])
        # seeding goes on from the files in the library
        handle = self.dl.live[job["id"]]["handle"]
        self.assertTrue(handle.status().is_seeding)
        # until seeding is turned off: the files stay, and the job is done (downloads#torrent)
        self.seed["seed_torrents"] = False
        wait(self, lambda: self.dl.job(job["id"])["state"] == "done", 10)
        self.assertTrue(os.path.isfile(os.path.join(self.lib, "Show", "Show - 03.mp4")))

    def test_delete_seeding_takes_back_everything(self):
        # behaviour#uploads#scenarios#delete-done
        data, port = self.make_torrent()
        job = self.dl.start_torrent("library", data=data)
        self.dl.live[job["id"]]["handle"].connect_peer(("127.0.0.1", port))
        wait(self, lambda: self.dl.job(job["id"])["state"] == "seeding")
        self.assertTrue(os.path.isfile(os.path.join(self.lib, "Show", "Show - 01.mp4")))
        self.dl.delete(job["id"])
        self.assertIsNone(self.dl.job(job["id"]))
        self.assertFalse(os.path.exists(os.path.join(self.lib, "Show")))
        self.assertEqual(self.kept(job["id"]), [])
        self.assertEqual(len(self.dl.session.get_torrents()), 0)

    def test_delete_unfinished_takes_back_everything(self):
        # behaviour#uploads#scenarios#delete-unfinished: no peer, so nothing finishes
        data, _ = self.make_torrent()
        job = self.dl.start_torrent("library", data=data)
        self.assertEqual(self.kept(job["id"]), [job["id"] + ".torrent"])
        self.dl.delete(job["id"])
        self.assertIsNone(self.dl.job(job["id"]))
        self.assertFalse(os.path.exists(os.path.join(self.lib, "Show")))
        self.assertFalse(os.path.exists(os.path.join(self.lib, ".mirutube-incoming", job["id"])))
        self.assertEqual(self.kept(job["id"]), [])

    def test_pause_holds_across_a_restart(self):
        # behaviour#uploads#scenarios#pause, for a torrent
        rechecks = self.rechecks()
        data, port = self.make_torrent()
        job = self.dl.start_torrent("library", data=data)
        self.dl.pause(job["id"])
        self.assertEqual(self.dl.job(job["id"])["state"], "paused")
        self.assertTrue(paused(self.dl.live[job["id"]]["handle"]))
        self.dl.live[job["id"]]["handle"].connect_peer(("127.0.0.1", port))
        time.sleep(2)
        self.assertFalse(os.path.exists(os.path.join(self.lib, "Show")))  # nothing more comes
        self.dl.close()
        self.dl = self.start()
        self.assertEqual(self.dl.job(job["id"])["state"], "paused")
        handle = self.dl.live[job["id"]]["handle"]
        self.assertTrue(paused(handle))
        self.dl.resume(job["id"])
        self.assertEqual(self.dl.job(job["id"])["state"], "downloading")
        self.assertEqual(rechecks, [])  # a pause leaves nothing to check again
        handle.connect_peer(("127.0.0.1", port))
        wait(self, lambda: self.dl.job(job["id"])["state"] == "seeding")
        self.assertTrue(os.path.isfile(os.path.join(self.lib, "Show", "Show - 03.mp4")))

    def test_failed_goes_on_when_resumed(self):
        # behaviour#uploads#scenarios#disk-full, resumed in the same session:
        # the torrent's error is cleared
        self.fail_and_resume(restart=False)

    def test_failed_goes_on_when_resumed_after_a_restart(self):
        # behaviour#uploads#scenarios#disk-full, after a restart: the torrent
        # is added again from its resume data
        self.fail_and_resume(restart=True)

    def rechecks(self):
        """How many times what a torrent downloaded is checked again."""
        calls = []
        real = downloads._recheck
        downloads._recheck = lambda handle: (calls.append(handle), real(handle))
        self.addCleanup(setattr, downloads, "_recheck", real)
        return calls

    def fail_and_resume(self, restart):
        # a file where the torrent's folder goes makes its writes fail, as a
        # full disk does
        rechecks = self.rechecks()
        data, port = self.make_torrent()
        job = self.dl.start_torrent("library", data=data)
        blocker = os.path.join(self.lib, ".mirutube-incoming", job["id"], "Show")
        with open(blocker, "w") as f:
            f.write("in the way")
        self.dl.live[job["id"]]["handle"].connect_peer(("127.0.0.1", port))
        wait(self, lambda: self.dl.job(job["id"])["state"] == "failed")
        time.sleep(2)  # every write the error stopped has said so, as long before anyone frees space
        put_in_upload_mode(self.dl.live[job["id"]]["handle"])  # as a full disk leaves it
        shown = next(j for j in self.dl.snapshot() if j["id"] == job["id"])
        self.assertTrue(shown["resumable"])
        self.assertTrue(shown["reason"])
        if restart:  # a failed one stays failed across a restart, until it is resumed
            self.dl.close()
            self.dl = self.start()
            self.assertEqual(self.dl.job(job["id"])["state"], "failed")
        os.remove(blocker)  # the cause is gone, as space freed is
        self.dl.resume(job["id"])
        self.assertEqual(self.dl.job(job["id"])["state"], "downloading")
        self.assertIsNone(self.dl.job(job["id"])["reason"])
        self.assertFalse(upload_mode(self.dl.live[job["id"]]["handle"]))
        self.assertEqual(len(rechecks), 1)  # what it had is checked again, once
        self.job_id = job["id"]
        seeding_from(self, self.dl.live[job["id"]]["handle"], port)
        self.assertTrue(os.path.isfile(os.path.join(self.lib, "Show", "Show - 03.mp4")))

    def test_upload_mode_is_left_after_a_restart(self):
        # downloads#pause: a torrent downloading again, its resume data saved
        # in upload mode from a full disk, asks for pieces after a restart
        rechecks = self.rechecks()
        data, port = self.make_torrent()
        job = self.dl.start_torrent("library", data=data)
        put_in_upload_mode(self.dl.live[job["id"]]["handle"])
        self.dl.close()
        self.dl = self.start()
        handle = self.dl.live[job["id"]]["handle"]
        self.assertFalse(upload_mode(handle))
        self.assertEqual(len(rechecks), 1)  # the trace of a full disk: what it had is checked again
        self.job_id = job["id"]
        seeding_from(self, handle, port)

    def test_failed_with_its_files_in_place_is_not_resumed(self):
        # downloads#pause: a seeded file gone from disk is not downloaded again
        data, port = self.make_torrent()
        job = self.dl.start_torrent("library", data=data)
        self.dl.live[job["id"]]["handle"].connect_peer(("127.0.0.1", port))
        wait(self, lambda: self.dl.job(job["id"])["state"] == "seeding")
        self.dl._fail(self.dl.job(job["id"]), "a seeded file is gone")
        self.assertFalse(next(j for j in self.dl.snapshot() if j["id"] == job["id"])["resumable"])
        with self.assertRaises(downloads.NotSupported):
            self.dl.resume(job["id"])

    def test_not_a_torrent(self):
        with self.assertRaises(downloads.NotSupported):
            self.dl.start_torrent("library", data=b"not a torrent")


@unittest.skipIf(shutil.which("yt-dlp") is None, "yt-dlp is not installed")
class Links(Base):
    def test_a_link_to_a_video(self):
        # behaviour#uploads#scenarios#link, with a plain link to a file
        served = os.path.join(self.tmp, "served")
        make_videos(served, ["clip.mp4"])
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=served)
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        job = self.dl.start_link("library", "http://127.0.0.1:%d/clip.mp4" % httpd.server_address[1])
        wait(self, lambda: self.dl.job(job["id"])["state"] in ("done", "failed"))
        self.assertEqual(self.dl.job(job["id"])["state"], "done", self.dl.job(job["id"]).get("reason"))
        placed = [f for f in os.listdir(self.lib) if f.endswith(".mp4")]
        self.assertEqual(len(placed), 1, os.listdir(self.lib))

    def slow_link(self):
        """A link to a video on a server that sends it slowly, so it is still
        coming when the test acts on it."""
        served = os.path.join(self.tmp, "served")
        make_videos(served, ["slow.mp4"], seconds=20)

        class Slow(http.server.SimpleHTTPRequestHandler):
            def copyfile(self, source, outputfile):
                while chunk := source.read(512):
                    outputfile.write(chunk)
                    outputfile.flush()
                    time.sleep(0.05)

            def log_message(self, *args):
                pass
        class Quiet(http.server.ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                pass  # yt-dlp ended on pause breaks the connection, as it should
        httpd = Quiet(("127.0.0.1", 0), functools.partial(Slow, directory=served))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        return "http://127.0.0.1:%d/slow.mp4" % httpd.server_address[1]

    def test_a_link_paused_holds_across_a_restart(self):
        # behaviour#uploads#scenarios#pause
        job = self.dl.start_link("library", self.slow_link())
        wait(self, lambda: self.dl.live.get(job["id"], {}).get("proc") is not None, 60)
        self.dl.pause(job["id"])
        self.assertEqual(self.dl.job(job["id"])["state"], "paused")
        wait(self, lambda: self.dl.live[job["id"]].get("proc") is None, 10)  # yt-dlp has ended
        time.sleep(1)
        self.assertEqual([f for f in os.listdir(self.lib) if f.endswith(".mp4")], [])
        self.dl.close()
        self.dl = self.start()
        time.sleep(1)  # a paused link is not started again with the server
        self.assertEqual(self.dl.job(job["id"])["state"], "paused")
        self.assertNotIn("proc", self.dl.live.get(job["id"], {}))
        self.dl.resume(job["id"])
        wait(self, lambda: self.dl.job(job["id"])["state"] in ("done", "failed"), 120)
        self.assertEqual(self.dl.job(job["id"])["state"], "done", self.dl.job(job["id"]).get("reason"))
        self.assertEqual(len([f for f in os.listdir(self.lib) if f.endswith(".mp4")]), 1, os.listdir(self.lib))

    def test_a_link_failed_goes_on_when_resumed(self):
        # downloads#pause: yt-dlp ended halfway, as a full disk ends it — the
        # link was read, so it is not called unsupported, and resume fetches it
        job = self.dl.start_link("library", self.slow_link())
        wait(self, lambda: self.dl.live.get(job["id"], {}).get("proc") is not None, 60)
        time.sleep(1)
        self.dl.live[job["id"]]["proc"].kill()
        wait(self, lambda: self.dl.job(job["id"])["state"] == "failed", 10)
        self.assertNotIn("not supported", self.dl.job(job["id"])["reason"])
        self.assertTrue(next(j for j in self.dl.snapshot() if j["id"] == job["id"])["resumable"])
        self.dl.resume(job["id"])
        wait(self, lambda: self.dl.job(job["id"])["state"] in ("done", "failed"), 120)
        self.assertEqual(self.dl.job(job["id"])["state"], "done", self.dl.job(job["id"]).get("reason"))
        self.assertEqual(len([f for f in os.listdir(self.lib) if f.endswith(".mp4")]), 1, os.listdir(self.lib))

    def test_a_link_nothing_reads(self):
        # behaviour#uploads#scenarios#not-supported
        job = self.dl.start_link("library", "http://127.0.0.1:%d/nothing" % free_port())
        wait(self, lambda: self.dl.job(job["id"])["state"] in ("done", "failed"))
        state = self.dl.job(job["id"])
        self.assertEqual(state["state"], "failed")
        self.assertIn("not supported", state["reason"])
        self.assertEqual([f for f in os.listdir(self.lib) if not f.startswith(".")], [])


class Saving(unittest.TestCase):
    def test_saves_at_once_from_many_threads(self):
        # downloads#fields#jobs: a torrent's alerts, a link's yt-dlp and a
        # page's request save at once, and none loses the file under another
        tmp = tempfile.mkdtemp(prefix="mirutube-saving-")
        self.addCleanup(shutil.rmtree, tmp, True)
        library = Library([os.path.join(tmp, "library")], probe=lambda path: {"duration": 2.0})
        dl = Downloads(os.path.join(tmp, "data"), library, lambda: {}, lambda: None)
        self.addCleanup(dl.close)
        failures = []

        def save(n):
            for i in range(200):
                with dl._lock:
                    dl.jobs["job-%d" % n] = {"id": "job-%d" % n, "created": n, "saved": i}
                try:
                    dl._save()
                except Exception as e:  # noqa: BLE001 — what the test is about
                    failures.append(e)

        threads = [threading.Thread(target=save, args=(n,)) for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(failures[:3], [])
        with open(os.path.join(tmp, "data", "downloads.json"), encoding="utf-8") as f:
            kept = {j["id"]: j["saved"] for j in json.load(f)}
        # the last save took every job as it ended
        self.assertEqual(kept, {"job-%d" % n: 199 for n in range(8)})


class Names(unittest.TestCase):
    def test_names_are_cleaned(self):
        # behaviour#library-only#scenarios#upload-dot-dot
        self.assertEqual(downloads.clean_path("../../.bashrc"), ".bashrc")
        self.assertEqual(downloads.clean_path("/etc/passwd"), "etc/passwd")
        self.assertEqual(downloads.clean_path("a\\..\\..\\b.mp4"), "a/b.mp4")
        self.assertEqual(downloads.clean_path('Show: "Best"?.mkv'), "Show_ _Best__.mkv")
        self.assertIsNone(downloads.clean_path("../.."))
