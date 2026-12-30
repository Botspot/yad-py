"""One dialog: text, image, main widget and buttons. It is shown either in its own window, or in a pane of another one.

Everything that differs between those two cases (environment, folder, stdin, stdout, process ID) is an attribute here, so the
code of the dialog types in views/ must never use os.environ, sys.stdout or relative paths directly.
"""
import importlib
import os
import select
import signal
import stat
import time

from .gtk import GdkPixbuf, GLib, Gtk, Pango
from .options import STRICT, split_escaped, strcompress, warn

OK, CANCEL, TIMEOUT, ESC = 0, 1, 70, 252

VIEWS = {  # dialog type: module in views/
    'list': 'list', 'form': 'form', 'text_info': 'text', 'progress': 'progress', 'multi_progress': 'progress', 'entry': 'entry',
    'file': 'pickers', 'color': 'pickers', 'font': 'pickers', 'calendar': 'pickers', 'scale': 'scale', 'picture': 'picture',
    'icons': 'icons', 'dnd': 'dnd', 'notebook': 'tabs', 'paned': 'tabs'}
JUSTIFY = {'left': Gtk.Justification.LEFT, 'right': Gtk.Justification.RIGHT, 'center': Gtk.Justification.CENTER,
           'fill': Gtk.Justification.FILL}
POLICY = {'auto': Gtk.PolicyType.AUTOMATIC, 'always': Gtk.PolicyType.ALWAYS, 'never': Gtk.PolicyType.NEVER}
HORIZONTAL, VERTICAL = Gtk.Orientation.HORIZONTAL, Gtk.Orientation.VERTICAL


def is_markup(text):
    try:
        return Pango.parse_markup(text, -1, '\0')[0]
    except GLib.GError:
        return False


def fix_markup(text, links=False):
    """Pango refuses to show any text at all that has a mistake in its markup. Escape only the characters that are wrong."""
    if STRICT or ('&' not in text and '<' not in text):
        return text
    import re

    def valid(markup):  # <a> only exists in labels, so Pango itself does not know it
        return is_markup(re.sub(r'<a\s[^<>]*>|</a>', '', markup) if links else markup)
    text = re.sub(r'&(?!(?:#\d+|#x[0-9a-fA-F]+|amp|lt|gt|quot|apos);)', '&amp;', text)
    if valid(text):
        return text
    fixed = re.sub(r'<(?!/?(?:a|b|big|i|s|small|span|sub|sup|tt|u)\b[^<>]*>)', '&lt;', text)
    return fixed if valid(fixed) else text.replace('<', '&lt;')


def decode(data):
    try:
        return data.decode()
    except UnicodeDecodeError:
        return data.decode('latin-1')


def incomplete(data):
    """Number of bytes at the end that are the beginning of a UTF-8 character."""
    for count in range(1, min(len(data), 3) + 1):
        byte = data[-count]
        if byte >= 0xC0:
            return count if count < (2 if byte < 0xE0 else 3 if byte < 0xF0 else 4) else 0
        if byte < 0x80:
            break
    return 0


def scrolled(options, child, shadow=Gtk.ShadowType.ETCHED_IN):
    window = Gtk.ScrolledWindow()
    window.set_shadow_type(shadow)
    window.set_policy(POLICY[options.hscroll_policy], POLICY[options.vscroll_policy])
    window.add(child)
    return window


class TextBox(Gtk.Bin):
    """Holds a label with wrapping text, and gives it a sensible minimum height.

    GTK 3 calculates the minimum size of a window as its smallest possible width, and then the height that is needed at that
    width. A paragraph that is squeezed to the width of its longest word is very tall, so windows with some text in them could
    not be made less tall than that, even if they were wide. This reports the height for the actual width instead.
    """
    __gtype_name__ = 'YadTextBox'

    def __init__(self, label, width=0):
        super().__init__()
        self.width = width  # before it is on the screen: an estimate, or 0 if the window will be as wide as the text
        self.limit = width
        self.known = False
        self.add(label)
        self.connect('size-allocate', self.allocated)

    def do_get_preferred_width(self):
        smallest, natural = self.get_child().get_preferred_width()
        # windows that are not resizable (--fixed) always get their natural width, even if that is wider than --width
        return smallest, max(smallest, min(natural, self.limit)) if self.limit else natural

    def allocated(self, _, area):
        if area.width != self.width or not self.known:
            self.width, self.known = area.width, True
            GLib.idle_add(self.queue_resize, priority=GLib.PRIORITY_HIGH_IDLE)

    def do_get_preferred_height_for_width(self, width):
        label = self.get_child()
        return label.get_preferred_height_for_width(max(width, self.width or label.get_preferred_width()[1]))


class Dialog:
    def __init__(self, options, window, finished, pid=None, folder=None, fds=(0, 1, 2)):
        self.options = options
        self.window = window            # the Window that it is shown in
        self.finished = finished        # called with the exit code
        self.folder = folder            # None: the folder of this process
        self.stdin, self.stdout, self.stderr = fds
        self.pid = pid or os.getpid()
        self.code = None
        self.sources = []               # GLib timers and watches to stop when the dialog closes
        self.pixbufs = {}
        self.animations = {}
        self.playing = {}               # Gtk.Image: function that stops its animation
        self.environment = None
        self.view = None

    # --- helpers for the dialog types ---

    def path(self, name):
        return os.path.join(self.folder, name) if self.folder else name

    def write(self, text):
        """Print to stdout of whoever asked for this dialog."""
        data = memoryview(text.encode('utf-8', 'surrogateescape'))
        try:
            while data:
                try:
                    data = data[os.write(self.stdout, data):]
                except BlockingIOError:
                    select.select([], [self.stdout], [], 1)
        except OSError:
            pass  # nobody is listening anymore

    def quote(self, text):
        return GLib.shell_quote(text) if self.options.quoted_output else text

    def pixbuf(self, name, big=False):
        """Load a picture from a file, or an icon by its name."""
        key = (name, big)
        if key in self.pixbufs:
            return self.pixbufs[key]
        pixbuf, path = None, self.path(name)
        if name and os.path.exists(path):
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file(path)
            except GLib.GError as error:
                warn(f'{name}: {error.message}')
        elif name or STRICT:
            pixbuf = self.icon(name, big)
        if pixbuf is None and (name or STRICT):
            pixbuf = self.icon('yad', big) or self.icon('image-missing', big)
        self.pixbufs[key] = pixbuf
        return pixbuf

    def animation(self, name):
        """Returns the Animation in a file, or None. It is the same one for all places that show this file."""
        if name not in self.animations:
            from .animation import load
            self.animations[name] = load(self.path(name))
        return self.animations[name]

    def set_image(self, image, name, big=False):
        """Show a picture or icon in a Gtk.Image, and play it if it is animated."""
        if image in self.playing:
            self.playing.pop(image)()
        animation = self.animation(name) if name else None
        if animation:
            self.playing[image] = animation.attach(image, image.set_from_pixbuf)
        else:
            image.set_from_pixbuf(self.pixbuf(name, big) if name else None)

    def animated_cells(self, *args):
        """See animation.Cells."""
        from .animation import Cells
        return Cells(self, *args)

    def new_image(self, name, big=False):
        image = Gtk.Image()
        self.set_image(image, name, big)
        return image

    def icon(self, name, big):
        try:
            return self.window.icon_theme(self.options).load_icon(name, 48 if big else 16, Gtk.IconLookupFlags.GENERIC_FALLBACK)
        except GLib.GError:
            return None

    def set_text(self, label, text, mnemonic=False):
        """Put text or markup in a label, depending on --no-markup."""
        if self.options.no_markup:
            (label.set_text_with_mnemonic if mnemonic else label.set_text)(text)
        else:
            (label.set_markup_with_mnemonic if mnemonic else label.set_markup)(fix_markup(text, True))

    def set_tooltip(self, widget, text):
        (widget.set_tooltip_text if self.options.no_markup else lambda t: widget.set_tooltip_markup(fix_markup(t)))(text)

    def split_label(self, text, separator=None):
        """Returns the parts of LABEL!ICON!TOOLTIP, which are '' if they are missing."""
        return (split_escaped(text, separator or self.options.item_separator, 3) + ['', ''])[:3]

    def label_button(self, button, text):
        """Fill a button from LABEL!ICON!TOOLTIP. yad only shows the tooltip above the text and icon, not on the rest of the button."""
        button.add(self.button_content(text, tooltip_widget=button))

    def button_content(self, text, border=2, tooltip_widget=None):
        """Contents of a button or tab, from LABEL!ICON!TOOLTIP."""
        box = Gtk.Box(orientation=HORIZONTAL, border_width=border, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        label, icon, tooltip = self.split_label(text)
        if label.startswith('gtk-'):
            found, item = Gtk.stock_lookup(label)
            if found:
                label, icon = item.label, label
        if icon:
            box.pack_start(self.new_image(icon), False, False, 1)
        if label:
            widget = Gtk.Label()
            self.set_text(widget, label, True)
            box.pack_start(widget, False, False, 1)
        if tooltip:
            self.set_tooltip(tooltip_widget or box, tooltip)
        box.show_all()
        return box

    def timer(self, milliseconds, callback):
        source = GLib.timeout_add(milliseconds, callback)
        self.sources.append(source)
        return source

    def read_input(self, on_lines, on_end=None, early=False, raw=False):
        """Call on_lines with a list of lines (without the newline) whenever there is something on stdin.
        If raw is set, call it with the text as it arrives instead, even if that is not a complete line yet.

        yad redraws the whole window after each line. Handling everything that is available at once is what makes long lists
        appear much faster here. on_end is told if the other side closed a pipe (as opposed to the end of a file).
        """
        rest = b''
        mode = os.fstat(self.stdin).st_mode
        is_pipe = stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode)

        def ready(*_):
            nonlocal rest
            try:
                data = os.read(self.stdin, 65536 * 4)
            except BlockingIOError:
                return True
            except OSError:
                data = b''
            if self.code is not None:
                return False
            at_end = not data
            if raw:
                data, rest = rest + data, b''
                missing = incomplete(data) if len(data) else 0
                if missing and not at_end:
                    data, rest = data[:-missing], data[-missing:]
                if data:
                    on_lines(decode(data))
            else:
                lines = (rest + data).split(b'\n')
                rest = lines.pop()
                if at_end and rest:
                    lines, rest = [rest], b''
                if lines:
                    on_lines([decode(line) for line in lines])
            if at_end and on_end and self.code is None:
                on_end(is_pipe)
            return not at_end and self.code is None
        if early:  # use what is there already, before the window is drawn for the first time
            end = time.monotonic() + 0.1
            while time.monotonic() < end and select.select([self.stdin], [], [], 0)[0]:
                if not ready():
                    return
        # lower priority than drawing, so that endless input cannot freeze the window
        self.sources.append(GLib.io_add_watch(self.stdin, GLib.PRIORITY_HIGH_IDLE + 30,
                                              GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR, ready))

    # --- running commands ---

    def spawn(self, command, on_done=None, variables=()):
        """Run a command in the background, without a shell. on_done gets its exit code and output.
        variables are added to its environment."""
        try:
            argv = GLib.shell_parse_argv(command)[1]
        except GLib.GError as error:
            warn(f'cannot run "{command}": {error.message}')
            return on_done and on_done(127, '')
        self.spawn_args(argv, on_done, variables)

    def spawn_args(self, argv, on_done=None, variables=()):
        if self.environment is None:
            self.environment = dict(self.options.env, YAD_PID=str(self.pid))
            self.environment.pop('YAD_XID', None)
            if self.window.xid():
                self.environment['YAD_XID'] = self.window.xid()
            if self.window.host_key:
                self.environment['YAD_HOST'] = self.window.host_key
        output = self.stdout
        if on_done:
            reader, output = os.pipe()
        actions = [(os.POSIX_SPAWN_OPEN, 0, '/dev/null', os.O_RDONLY, 0), (os.POSIX_SPAWN_DUP2, output, 1),
                   (os.POSIX_SPAWN_DUP2, self.stderr, 2)]
        here = os.getcwd() if self.folder else None
        try:
            if here:
                os.chdir(self.folder)
            pid = os.posix_spawnp(argv[0], argv, dict(self.environment, **dict(variables)), file_actions=actions,
                                  setsigdef=(signal.SIGPIPE, signal.SIGTTIN, signal.SIGTTOU))
        except OSError as error:
            warn(f'cannot run "{argv[0]}": {error.strerror}')
            if on_done:
                os.close(reader)
                on_done(127, '')
            return
        finally:
            if here:
                os.chdir(here)
            if on_done:
                os.close(output)
        if not on_done:
            GLib.child_watch_add(GLib.PRIORITY_DEFAULT, pid, lambda *_: None)
            return
        chunks, status = [], None

        def finish():
            if status is not None and reader is None and self.code is None:
                on_done(os.waitstatus_to_exitcode(status), decode(b''.join(chunks)))

        def read(*_):
            nonlocal reader
            data = os.read(reader, 65536)
            chunks.append(data)
            if not data:
                os.close(reader)
                reader = None
                finish()
            return bool(data)

        def ended(_pid, result, *_):
            nonlocal status
            status = result
            finish()
        GLib.io_add_watch(reader, GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN | GLib.IOCondition.HUP, read)
        GLib.child_watch_add(GLib.PRIORITY_DEFAULT, pid, ended)

    def open_link(self, url):
        """Run the open_command of yad.conf (xdg-open by default). Safe for any URL, even with quotes in it."""
        try:
            argv = GLib.shell_parse_argv(self.options.settings['open_command'])[1]
        except GLib.GError as error:
            return warn(f'open_command: {error.message}')
        self.spawn_args([arg.replace('%s', url) for arg in argv])

    # --- building it ---

    def load_rest(self):
        """--rest: a file with one word per line, for data that is too long for the command line."""
        try:
            with open(self.path(self.options.rest), encoding='utf-8', errors='replace') as file:
                self.options.extra = [strcompress(line) for line in file.read().removesuffix('\n').split('\n')]
        except OSError as error:
            warn(f'{self.options.rest}: {error.strerror}')

    def build(self):
        options = self.options
        if options.rest is not None:
            self.load_rest()
        image = label = main = None
        if options.image:
            image = self.new_image(options.image, True)
            image.set_name('yad-dialog-image')
            image.set_valign(Gtk.Align.START)
        if options.text is not None and not (options.dialog == 'dnd' and options.tooltip):
            label = Gtk.Label(name='yad-dialog-label', wrap=True, selectable=bool(options.selectable_labels),
                              justify=JUSTIFY[options.text_align])
            self.set_text(label, strcompress(options.text))
            label.set_xalign({'center': 0.5, 'right': 1.0}.get(options.text_align, 0.0))
            width = 0
            if options.width > 0 and not options.pane:
                width = options.width - 2 * max(options.borders, 0) - 4 - (image.get_preferred_width()[1] + 9 if image else 0)
            label = TextBox(label, max(width, 0))
        if options.dialog in VIEWS:
            module = importlib.import_module('.views.' + VIEWS[options.dialog], __package__)
            self.view = module.create(self)
            main = self.view.widget
        if main and options.expander is not None:
            expander = Gtk.Expander.new_with_mnemonic(options.expander)
            expander.add(main)
            main = expander

        if options.image_on_top:
            layout = Gtk.Box(orientation=VERTICAL, spacing=5)
            top = Gtk.Box(orientation=HORIZONTAL, spacing=5)
            if image:
                top.pack_start(image, False, False, 2)
            if label:
                top.pack_start(label, True, True, 2)
            layout.pack_start(top, False, False, 0)
            if main:
                layout.pack_start(main, True, True, 0)
        else:
            layout = Gtk.Box(orientation=HORIZONTAL, spacing=5)
            right = Gtk.Box(orientation=VERTICAL, spacing=5)
            if label:
                # yad leaves the text at the top of a dialog that has nothing else in it
                right.pack_start(label, False, False, 0)
            if main:
                right.pack_start(main, True, True, 0)
            if image:
                layout.pack_start(image, False, False, 0)
            layout.pack_start(right, True, True, 0)
        if options.dialog == 'dnd':
            self.view.accept_drops(layout)

        root = Gtk.Box(orientation=VERTICAL, spacing=2)
        buttons = not options.no_buttons and options.plug == -1
        if options.timeout > 0:
            layout = self.add_timeout(layout)
        if self.folder:
            # In a pane, --borders only surrounds the content, so that the buttons line up with those of the main dialog.
            # A dialog with its own window has the border around everything, like in yad.
            border = max(options.borders, 0)
            layout.set_margin_start(border)
            layout.set_margin_end(border)
            layout.set_margin_top(border)
            layout.set_margin_bottom(0 if buttons else border)
        root.pack_start(layout, True, True, 0)
        if buttons:
            root.pack_start(self.add_buttons(), False, False, 0)
        root.show_all()
        return root

    def add_buttons(self):
        options = self.options
        box = Gtk.ButtonBox(orientation=HORIZONTAL, border_width=2, spacing=5)
        box.set_layout(getattr(Gtk.ButtonBoxStyle, options.buttons_layout.upper()))
        if options.buttons:
            for label, code, command in options.buttons:
                button = Gtk.Button()
                self.label_button(button, label)
                if command:
                    button.connect('clicked', lambda _, command=command: self.spawn(command))
                else:
                    button.connect('clicked', lambda _, code=code: self.exit(code))
                box.pack_start(button, False, False, 0)
        else:
            if options.dialog in ('progress', 'multi_progress', 'dnd', 'picture'):
                buttons = [('gtk-close', OK)]
            else:
                buttons = [('gtk-cancel', CANCEL), ('gtk-ok', OK)]
            for stock, code in buttons:
                button = Gtk.Button.new_from_stock(stock)
                button.connect('clicked', lambda _, code=code: self.exit(code))
                box.pack_start(button, False, False, 0)
        return box

    def add_timeout(self, layout):
        seconds, side = self.options.timeout, self.options.timeout_indicator.lower()
        bar = None
        if side in ('top', 'bottom', 'left', 'right'):
            across = side in ('top', 'bottom')
            bar = Gtk.ProgressBar(name='yad-timeout-indicator', orientation=HORIZONTAL if across else VERTICAL,
                                  inverted=not across, fraction=1.0)
            box = Gtk.Box(orientation=VERTICAL if across else HORIZONTAL)
            (box.pack_start if side in ('top', 'left') else box.pack_end)(bar, False, False, 2)
            box.pack_start(layout, True, True, 0)
            layout = box

        def show(left):
            bar.set_fraction(max(left, 0) / seconds)
            if self.options.settings['show_remain']:
                bar.set_show_text(True)
                bar.set_text(f'{left} sec')
        left = seconds + STRICT  # yad closes one second late

        def tick():
            nonlocal left
            left -= 1
            if left <= 0:
                self.exit(TIMEOUT)
                return False
            if bar:
                show(left)
            return True
        if bar:
            show(seconds)
        self.timer(1000, tick)
        return layout

    # --- closing it ---

    def will_print(self, code):
        """yad prints the result if the button has an even number."""
        return code not in (TIMEOUT, ESC) and (bool(self.options.always_print_result) or code % 2 == 0)

    def exit(self, code):
        if self.code is not None:
            return
        if self.view and not self.view.may_exit(self.will_print(code) or STRICT):
            return
        self.close(code)

    def accept(self):
        """What Enter does: close with the number of --response."""
        if self.options.plug == -1:
            self.exit(self.options.response)

    def close(self, code):
        if self.code is not None:
            return
        self.code = code
        for source in self.sources:
            GLib.source_remove(source) if GLib.MainContext.default().find_source_by_id(source) else None
        self.finished(code)

    def print_result(self):
        if self.view:
            self.write(self.view.result())

    def kills_parent(self):
        options = self.options
        if options.kill_parent:
            return options.kill_parent
        if options.auto_kill and options.dialog in ('progress', 'multi_progress') and self.code != OK:
            return signal.SIGHUP
        return 0


class View:
    """Base class of the dialog types."""

    def __init__(self, dialog):
        self.dialog = dialog
        self.options = dialog.options
        self.widget = None  # None: nothing to show, because of wrong options

    def focus(self):
        """Called when the dialog is on the screen. Return True if a widget took the keyboard focus."""
        return False

    def may_exit(self, prints):
        return True

    def result(self):
        """The text to print."""
        return ''

    def children_exit(self, prints):
        """For dialogs that contain others."""
