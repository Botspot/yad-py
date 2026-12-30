"""The window, and the main loop."""
import os
import signal

from .dialog import CANCEL, ESC, Dialog
from .gtk import Gdk, GLib, Gtk
from .options import STRICT, warn


class Window:
    """A toplevel window: the main dialog, and optionally panes beside it."""

    def __init__(self, options):
        self.options = options
        self.widget = None
        self.host = None
        self.host_key = None
        self.themes = {}
        self.cached_xid = None
        self.dialog = Dialog(options, self, lambda code: Gtk.main_quit())

    def icon_theme(self, options):
        name = options.icon_theme
        if name not in self.themes:
            theme = Gtk.IconTheme.get_default()
            if name:
                theme = Gtk.IconTheme()
                theme.set_custom_theme(name)
            self.themes[name] = theme
        for path in options.image_paths:
            self.themes[name].append_search_path(path)
        options.image_paths = ()
        return self.themes[name]

    def xid(self):
        """X11 window ID for $YAD_XID, or None on Wayland."""
        if self.cached_xid is None:
            window = self.widget.get_window()
            self.cached_xid = ''
            if window and window.__gtype__.name == 'GdkX11Window':
                import ctypes
                get_xid = ctypes.CDLL('libgdk-3.so.0').gdk_x11_window_get_xid
                get_xid.argtypes, get_xid.restype = [ctypes.c_void_p], ctypes.c_ulong
                self.cached_xid = f'0x{get_xid(hash(window)):X}'
        return self.cached_xid

    def create(self):
        options = self.options
        window = self.widget = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        window.set_name('yad-dialog-window')
        if options.splash:
            window.set_type_hint(Gdk.WindowTypeHint.SPLASHSCREEN)
        window.set_title(options.title or 'YAD')
        window.connect('delete-event', lambda *_: self.dialog.close(ESC) or True)
        window.connect('key-press-event', self.key_pressed)
        window.connect('focus-out-event', self.unfocused)
        if os.path.exists(options.window_icon):
            try:
                window.set_icon_from_file(options.window_icon)
            except GLib.GError as error:
                warn(f'window icon: {error.message}')
        else:
            window.set_icon_name(options.window_icon)
        window.set_border_width(max(options.borders, 0) if options.borders >= 0 else 2)
        free = not (options.maximized or options.fullscreen)
        if options.panes:
            from .panes import Host
            self.host = Host(self)
            self.host_key = self.host.key
        content = self.dialog.build()
        if self.host:
            content = self.host.arrange(content)
        window.add(content)
        content.show()

        if free and not options.geometry:
            window.set_default_size(options.width, options.height)
            if options.center:
                window.set_position(Gtk.WindowPosition.CENTER_ALWAYS)
            elif options.mouse:
                window.set_position(Gtk.WindowPosition.MOUSE)
        if options.sticky:
            window.stick()
        window.set_keep_above(bool(options.on_top))
        window.set_decorated(not options.undecorated)
        window.set_skip_taskbar_hint(bool(options.skip_taskbar))
        window.set_skip_pager_hint(bool(options.skip_taskbar))
        window.set_accept_focus(not options.no_focus)
        if free and options.fixed:
            window.set_resizable(False)
            window.set_size_request(options.width, options.height)
        if self.dialog.view:
            self.dialog.view.focus()
        if options.geometry and free:
            window.realize()
            window.parse_geometry(options.geometry)
        if options.maximized:
            window.maximize()
        elif options.fullscreen:
            window.fullscreen()
        window.show()
        if free and not options.geometry and (options.posx is not None or options.posy is not None):
            self.move()
        if options.print_xid:
            text = self.xid() or '0x0'
            if options.print_xid == '-':
                os.write(2, text.encode())
            else:
                with open(options.print_xid, 'w', encoding='ascii') as file:
                    file.write(text)

    def move(self):
        window, options = self.widget, self.options
        width, height = window.get_size()
        x, y = window.get_position()
        screen = window.get_screen()
        x = x if options.posx is None else options.posx
        y = y if options.posy is None else options.posy
        if x < 0:
            x += screen.get_width() - width
        if y < 0:
            y += screen.get_height() - height
        window.move(x, y)

    def focused_dialog(self):
        """The dialog with the keyboard focus: the main one, or one in a pane."""
        if self.host:
            widget = self.widget.get_focus()
            while widget:
                for pane in self.host.panes.values():
                    if pane.dialog and widget == pane.content:
                        return pane.dialog
                widget = widget.get_parent()
        return self.dialog

    def key_pressed(self, _, event):
        key = event.keyval
        if key == Gdk.KEY_Escape:
            dialog = self.focused_dialog()
            if dialog.options.escape_ok:
                dialog.exit(dialog.options.response)
            elif not STRICT and dialog.view and getattr(dialog.view, 'editing', None):
                return False  # let Escape cancel the editing of a list cell, instead of closing everything
            elif not dialog.options.no_escape:
                dialog.exit(ESC)
            return True
        if key in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and event.state & Gdk.ModifierType.CONTROL_MASK:
            dialog = self.focused_dialog()
            dialog.exit(dialog.options.response)
            return True
        return False

    def unfocused(self, *_):
        if self.options.close_on_unfocus:
            self.dialog.close(ESC)
        return False


def add_css(path):
    provider = Gtk.CssProvider()
    try:
        provider.load_from_path(path)
    except GLib.GError as error:
        return warn(f'{path}: {error.message}')
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), provider, 800)


def run(options):
    # GTK on Wayland uses the program name as "app_id", which is how the taskbar finds the right icon
    if options.name:
        GLib.set_prgname(options.name)
    else:
        GLib.set_prgname('yad')
    GLib.set_application_name('YAD')
    if options.display:
        os.environ['DISPLAY'] = options.display
    if not Gtk.init_check([])[0]:
        warn('cannot open a window: no display found')
        return 1
    Gdk.set_program_class(getattr(options, 'class') or 'Yad')
    if options.gtkrc:
        add_css(options.gtkrc)

    if options.dialog == 'notification':
        from .views.notification import run as run_notification
        return run_notification(options)
    if options.dialog == 'print':
        from .views.printing import run as run_print
        return run_print(options)
    if options.dialog == 'about':
        from .views.about import run as run_about
        return run_about()

    window = Window(options)
    dialog = window.dialog
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, lambda *_: dialog.exit(options.response) or True)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, lambda *_: dialog.exit(CANCEL) or True)
    window.create()
    if dialog.code is None:
        Gtk.main()

    prints = dialog.will_print(dialog.code)
    if prints:
        dialog.print_result()
    if dialog.view:
        dialog.view.children_exit(prints)
    if window.host:
        window.host.close()
    if dialog.kills_parent():
        os.kill(os.getppid(), dialog.kills_parent())
    return dialog.code
