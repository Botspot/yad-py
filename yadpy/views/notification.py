"""--notification: an icon in the system tray

Most desktops want tray icons to be announced on D-Bus (see tray.py). The X11 icon is for those that only know the old way.
"""
import os

from ..dialog import ESC, OK, TIMEOUT, Dialog, fix_markup
from ..gtk import Gdk, GdkPixbuf, GLib, Gtk, Pango
from ..options import strcompress, warn
from ..tray import Tray


class NoWindow:
    """Stands in for the window that a Dialog normally has."""
    host_key = None

    def icon_theme(self, _):
        return Gtk.IconTheme.get_default()

    def xid(self):
        return None


def run(options):
    return Notification(options).run()


class Notification:
    def __init__(self, options):
        self.options = options
        self.code = OK
        self.dialog = Dialog(options, NoWindow(), self.quit)
        self.icon = None  # the X11 icon, if it is needed
        self.icon_name, self.pixbuf = 'yad', None
        self.tooltip = '', ''
        self.visible = not options.hidden
        self.action = options.command
        self.menu_items = []
        self.menu = None
        self.warned = False
        self.tray = Tray(self, self.tray_changed)
        self.tray.has_menu = bool(options.menu or options.listen)
        self.set_tooltip(options.text if options.text is not None else 'Yad notification')
        self.set_icon(options.image)
        if options.menu:
            self.set_menu(options.menu)
        if options.listen:
            self.dialog.read_input(self.read_lines, lambda is_pipe: is_pipe and self.quit(OK))
        self.tray.show(self.visible)
        if options.timeout > 0:
            GLib.timeout_add(options.timeout * 1000, lambda: self.quit(TIMEOUT))

    def run(self):
        Gtk.main()
        return self.code

    def quit(self, code):
        self.code = code
        Gtk.main_quit()

    def tray_changed(self, available):
        """A panel with a tray has appeared or disappeared."""
        if not available and not self.icon:
            if 'X11' in Gdk.Display.get_default().__gtype__.name:
                self.icon = Gtk.StatusIcon()
                self.icon.connect('activate', lambda _: self.activated())
                self.icon.connect('popup-menu', self.show_menu)
                self.icon.connect('button-press-event', lambda _, event: event.button == 2 and self.middle_clicked())
            elif not self.warned:
                warn('this desktop has no system tray at the moment. The icon will appear when there is one')
                self.warned = True
        elif available and self.icon:
            self.icon.set_visible(False)
            self.icon = None
        self.update_icon()

    def update_icon(self):
        """Show the current state in the X11 icon."""
        if self.icon:
            self.icon.set_tooltip_markup(self.tooltip[1])
            if self.pixbuf:
                self.icon.set_from_pixbuf(self.pixbuf)
            else:
                self.icon.set_from_icon_name(self.icon_name)
            self.icon.set_visible(self.visible)

    def set_visible(self, visible):
        self.visible = visible
        self.tray.show(visible)
        self.update_icon()

    def set_tooltip(self, text):
        text = strcompress(text)
        markup = GLib.markup_escape_text(text, -1) if self.options.no_markup else fix_markup(text)
        self.tooltip = Pango.parse_markup(markup, -1, '\0')[2], markup
        self.tray.tooltip_changed()
        self.update_icon()

    def set_icon(self, name):
        self.pixbuf = None
        if name and os.path.exists(name):
            size = self.options.icon_size
            if self.tray.available:
                size = max(size, 48)  # the panel makes it smaller, to the size that it needs
            try:
                self.pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(name, size, size, True)
            except GLib.GError as error:
                warn(f"Could not load notification icon '{name}': {error.message}")
            name = None
        self.icon_name = name or ('yad' if Gtk.IconTheme.get_default().has_icon('yad') else 'dialog-information')
        self.tray.icon_changed()
        self.update_icon()

    def icon_data(self):
        return ('', self.pixbuf) if self.pixbuf else (self.icon_name, None)

    def set_menu(self, text):
        """Entries look like NAME!COMMAND!ICON, with | between them. An empty one is a separator."""
        separator, inner = self.options.separator, self.options.item_separator
        self.menu_items = [(entry.split(inner, 2) + ['', ''])[:3] for entry in text.split(separator)]
        self.tray.menu_changed()

    def menu_entries(self):
        entries = []
        for name, _, image in self.menu_items:
            found, stock = Gtk.stock_lookup(name) if name else (False, None)
            if found:
                name, image = stock.label, image or name
            named = image and Gtk.IconTheme.get_default().has_icon(image)
            entries.append((name, image if named else '', self.dialog.pixbuf(image) if image and not named else None))
        return entries

    def menu_clicked(self, index):
        if index < len(self.menu_items):
            action = self.menu_items[index][1]
            if action.lower() == 'quit':
                self.quit(OK)
            elif action:
                self.dialog.spawn(action)

    def activated(self):
        if self.action and self.action.lower() != 'quit':
            self.dialog.spawn(self.action)
        elif self.action or not self.options.listen:
            self.quit(OK)

    def middle_clicked(self):
        if not self.options.no_middle:
            self.quit(OK if self.options.escape_ok else ESC)

    def show_menu(self, icon, button, time):
        if not self.menu_items:
            return
        menu = self.menu = Gtk.Menu()
        for index, (name, image, pixbuf) in enumerate(self.menu_entries()):
            if not name:
                item = Gtk.SeparatorMenuItem()
            elif image or pixbuf:
                picture = Gtk.Image.new_from_pixbuf(pixbuf) if pixbuf else Gtk.Image.new_from_icon_name(image, Gtk.IconSize.MENU)
                item = Gtk.ImageMenuItem(label=name, use_underline=True, image=picture)
            else:
                item = Gtk.MenuItem(label=name, use_underline=True)
            item.connect('activate', lambda _, index=index: self.menu_clicked(index))
            menu.append(item)
        menu.show_all()
        menu.popup(None, None, Gtk.StatusIcon.position_menu, icon, button, time)

    def read_lines(self, lines):
        for line in lines:
            if not line:
                continue
            command, colon, value = line.partition(':')
            command, value = command.lower(), value.strip()
            if command == 'icon' and colon:
                self.set_icon(value)
            elif command == 'tooltip':
                self.set_tooltip(value)
            elif command == 'visible':
                # GTK 3 has no blinking icons anymore
                self.set_visible(value.lower() != 'false')
            elif command == 'action':
                self.action = value or None
            elif command == 'menu':
                self.set_menu(value)
            elif command == 'quit':
                self.quit(OK)
            else:
                warn(f"Unknown command '{command}'")
