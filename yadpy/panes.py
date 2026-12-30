"""Host side of panes: dialogs of other processes that are shown in this window. See client.py for the protocol."""
import _socket
import os
import signal
import sys

from .client import socket_folder, socket_path
from .dialog import CANCEL, ESC, HORIZONTAL, VERTICAL, Dialog
from .gtk import GLib, Gtk
from .options import OptionError, parse, strcompress, warn

LEFT, RIGHT, TOP, BOTTOM = 'left', 'right', 'top', 'bottom'
INPUT_DIALOGS = ('entry', 'form', 'scale', 'file')  # these take the keyboard focus when they appear in a pane


class Pane:
    """A place for a dialog of another process."""

    def __init__(self, host, text='', border=0):
        self.host = host
        self.dialog = None
        self.client = None
        self.newest = {}  # process ID of a list -> number of its latest selection that has used this pane
        self.on_change = lambda: None
        self.content = Gtk.Box(orientation=VERTICAL, name='yad-pane', visible=True, border_width=border)
        self.placeholder = Gtk.Label(name='yad-pane-text', wrap=True, justify=Gtk.Justification.CENTER, visible=True)
        self.widget = self.placeholder
        self.content.pack_start(self.placeholder, True, True, 0)
        if text:
            host.window.dialog.set_text(self.placeholder, strcompress(text))

    def show(self, widget):
        old, self.widget = self.widget, widget
        if old is widget:
            return
        self.content.remove(old)
        self.content.pack_start(widget, True, True, 0)
        if old is not self.placeholder:
            old.destroy()
        self.on_change()

    def outdated(self, selection):
        """Whether a command comes from a row that was selected before the one that this pane shows.

        Moving through a list quickly starts a --select-action for each row, all at the same time. A slow one could finish last."""
        source, _, number = selection.partition(':')
        if not number.isdigit():
            return False  # not started by a --select-action
        if int(number) < self.newest.get(source, 0):
            return True
        self.newest[source] = int(number)
        return False

    def open(self, dialog, client):
        """Show a dialog, and end the previous one. The old one stays visible until the new one is ready."""
        widget = dialog.build()
        old, self.dialog, self.client = self.dialog, dialog, client
        self.show(widget)
        if old:
            old.close(ESC)
        if dialog.code is None and dialog.view and dialog.options.dialog in INPUT_DIALOGS and not dialog.options.no_focus:
            dialog.view.focus()

    def closed(self, dialog):
        if dialog is self.dialog:
            self.dialog = self.client = None
            self.show(self.placeholder)


class Client:
    """Connection to one yad process that wants to show a dialog here."""

    def __init__(self, server, connection):
        self.server, self.connection = server, connection
        self.data = b''
        self.fds = []
        self.dialog = None
        connection.setblocking(False)
        self.watch = GLib.io_add_watch(connection.fileno(), GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN | GLib.IOCondition.HUP, self.ready)

    def ready(self, *_):
        try:
            data, extra, _, _ = self.connection.recvmsg(1 << 18, 256)
        except BlockingIOError:
            return True
        except OSError:
            data, extra = b'', ()
        for level, kind, numbers in extra:
            if level == _socket.SOL_SOCKET and kind == _socket.SCM_RIGHTS:
                for start in range(0, len(numbers) - 3, 4):
                    fd = int.from_bytes(numbers[start:start + 4], sys.byteorder)
                    os.set_inheritable(fd, False)
                    self.fds.append(fd)
        if not data:  # the process was killed
            self.watch = 0
            if self.dialog and self.dialog.code is None:
                self.dialog.close(ESC)
            else:
                self.disconnect()
            return False
        self.data += data
        if self.dialog:
            while b'\n' in self.data and self.dialog.code is None:
                line, _, self.data = self.data.partition(b'\n')
                self.dialog.exit(self.dialog.options.response if line == b'ok' else CANCEL)
        elif b'\n' in self.data:
            header, _, body = self.data.partition(b'\n')
            magic, _, length = header.partition(b' ')
            if magic != b'YADPANE1' or not length.isdigit():
                self.disconnect()
            elif len(body) >= int(length):
                self.data = body[int(length):]
                self.start(body[:int(length)].decode('utf-8', 'surrogateescape').split('\0'))
        return bool(self.watch)

    def start(self, fields):
        name, pid, folder, count = fields[:4]
        count = int(count)
        args, env = fields[4:4 + count], dict(field.split('=', 1) for field in fields[4 + count:] if '=' in field)
        pane = self.server.panes.get(name.removeprefix('\x01'))
        if pane is None or len(self.fds) != 3:
            return self.reply('nopane')
        outdated = pane.outdated(env.get('YAD_SELECTION', ''))
        if name[0] == '\x01':
            if pane.dialog and not outdated:
                pane.dialog.close(ESC)
            return self.reply('exit 0')
        if outdated:  # as if it had been shown and replaced already
            return self.reply(f'exit {ESC}')
        try:
            options = parse(args, env)
        except OptionError as error:  # cannot happen, the client has checked them
            warn(str(error))
            return self.reply('exit 255')
        self.dialog = Dialog(options, self.server.window, self.finished, int(pid), folder, self.fds)
        if options.gtkrc:
            from .app import add_css
            add_css(self.dialog.path(options.gtkrc))
        self.pane = pane
        pane.open(self.dialog, self)

    def finished(self, code):
        dialog = self.dialog
        if self.watch and dialog.will_print(code):
            dialog.print_result()
        self.reply(f'exit {code}')
        self.pane.closed(dialog)

    def reply(self, text):
        try:
            self.connection.setblocking(True)
            self.connection.sendall(text.encode() + b'\n')
        except OSError:
            pass
        self.disconnect()

    def disconnect(self):
        if self.watch:
            GLib.source_remove(self.watch)
            self.watch = 0
        for fd in self.fds:
            os.close(fd)
        self.fds = []
        self.connection.close()


class Server:
    """Waits for connections from pane clients."""

    def __init__(self, window, key):
        self.window, self.key = window, key
        self.panes = {}
        self.clients = []
        # nothing that a client does with its terminal or pipes may affect this process
        for name in (signal.SIGPIPE, signal.SIGTTIN, signal.SIGTTOU):
            signal.signal(name, signal.SIG_IGN)
        self.remove_old_sockets()
        self.path = socket_path(key, True)
        self.socket = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
        try:
            self.socket.bind(self.path)
        except OSError:
            test = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
            try:
                test.connect(self.path)
            except ConnectionRefusedError:  # it belonged to a process that was killed
                os.unlink(self.path)
                self.socket.bind(self.path)
            else:
                raise FileExistsError(f"another window is using the name '{key}' already") from None
            finally:
                test.close()
        self.socket.listen(20)
        # lower priority than drawing: this window should be visible before anything is added to it
        GLib.io_add_watch(self.socket.fileno(), GLib.PRIORITY_HIGH_IDLE + 25, GLib.IOCondition.IN, self.accept)

    @staticmethod
    def remove_old_sockets():
        folder = socket_folder(True)
        for name in os.listdir(folder):
            if name.startswith('pid-') and not os.path.exists('/proc/' + name[4:]):
                os.unlink(f'{folder}/{name}')

    def accept(self, *_):
        fd = self.socket._accept()[0]
        self.clients.append(Client(self, _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM, 0, fd)))
        return True

    def close(self):
        """End all clients, as if their windows had been closed."""
        for pane in self.panes.values():
            if pane.dialog:
                pane.dialog.close(ESC)
        self.close_socket()

    def close_socket(self):
        try:
            os.unlink(self.path)
        except OSError:
            pass
        self.socket.close()


class Host(Server):
    """Panes from --add-pane"""

    def __init__(self, window):
        options = window.options
        own_key = f'pid-{os.getpid()}'
        key = options.host or options.env.get('YAD_HOST') or own_key
        if key.startswith('pid-') and not options.host:
            key = own_key  # started by a dialog of another host
        try:
            super().__init__(window, key)
        except (FileExistsError, ValueError) as error:
            warn(str(error))
            super().__init__(window, own_key)
        self.sizes = {}

    def arrange(self, widget):
        """Put the panes around the main dialog, in the order in which they were added."""
        options = self.window.options
        for name, side, size, text in options.panes:
            pane = self.panes[name] = Pane(self, text)
            horizontal = side in (LEFT, RIGHT)
            main_size = options.width if horizontal else options.height
            size = size or (main_size if main_size > 0 else 400 if horizontal else 250)
            if main_size <= 0 and not options.pane_hide:
                # no --width or --height: the main dialog gets the size it would have without panes, unless that is huge
                main_size = min(widget.get_preferred_width()[1], 800) if horizontal else min(widget.get_preferred_height()[1], 600)
            split = Gtk.Paned(orientation=HORIZONTAL if horizontal else VERTICAL, visible=True, wide_handle=True)
            children = (pane.content, widget) if side in (LEFT, TOP) else (widget, pane.content)
            split.pack1(children[0], True, False)
            split.pack2(children[1], True, False)
            widget = split
            if options.pane_hide:
                pane.content.hide()
                pane.on_change = lambda pane=pane, split=split, size=size, side=side: self.show_or_hide(pane, split, size, side)
            else:
                self.set_position(split, side, main_size, size)
                if horizontal:
                    options.width = main_size + size + 5
                else:
                    options.height = main_size + size + 5
                pane.content.set_size_request(min(size, 100) if horizontal else -1, -1 if horizontal else min(size, 50))
        return widget

    @staticmethod
    def set_position(split, side, main_size, size):
        split.set_position(size if side in (LEFT, TOP) else main_size)

    def show_or_hide(self, pane, split, size, side):
        """For --pane-hide: make the window larger when a pane appears, and smaller when it is empty again."""
        visible = pane.dialog is not None
        if visible == pane.content.get_visible():
            return
        window = self.window.widget
        width, height = window.get_size()
        horizontal = side in (LEFT, RIGHT)
        area = split.get_allocation()
        main_size = area.width if horizontal else area.height
        if visible:
            pane.content.show()
            self.set_position(split, side, main_size, size)
        else:
            position = split.get_position()
            size = (position if side in (LEFT, TOP) else main_size - position)
            pane.content.hide()
        change = size + 5 if visible else -size
        if not window.is_maximized():
            window.resize(max(width + change * horizontal, 1), max(height + change * (not horizontal), 1))
