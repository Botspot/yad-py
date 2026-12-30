"""Animated pictures: GIF, WebP if there is a loader for it, and APNG, of which GTK itself only shows a still picture."""
import os
import struct
import time
import zlib

from .gtk import GdkPixbuf, GLib
from .options import warn

SIGNATURE = b'\x89PNG\r\n\x1a\n'
CACHE_SIZE = 32 << 20  # larger animations are decoded again each time they are repeated, instead of keeping all frames in memory


def load(path):
    """Returns an Animation, or None if the file is something else."""
    if not os.path.isfile(path):  # reading from a pipe here would take the picture away from whoever loads it next
        return None
    try:
        with open(path, 'rb') as file:
            start = file.read(12)
            if start.startswith(SIGNATURE):
                if not is_apng(file):
                    return None
                file.seek(0)
                return Apng(file.read())
        if start.startswith(b'GIF8') or start[:4] + start[8:] == b'RIFFWEBP':
            animation = GdkPixbuf.PixbufAnimation.new_from_file(path)
            return None if animation.is_static_image() else GtkAnimation(animation)
    except (OSError, GLib.GError, ValueError, TypeError, struct.error):
        pass  # whoever loads it as a still picture tells what is wrong with it
    return None


class Animation:
    """Shows its frames in any number of places, as long as at least one of them is visible.

    pixbuf is the current frame, and due the time when the next one follows, or None after the last one."""

    def __init__(self):
        self.places = {}
        self.timer = 0

    def attach(self, widget, show):
        """Call show(pixbuf) now, and for each frame while the widget is visible. Returns a function that ends this."""
        key = object()

        def start(*_):
            self.places[key] = show
            if not self.timer:
                if self.due is None:
                    self.rewind()
                self.due = max(self.due or 0, time.monotonic())
                self.schedule()
            show(self.pixbuf)

        def stop(*_):
            self.places.pop(key, None)
            if self.timer and not self.places:
                GLib.source_remove(self.timer)
                self.timer = 0

        def detach():
            stop()
            for handler in handlers:
                widget.disconnect(handler)
        handlers = widget.connect('map', start), widget.connect('unmap', stop)
        show(self.pixbuf)
        if widget.get_mapped():
            start()
        return detach

    def schedule(self):
        # with this priority, a busy computer shows fewer frames, but the window still reacts
        wait = max(int((self.due - time.monotonic()) * 1000), 1)
        self.timer = GLib.timeout_add(wait, self.tick, priority=GLib.PRIORITY_DEFAULT_IDLE)

    def tick(self):
        self.timer = 0
        before = self.pixbuf
        self.advance()
        if self.pixbuf is not before:
            for show in list(self.places.values()):
                show(self.pixbuf)
        if self.due is not None and self.places and not self.timer:
            self.schedule()
        return False


class Cells:
    """Plays animations in a column of a list.

    The model always contains the still pictures, and they are replaced with the current frames when they are drawn. This way,
    updating the list does not disturb the animations, and lists without any of them do not become slower. An animation stops
    while it can not be seen: redraw(pixbuf) draws the cells with this still picture again, and returns False if there are none."""

    def __init__(self, dialog, view, layout, cell, column, redraw):
        self.dialog, self.view, self.layout, self.cell, self.column, self.redraw = dialog, view, layout, cell, column, redraw
        self.animations = {}  # still picture: Animation
        self.playing = {}     # Animation: function that stops it, or None while it is being started

    def add(self, name, pixbuf):
        """Has to be called for each picture in the model."""
        animation = self.dialog.animation(name) if pixbuf else None
        if animation:
            if not self.animations:
                self.layout.set_cell_data_func(self.cell, self.draw, None)
            self.animations[pixbuf] = animation

    def draw(self, _, cell, model, row, *__):
        pixbuf = model.get_value(row, self.column)
        animation = self.animations.get(pixbuf)
        if animation:
            cell.set_property('pixbuf', animation.pixbuf)
            if animation not in self.playing:
                self.playing[animation] = None
                self.playing[animation] = animation.attach(self.view, lambda _: self.show(animation, pixbuf))

    def show(self, animation, pixbuf):
        stop = self.playing[animation]
        if stop and not self.redraw(pixbuf):
            stop()
            del self.playing[animation]


class GtkAnimation(Animation):
    """The formats that GTK can play."""

    def __init__(self, animation):
        super().__init__()
        self.animation = animation
        self.rewind()

    def rewind(self):
        self.frames = self.animation.get_iter(None)
        self.update()

    def update(self):
        self.pixbuf = self.frames.get_pixbuf().copy()  # it can be the same object for all frames
        self.wait()

    def wait(self):
        delay = self.frames.get_delay_time()
        self.due = None if delay < 0 else time.monotonic() + max(delay, 10) / 1000

    def advance(self):
        if self.frames.advance(None):
            self.update()
        else:
            self.wait()


# --- APNG: https://www.w3.org/TR/png-3/#apng-frame-based-animation ---

def is_apng(file):
    """Look for the acTL chunk, which is before the data of the picture."""
    file.seek(len(SIGNATURE))
    while True:
        head = file.read(8)
        if len(head) < 8 or head[4:] in (b'IDAT', b'IEND'):
            return False
        if head[4:] == b'acTL':
            return True
        file.seek(int.from_bytes(head[:4], 'big') + 4, 1)


def read_chunks(data):
    position = len(SIGNATURE)
    while position + 12 <= len(data):
        length, kind = struct.unpack_from('>I4s', data, position)
        yield kind, data[position + 8:position + 8 + length]
        position += length + 12


def chunk(kind, body):
    return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))


class Frame:
    def __init__(self, body):
        _, self.width, self.height, self.x, self.y, delay, unit, self.dispose, self.blend = struct.unpack('>5I2H2B', body)
        self.delay = delay / (unit or 100)
        if self.delay <= 0.01:
            self.delay = 0.1  # like web browsers, as this usually means that nobody has set it
        self.data = []


class Apng(Animation):
    """Each frame is a normal picture that covers a part of the previous one. GTK can load it after giving it the header of a PNG file."""

    def __init__(self, data):
        super().__init__()
        self.shared, self.plays, frames = b'', 0, []
        for kind, body in read_chunks(data):
            if kind == b'IHDR':
                self.header = body
            elif kind in (b'PLTE', b'tRNS'):
                self.shared += chunk(kind, body)
            elif kind == b'acTL':
                self.plays = struct.unpack('>2I', body)[1]
            elif kind == b'fcTL':
                frames.append(Frame(body))
            elif kind == b'IDAT' and frames:  # otherwise it is only for programs that cannot play it
                frames[-1].data.append(body)
            elif kind == b'fdAT' and frames:
                frames[-1].data.append(body[4:])
        self.frames = [frame for frame in frames if frame.data]
        width, height = struct.unpack_from('>2I', self.header)
        if not self.frames or any(frame.x + frame.width > width or frame.y + frame.height > height for frame in self.frames):
            raise ValueError('broken animation')
        self.canvas = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, width, height)
        self.cache = [] if len(self.frames) * width * height * 4 <= CACHE_SIZE else None
        self.rewind()

    def rewind(self):
        self.number = self.played = 0
        self.pixbuf = self.get_frame(0)
        self.due = time.monotonic() + self.frames[0].delay

    def advance(self):
        self.number += 1
        if self.number == len(self.frames):
            self.number = 0
            self.played += 1
            if self.played == self.plays or len(self.frames) == 1:
                self.due = None
                return
        try:
            self.pixbuf = self.get_frame(self.number)
        except (GLib.GError, TypeError) as error:
            warn(f'broken animation: {error}')
            self.due = None
            return
        self.due = max(self.due + self.frames[self.number].delay, time.monotonic())

    def get_frame(self, number):
        if self.cache and number < len(self.cache):
            return self.cache[number]
        pixbuf = self.draw(number)
        if self.cache is not None:
            self.cache.append(pixbuf)
        return pixbuf

    def draw(self, number):
        """Draw a frame on top of the previous one."""
        frame, canvas = self.frames[number], self.canvas
        if number == 0:
            canvas.fill(0)
        picture = self.decode(frame)
        area = canvas.new_subpixbuf(frame.x, frame.y, frame.width, frame.height)
        before = area.copy() if frame.dispose == 2 else None
        if frame.blend:
            picture.composite(area, 0, 0, frame.width, frame.height, 0, 0, 1, 1, GdkPixbuf.InterpType.NEAREST, 255)
        else:
            picture.copy_area(0, 0, frame.width, frame.height, area, 0, 0)
        result = canvas.copy()
        # what the next frame is drawn on
        if frame.dispose == 1:
            area.fill(0)
        elif before:
            before.copy_area(0, 0, frame.width, frame.height, area, 0, 0)
        return result

    def decode(self, frame):
        loader = GdkPixbuf.PixbufLoader.new_with_type('png')
        try:
            loader.write_bytes(GLib.Bytes.new(b''.join((
                SIGNATURE, chunk(b'IHDR', struct.pack('>2I', frame.width, frame.height) + self.header[8:]), self.shared,
                *(chunk(b'IDAT', body) for body in frame.data), chunk(b'IEND', b'')))))
        finally:
            loader.close()
        return loader.get_pixbuf().add_alpha(False, 0, 0, 0)
