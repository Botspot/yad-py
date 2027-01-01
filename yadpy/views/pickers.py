"""--file, --color, --font and --calendar"""
import os

from ..dialog import VERTICAL, View, scrolled
from ..gtk import GdkPixbuf, Gio, GLib, Gtk, Pango
from ..options import STRICT, strcompress, warn
from . import common


def create(dialog):
    return {'file': FileView, 'color': ColorView, 'font': FontView, 'calendar': CalendarView}[dialog.options.dialog](dialog)


class FileView(View):
    def __init__(self, dialog):
        super().__init__(dialog)
        options = self.options
        action = Gtk.FileChooserAction
        if options.directory:
            action = action.CREATE_FOLDER if options.save else action.SELECT_FOLDER
        else:
            action = action.SAVE if options.save else action.OPEN
        chooser = self.widget = Gtk.FileChooserWidget(action=action, name='yad-file-widget')
        name = options.filename
        if name:
            path = dialog.path(name)
            if not options.directory and os.path.isdir(path):
                chooser.set_current_folder(path)
            else:
                path = os.path.abspath(path) + '/' * path.endswith('/')
                folder, base = os.path.split(path)
                chooser.set_current_folder(folder)
                if base and options.save:
                    chooser.set_current_name(base)
                elif base:
                    chooser.set_filename(path)
        else:
            chooser.set_current_folder(dialog.folder or os.getcwd())
        chooser.set_select_multiple(bool(options.multiple))
        common.setup_chooser(dialog, chooser)
        chooser.connect('file-activated', lambda _: dialog.accept())
        self.entries = []
        if not STRICT:
            chooser.connect('map', self.watch_focus)

    def watch_focus(self, chooser):
        """GTK creates the location entry when it is needed (Ctrl+L), and leaves Enter in it to the default button, which yad does not have."""
        chooser.disconnect_by_func(self.watch_focus)
        window = chooser.get_toplevel()
        handler = window.connect('set-focus', lambda _, widget: self.focused(widget))
        chooser.connect('destroy', lambda _: window.disconnect(handler))
        self.focused(window.get_focus())

    def focused(self, widget):
        if widget and widget.__gtype__.name == 'GtkFileChooserEntry' and widget not in self.entries and widget.is_ancestor(self.widget):
            self.entries.append(widget)
            widget.connect('activate', self.location_entered)

    def location_entered(self, entry):
        """Go to the folder that was typed. Accept a file, or the folder that is already open."""
        options, chooser, text = self.options, self.widget, entry.get_text()
        folder = chooser.get_current_folder() or os.getcwd()
        path = Gio.File.new_for_uri(text).get_path() if '://' in text else os.path.join(folder, os.path.expanduser(text))
        if path and os.path.isdir(path):
            if not os.path.samefile(path, folder):
                chooser.set_current_folder(path)
                if options.save and not options.directory:
                    entry.set_text('')  # this is where the file name belongs
            elif options.directory:
                self.dialog.accept()
        elif path and (options.save or os.path.exists(path)):
            self.dialog.accept()
        else:
            entry.error_bell()

    def may_exit(self, prints):
        options = self.options
        if not (prints and options.save and options.confirm_overwrite) or options.multiple:
            return True
        path = self.widget.get_filename()
        if not path or not os.path.exists(path):
            return True
        question = Gtk.MessageDialog(transient_for=self.widget.get_toplevel(), modal=True, message_type=Gtk.MessageType.QUESTION,
                                     buttons=Gtk.ButtonsType.YES_NO, text=strcompress(options.confirm_text))
        answer = question.run()
        question.destroy()
        return answer == Gtk.ResponseType.YES

    def result(self):
        return self.options.separator.join(map(self.dialog.quote, self.widget.get_filenames())) + '\n'


class ColorView(View):
    def __init__(self, dialog):
        super().__init__(dialog)
        options = self.options
        self.widget = Gtk.Box(orientation=VERTICAL, spacing=2)
        self.selection = Gtk.ColorSelection(name='yad-color-widget', has_palette=bool(options.gtk_palette),
                                            has_opacity_control=bool(options.alpha) or STRICT)
        self.set_color(options.init_color or '')
        self.widget.pack_start(self.selection, False, False, 2)
        if options.palette:
            self.add_palette()

    def set_color(self, text):
        color = common.parse_color(text) if text else None
        if color:
            self.selection.set_current_rgba(color)

    def add_palette(self):
        options = self.options
        try:
            with open(self.dialog.path(options.palette), encoding='utf-8', errors='replace') as file:
                lines = file.read().split('\n')
        except OSError as error:
            return warn(f"Can't open file {options.palette}: {error.strerror}")
        store = Gtk.ListStore.new([GdkPixbuf.Pixbuf, str, str])
        for line in lines:
            parts = line.split(None, 3)
            if len(parts) == 4 and all(part.isdigit() for part in parts[:3]):
                numbers = [min(int(part), 255) for part in parts[:3]]
                pixbuf = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 16, 14)
                pixbuf.fill((numbers[0] << 24) + (numbers[1] << 16) + (numbers[2] << 8) + 255)
                row = store.append()
                for column, value in enumerate((pixbuf, '#{:02X}{:02X}{:02X}'.format(*numbers), parts[3].strip())):
                    store.set_value(row, column, value)
        view = Gtk.TreeView(name='yad-color-palette', model=store)
        column = Gtk.TreeViewColumn(title='Color')
        cell = Gtk.CellRendererPixbuf()
        column.pack_start(cell, False)
        column.add_attribute(cell, 'pixbuf', 0)
        for number, title in ((1, 'Color'), (2, 'Name')):
            cell = Gtk.CellRendererText()
            if number == 2:
                column = Gtk.TreeViewColumn(title=title)
            column.pack_start(cell, True)
            column.add_attribute(cell, 'text', number)
            column.set_sort_column_id(number)
            view.append_column(column)
        view.set_search_column(2)

        def selected(selection):
            found, model, row = selection.get_selected()
            if found:
                self.set_color(model.get_value(row, 1))
        view.get_selection().connect('changed', selected)
        window = scrolled(options, view)
        window.set_size_request(-1, 75)
        expander = Gtk.Expander(label='Palette', expanded=bool(options.expand_palette), border_width=5)
        expander.add(window)
        self.widget.pack_start(expander, True, True, 2)

    def result(self):
        return common.format_color(self.options, self.selection.get_current_rgba()) + '\n'


class FontView(View):
    def __init__(self, dialog):
        super().__init__(dialog)
        options = self.options
        self.widget = Gtk.FontSelection(name='yad-font-widget')
        if options.preview is not None:
            self.widget.set_preview_text(options.preview)
        if options.fontname:
            # only works when the widget is in a window
            self.widget.connect_after('realize', lambda widget: widget.set_font_name(options.fontname) and None)

    def result(self):
        name = self.widget.get_font_name() or ''
        if not self.options.separate_output:
            return self.dialog.quote(name) + '\n'
        family, face = self.widget.get_family().get_name(), self.widget.get_face().get_face_name()
        size = Pango.FontDescription.from_string(name).get_size() // Pango.SCALE
        return self.options.separator.join((self.dialog.quote(family), self.dialog.quote(face), str(size))) + '\n'


class CalendarView(View):
    def __init__(self, dialog):
        super().__init__(dialog)
        options = self.options
        calendar = self.widget = Gtk.Calendar(name='yad-calendar-widget', show_week_numbers=bool(options.show_weeks))
        year, month, _ = calendar.get_date()
        calendar.select_day(1)  # the current day might not exist in the chosen month
        calendar.select_month((options.month or month + 1) - 1, options.year or year)
        calendar.select_day(options.day or GLib.DateTime.new_now_local().get_day_of_month())
        if options.details:
            self.add_details(options.details)
        calendar.connect('day-selected-double-click', lambda _: dialog.accept())

    def add_details(self, name):
        import time
        try:
            with open(self.dialog.path(name), encoding='utf-8', errors='replace') as file:
                pairs = [line.rstrip('\n').partition(' ') for line in file]
        except OSError as error:
            return warn(f"Cannot open file '{name}': {error.strerror}")
        details = {date: text for date, _, text in pairs}

        def find(_, year, month, day, *__):
            seconds = time.mktime((year, month + 1, day, 12, 0, 0, 0, 0, -1))
            return details.get(time.strftime(self.options.date_format, time.localtime(seconds)))
        self.widget.set_detail_func(find)

    def result(self):
        return common.format_date(self.widget, self.options.date_format) + '\n'
