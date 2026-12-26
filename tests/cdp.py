"""A small Chrome DevTools Protocol client on the standard library alone, for
tests#browser: a WebSocket of its own (RFC 6455, the client's half), pages in
browser contexts of their own — each a device with its own storage — and
what the tests do with a page: evaluate script, wait for it to be true, click
as a user does, choose files, and read a pixel of what it shows."""

import base64
import http.client
import json
import os
import queue
import socket
import struct
import threading
import time
import zlib
from urllib.parse import urlsplit


class WebSocket:
    """One WebSocket connection, text messages only."""

    def __init__(self, url, timeout=30):
        u = urlsplit(url)
        self.sock = socket.create_connection((u.hostname, u.port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        path = u.path + ("?" + u.query if u.query else "")
        self.sock.sendall(("GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           "Sec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n"
                           % (path, u.hostname, u.port, key)).encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(1)
            if not chunk:
                raise ConnectionError("the browser closed the connection")
            head += chunk
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError("no WebSocket: %r" % head[:200])
        self.sock.settimeout(None)
        self._send_lock = threading.Lock()

    def _read(self, n):
        data = b""
        while len(data) < n:
            chunk = self.sock.recv(n - len(data))
            if not chunk:
                raise ConnectionError("closed")
            data += chunk
        return data

    def send(self, text, opcode=0x1):
        payload = text.encode() if isinstance(text, str) else text
        n = len(payload)
        header = bytes([0x80 | opcode])
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 1 << 16:
            header += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        with self._send_lock:
            self.sock.sendall(header + mask + masked)

    def recv(self):
        """The next text message; answers pings, ends on close."""
        message = b""
        while True:
            b1, b2 = self._read(2)
            opcode, n = b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            payload = self._read(n)
            if opcode == 0x8:
                raise ConnectionError("closed")
            if opcode == 0x9:
                self.send(payload, 0xA)
                continue
            if opcode in (0x0, 0x1, 0x2):
                message += payload
                if b1 & 0x80:
                    return message.decode("utf-8", "replace")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class Session:
    """A DevTools connection: commands answered by id, events queued."""

    def __init__(self, url):
        self.ws = WebSocket(url)
        self._id = 0
        self._lock = threading.Lock()
        self._waiting = {}
        self.events = queue.Queue()
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        try:
            while True:
                msg = json.loads(self.ws.recv())
                if "id" in msg:
                    q = self._waiting.pop(msg["id"], None)
                    if q is not None:
                        q.put(msg)
                else:
                    self.events.put(msg)
        except (OSError, ConnectionError, ValueError):
            for q in list(self._waiting.values()):
                q.put({"error": {"message": "the browser went away"}})

    def send(self, method, timeout=30, **params):
        with self._lock:
            self._id += 1
            i = self._id
            q = queue.Queue()
            self._waiting[i] = q
        self.ws.send(json.dumps({"id": i, "method": method, "params": params}))
        try:
            msg = q.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError("%s got no answer" % method) from None
        if "error" in msg:
            raise RuntimeError("%s: %s" % (method, msg["error"].get("message")))
        return msg.get("result", {})

    def close(self):
        self.ws.close()


class Browser:
    """A Chromium with its DevTools on `port`."""

    def __init__(self, port, timeout=60):
        self.port = port
        deadline = time.monotonic() + timeout
        while True:
            try:
                version = self._json("/json/version")
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.3)
        self.session = Session(version["webSocketDebuggerUrl"])

    def _json(self, path):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("GET", path)
            return json.loads(conn.getresponse().read())
        finally:
            conn.close()

    def new_device(self, width=1280, height=720):
        """A page in a browser context of its own: storage of its own, so it
        is a device of its own, and never touched until a test touches it."""
        context = self.session.send("Target.createBrowserContext")["browserContextId"]
        target = self.session.send("Target.createTarget", url="about:blank", browserContextId=context,
                                   width=width, height=height)["targetId"]
        page = Page(Session("ws://127.0.0.1:%d/devtools/page/%s" % (self.port, target)), self.session, context)
        page.send("Page.enable")
        page.send("Runtime.enable")
        page.send("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1,
                  mobile=False)
        return page

    def close(self):
        self.session.close()


class Page:
    def __init__(self, session, browser=None, context=None):
        self.session = session
        self.browser = browser    # the browser's own session, which closes the page's context
        self.context = context

    def send(self, method, **params):
        return self.session.send(method, **params)

    def goto(self, url):
        self.send("Page.navigate", url=url)
        self.wait("document.readyState === 'complete' && !!document.getElementById('now-playing')")

    def eval(self, expression):
        """The value of a script, awaited when it is a promise."""
        r = self.send("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            raise RuntimeError("script failed: %s" % json.dumps(r["exceptionDetails"])[:800])
        return r["result"].get("value")

    def wait(self, expression, timeout=20, message=None):
        """Waits until a script is true, and returns its value."""
        deadline = time.monotonic() + timeout
        while True:
            value = self.eval(expression)
            if value:
                return value
            if time.monotonic() > deadline:
                raise AssertionError(message or "never true: %s" % expression)
            time.sleep(0.2)

    def center(self, selector):
        box = self.eval("(() => { const e = document.querySelector(%s); if (!e) return null;"
                        " const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()"
                        % json.dumps(selector))
        if not box:
            raise AssertionError("nothing to click: " + selector)
        return box

    def click(self, selector):
        """A click as a user's: it counts as a touch of the page, which lets it
        start sound and go full screen."""
        self.click_at(*self.center(selector))

    def click_at(self, x, y):
        """A user's click on whatever is at (x, y) on the page."""
        self.mouse(x, y)
        for kind in ("mousePressed", "mouseReleased"):
            self.send("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)

    def mouse(self, x, y):
        self.send("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)

    def space(self):
        """Space pressed and released, as a keyboard sends it, to whatever has
        the focus."""
        self.send("Input.dispatchKeyEvent", type="keyDown", key=" ", code="Space",
                  windowsVirtualKeyCode=32, text=" ")
        self.send("Input.dispatchKeyEvent", type="keyUp", key=" ", code="Space", windowsVirtualKeyCode=32)

    # what a keyboard sends for a key: its key code, and where it is
    KEYS = {"ArrowLeft": (37, "ArrowLeft"), "ArrowRight": (39, "ArrowRight"), "ArrowUp": (38, "ArrowUp"),
            "ArrowDown": (40, "ArrowDown")}

    def press(self, key, code=None, shift=False, text=None):
        """A key pressed and released to whatever has the focus: `key` what it
        types or names (`j`, `а`, `ArrowLeft`), `code` where it is on the
        keyboard (`KeyJ`, `KeyF`), with Shift held when `shift`."""
        if key in self.KEYS:
            vk, code = self.KEYS[key]
        else:
            code = code or "Key" + key.upper()
            vk = ord(code[-1]) if code.startswith("Key") else ord(key.upper())
            text = key if text is None else text
        down = dict(type="keyDown", key=key, code=code, windowsVirtualKeyCode=vk, modifiers=8 if shift else 0)
        if text:
            down["text"] = text
        self.send("Input.dispatchKeyEvent", **down)
        self.send("Input.dispatchKeyEvent", type="keyUp", key=key, code=code, windowsVirtualKeyCode=vk,
                  modifiers=8 if shift else 0)

    def type(self, text):
        """`text` typed into whatever has the focus, as a keyboard would."""
        self.send("Input.insertText", text=text)

    def pixel(self, x, y):
        """The colour, (r, g, b), the page shows at (x, y) in CSS pixels, read
        from a screenshot of that one pixel."""
        return self.column(x, y, 1)[0]

    def column(self, x, y, height):
        """The colours, (r, g, b) from the top down, the page shows in the
        column of CSS pixels at `x` from `y` down `height` pixels."""
        return [row[0] for row in self.pixels(x, y, 1, height)]

    def row(self, x, y, width):
        """The colours, (r, g, b) from left to right, the page shows in the
        row of CSS pixels at `y` from `x` across `width` pixels."""
        return self.pixels(x, y, width, 1)[0]

    def pixels(self, x, y, width, height):
        """The colours the page shows in a box of CSS pixels, as rows."""
        shot = self.send("Page.captureScreenshot", format="png",
                         clip={"x": x, "y": y, "width": max(1, int(width)), "height": max(1, int(height)), "scale": 1})
        return png_rows(base64.b64decode(shot["data"]))

    def set_files(self, selector, paths):
        """Chooses files in a file input, as its picker does."""
        root = self.send("DOM.getDocument")["root"]["nodeId"]
        node = self.send("DOM.querySelector", nodeId=root, selector=selector)["nodeId"]
        self.send("DOM.setFileInputFiles", files=list(paths), nodeId=node)

    def close(self):
        """Closes the page with its browser context, so a device a test is
        done with stops running — its event stream, its player — rather than
        piling up beside the next tests' devices."""
        self.session.close()
        if self.browser is not None and self.context is not None:
            try:
                self.browser.send("Target.disposeBrowserContext", browserContextId=self.context)
            except Exception:
                pass  # the browser is going away with the test anyway
            self.context = None


def png_rows(data):
    """The pixels of an 8-bit RGB or RGBA PNG, as rows of (r, g, b): enough for
    the screenshots Page.column takes."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    at, idat = 8, b""
    width = height = depth = colour = interlace = None
    while at < len(data):
        length = struct.unpack(">I", data[at:at + 4])[0]
        kind, body = data[at + 4:at + 8], data[at + 8:at + 8 + length]
        if kind == b"IHDR":
            width, height = struct.unpack(">II", body[:8])
            depth, colour, interlace = body[8], body[9], body[12]
        elif kind == b"IDAT":
            idat += body
        at += 12 + length
    if depth != 8 or colour not in (2, 6) or interlace:
        raise ValueError("a PNG of another kind than 8-bit RGB or RGBA, not interlaced")
    bpp = 3 if colour == 2 else 4
    stride = width * bpp
    raw = zlib.decompress(idat)
    rows, prior = [], bytearray(stride)
    for r in range(height):
        kind = raw[r * (stride + 1)]
        line = bytearray(raw[r * (stride + 1) + 1:(r + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prior[i]
            c = prior[i - bpp] if i >= bpp else 0
            if kind == 1:
                line[i] = (line[i] + a) & 0xFF
            elif kind == 2:
                line[i] = (line[i] + b) & 0xFF
            elif kind == 3:
                line[i] = (line[i] + (a + b) // 2) & 0xFF
            elif kind == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 0xFF
        rows.append([tuple(line[k:k + 3]) for k in range(0, stride, bpp)])
        prior = line
    return rows
