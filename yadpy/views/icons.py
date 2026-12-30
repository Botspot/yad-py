"""--icons"""
import os

from ..commands import insert
from ..dialog import View, scrolled
from ..gtk import GdkPixbuf, Gio, GLib, Gtk
from ..options import warn

FILENAME, NAME, TOOLTIP, PIXBUF, COMMAND, TERMINAL = range(6)


def create(dialog):
    return IconsView(dialog)


class IconsView(View):
    def __init__(self, dialog):
        super().__init__(dialog)
        options = self.options
        self.store = Gtk.ListStore.new([str, str, str, GdkPixbuf.Pixbuf, str, bool])
        self.store.set_sort_column_id(NAME if options.sort_by_name else FILENAME,
                                      Gtk.SortType.DESCENDING if options.descend else Gtk.SortType.ASCENDING)
        if options.compact:
            view = self.view = Gtk.TreeView(name='yad-icons-compact', model=self.store, headers_visible=False,
                                            activate_on_single_click=bool(options.single_click))
            column = Gtk.TreeViewColumn()
            for cell, attribute, number in ((Gtk.CellRendererPixbuf(), 'pixbuf', PIXBUF), (Gtk.CellRendererText(), 'text', NAME)):
                column.pack_start(cell, False)
                column.add_attribute(cell, attribute, number)
            column.set_resizable(True)
            column.set_expand(True)
            view.append_column(column)
            view.connect('row-activated', lambda _, path, __: self.activated(path))
        else:
            view = self.view = Gtk.IconView(name='yad-icons-full', model=self.store, text_column=NAME, pixbuf_column=PIXBUF,
                                            item_width=options.item_width, activate_on_single_click=bool(options.single_click))
            view.connect('item-activated', lambda _, path: self.activated(path))
        view.set_tooltip_column(TOOLTIP)
        layout = column if options.compact else view
        cell = next(cell for cell in layout.get_cells() if isinstance(cell, Gtk.CellRendererPixbuf))
        self.pictures = dialog.animated_cells(view, layout, cell, PIXBUF, self.redraw)
        self.row, self.cells = None, 0
        if options.read_dir is not None:
            self.folder = dialog.path(options.read_dir)
            self.read_folder()
            if options.monitor:
                self.monitor = Gio.File.new_for_path(self.folder).monitor_directory(Gio.FileMonitorFlags.NONE, None)
                self.monitor.connect('changed', self.folder_changed)
        elif options.listen:
            dialog.read_input(self.read_lines, early=True)
        self.widget = scrolled(options, view)

    def focus(self):
        self.view.grab_focus()
        return True

    def picture(self, name):
        """Returns an icon, and plays it if it is animated."""
        pixbuf = self.dialog.pixbuf(name, not self.options.compact)
        self.pictures.add(name, pixbuf)
        return pixbuf

    def redraw(self, pixbuf):
        """Draw a picture again. Returns whether it is visible."""
        found, start, end = self.view.get_visible_range()
        if not found:
            return False
        for number in range(int(start.to_string()), int(end.to_string()) + 1):
            found, row = self.store.iter_nth_child(None, number)
            if found and self.store.get_value(row, PIXBUF) == pixbuf:
                self.view.queue_draw()
                return True
        return False

    def activated(self, path):
        found, row = self.store.get_iter(path)
        command = found and self.store.get_value(row, COMMAND)
        if command:
            if self.store.get_value(row, TERMINAL):
                term = self.options.term
                command = insert(term, command) if '%s' in term else term
            self.dialog.spawn(command)

    def read_lines(self, lines):
        for line in lines:
            if line[:1] == '\f':
                self.store.clear()
                self.row = None
                continue
            if self.row is None or self.cells == TERMINAL + 1:
                self.row, self.cells = self.store.append(), NAME
                self.store.set_value(self.row, FILENAME, '')
            if self.cells == PIXBUF:
                value = self.picture(line)
            elif self.cells == TERMINAL:
                value = line.lower() == 'true'
            else:
                value = GLib.markup_escape_text(line, -1) if self.cells == TOOLTIP else line
            if value is not None:
                self.store.set_value(self.row, self.cells, value)
            self.cells += 1

    # --- folders with .desktop files ---

    def folder_changed(self, _, __, ___, event):
        if event in (Gio.FileMonitorEvent.DELETED, Gio.FileMonitorEvent.CREATED, Gio.FileMonitorEvent.CHANGES_DONE_HINT):
            self.read_folder()

    def read_folder(self):
        self.store.clear()
        try:
            names = [name for name in os.listdir(self.folder) if name.endswith('.desktop')]
        except OSError as error:
            return warn(f'Unable to open directory {self.options.read_dir}: {error.strerror}')
        for name in names:
            values = self.read_desktop_file(name)
            if values:
                row = self.store.append()
                for column, value in enumerate(values):
                    if value is not None:
                        self.store.set_value(row, column, value)

    def read_desktop_file(self, name):
        file = GLib.KeyFile()
        try:
            file.load_from_file(f'{self.folder}/{name}', GLib.KeyFileFlags.NONE)
        except GLib.GError as error:
            return warn(f'Unable to parse file {name}: {error.message}')

        def get(key, localized=False):
            try:
                if localized:
                    return file.get_locale_string('Desktop Entry', key, None)
                return file.get_string('Desktop Entry', key)
            except GLib.GError:
                return None
        title = self.options.generic and get('GenericName', True) or get('Name', True) or name.removesuffix('.desktop')
        if (get('Type') or '').lower() == 'link':
            url = get('URL')
            command = insert(self.options.settings['open_command'], url) if url else ''
        else:
            # the field codes (%U etc.) are for file arguments, of which there are none
            import re
            command = re.sub(r'%(.)', lambda match: '%' if match[1] == '%' else '', get('Exec') or '').strip()
        icon = get('Icon')
        return (name, title, GLib.markup_escape_text(get('Comment', True) or title, -1),
                self.picture(icon) if icon else None, command, get('Terminal') == 'true')
