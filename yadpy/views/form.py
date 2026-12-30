"""--form"""
import os

from ..commands import insert_all
from ..dialog import HORIZONTAL, VERTICAL, TextBox, View, scrolled
from ..gtk import GdkPixbuf, GLib, Gtk
from ..options import STRICT, split_escaped, strcompress, to_float, to_int
from . import common

NAMES = {'NUM': 'spin', 'CHK': 'check', 'CB': 'combo', 'CBE': 'edit-combo', 'CBL': 'combo', 'CBEL': 'edit-combo', 'FL': 'file', 'DIR': 'file', 'FN': 'font', 'CLR': 'color',
         'SCL': 'scale', 'BTN': 'button', 'FBTN': 'button', 'LBL': 'label', 'TXT': 'text'}
WIDE = ('CHK', 'BTN', 'FBTN', 'LBL', 'TXT')  # these use the space of the label too


def create(dialog):
    return FormView(dialog)


def escape_lines(text):
    return text.replace('\\', '\\\\').replace('\n', '\\n').replace('\t', '\\t')


class FormView(View):
    def __init__(self, dialog):
        super().__init__(dialog)
        options = self.options
        if not options.fields:
            return
        self.kinds = [kind for _, kind in options.fields]
        self.widgets = []
        self.tooltips = []
        self.icons = {}     # images beside the content of LBL and CBEL fields
        self.items = {}     # (text, icon, tooltip) of the items in CBL and CBEL fields
        self.pictures = {}  # animation.Cells of CBL and CBEL fields
        self.commands = {}
        self.next = 0       # number of the field that gets the next line from stdin
        self.busy = False
        columns = max(options.columns, 1)
        self.rows = -(-len(self.kinds) // columns)

        self.grid = Gtk.Grid(row_spacing=5, column_spacing=5)
        self.widget = scrolled(options, self.grid, Gtk.ShadowType.NONE) if options.scroll else self.grid
        for index, (name, kind) in enumerate(options.fields):
            column, row = index // self.rows * 2, index % self.rows
            text, icon, tooltip = self.split_label(name)
            self.tooltips.append(tooltip)
            widget, outer = self.make_field(index, name, kind, text, icon)
            if tooltip and kind not in ('BTN', 'FBTN'):
                dialog.set_tooltip(outer, tooltip)
            widget.set_name(f'yad-form-{NAMES.get(kind, "entry") if name or kind != "LBL" else "separator"}')
            outer.set_hexpand(True)
            if kind in WIDE:
                self.grid.attach(outer, column, row, 2, 1)
            else:
                label = Gtk.Label(name='yad-form-flabel', xalign=options.align)
                dialog.set_text(label, text, True)
                label.set_mnemonic_widget(widget)
                label = self.add_icon(label, icon)
                if tooltip:
                    dialog.set_tooltip(label, tooltip)
                self.grid.attach(label, column, row, 1, 1)
                self.grid.attach(outer, column + 1, row, 1, 1)
            self.widgets.append(widget)

        if options.extra is not None:
            for index, value in enumerate(options.extra[:len(self.kinds)]):
                self.set_value(index, value)
        else:
            dialog.read_input(self.read_lines, early=True)

    def split_label(self, name):
        """Returns the text, icon and tooltip of LABEL!ICON!TOOLTIP."""
        if STRICT:
            return strcompress(name), '', ''
        # with --item-separator='\n', labels can still have several lines, and the items of CBL are separate lines already
        text, icon, tooltip = self.dialog.split_label(name, '!' if '\n' in self.options.item_separator else None)
        return strcompress(text), icon, strcompress(tooltip)

    def add_icon(self, label, icon):
        """Returns the label, in a box with the icon if there is one."""
        if not icon:
            return label
        box = Gtk.Box(orientation=HORIZONTAL, spacing=4)
        # the label takes the remaining space, so the icon has to be aligned together with it
        box.set_halign({0.5: Gtk.Align.CENTER, 1.0: Gtk.Align.END}.get(label.get_xalign(), Gtk.Align.FILL))
        box.pack_start(self.dialog.new_image(icon), False, False, 0)
        box.pack_start(label, True, True, 0)
        return box

    def make_field(self, index, name, kind, text, icon):
        """Returns the widget, and the outermost widget around it."""
        options, dialog = self.options, self.dialog
        if kind == 'NUM':
            widget = Gtk.SpinButton.new_with_range(0, 65525, 1)
            widget.set_alignment(1.0)
            widget.connect('activate', lambda *_: None if STRICT else dialog.accept())
        elif kind == 'CHK':
            if icon:
                widget = Gtk.CheckButton()
                widget.add(self.add_icon(Gtk.Label(label=text, xalign=0.0), icon))
            else:
                widget = Gtk.CheckButton.new_with_label(text)
        elif kind == 'CB':
            widget = Gtk.ComboBoxText.new()
        elif kind == 'CBE':
            widget = Gtk.ComboBoxText.new_with_entry()
            widget.get_child().connect('activate', lambda *_: None if STRICT else dialog.accept())
        elif kind in ('CBL', 'CBEL'):
            widget = self.make_combo(index, kind == 'CBEL')
            if kind == 'CBEL':  # the icon is beside the entry, because GTK scales icons inside of it to 16 pixels
                box = Gtk.Box(orientation=HORIZONTAL, spacing=4)
                self.icons[index] = Gtk.Image(no_show_all=True)
                box.pack_start(self.icons[index], False, False, 0)
                box.pack_start(widget, True, True, 0)
                return widget, box
        elif kind in ('FL', 'DIR'):
            folder = kind == 'DIR'
            widget = Gtk.FileChooserButton(title='Select folder' if folder else 'Select file',
                                           action=Gtk.FileChooserAction.SELECT_FOLDER if folder else Gtk.FileChooserAction.OPEN)
            widget.set_current_folder(dialog.folder or os.getcwd())
            if not folder:
                common.setup_chooser(dialog, widget)
        elif kind == 'FN':
            widget = Gtk.FontButton()
        elif kind == 'CLR':
            widget = Gtk.ColorButton(use_alpha=bool(options.alpha) and not STRICT)
        elif kind == 'SCL':
            widget = Gtk.Scale.new_with_range(HORIZONTAL, 0, 100, 1)
            widget.set_value_pos(Gtk.PositionType.LEFT)
        elif kind in ('BTN', 'FBTN'):
            widget = Gtk.Button(relief=Gtk.ReliefStyle.NONE if kind == 'BTN' else Gtk.ReliefStyle.NORMAL)
            dialog.label_button(widget, name)
            widget.connect('clicked', self.button_clicked, index)
        elif kind == 'LBL':
            if name:
                widget = Gtk.Label(wrap=True, selectable=bool(options.selectable_labels), xalign=options.align)
                box = Gtk.Box(orientation=HORIZONTAL, spacing=4)
                self.icons[index] = Gtk.Image(no_show_all=True)
                box.pack_start(self.icons[index], False, False, 0)
                box.pack_start(TextBox(widget), True, True, 0)
                self.show_label(widget, index, text, icon)
                return widget, box
            else:
                widget = Gtk.Separator(orientation=HORIZONTAL)
        elif kind == 'TXT':
            widget = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
            box = Gtk.Box(orientation=VERTICAL, spacing=2, vexpand=True)
            label = Gtk.Label(xalign=0.0, mnemonic_widget=widget)
            dialog.set_text(label, text)
            box.pack_start(self.add_icon(label, icon), False, False, 0)
            box.pack_start(scrolled(options, widget), True, True, 0)
            return widget, box
        else:
            widget = Gtk.Entry(visibility=kind != 'H')
            widget.connect('activate', lambda *_: dialog.accept())
            if kind == 'RO':
                widget.set_sensitive(False)
            elif kind == 'CE':
                widget.set_completion(common.completion(options, []))
            elif kind in ('SFL', 'CDIR', 'MFL', 'MDIR'):
                widget.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, 'folder')
                widget.connect('icon-press', self.browse, kind)
            elif kind == 'DT':
                widget.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY, 'x-office-calendar')
                widget.connect('icon-press', self.pick_date)
        return widget, widget

    def show_label(self, widget, index, text, icon):
        """Set the text and icon of a LBL field."""
        self.dialog.set_text(widget, text)
        self.dialog.set_image(self.icons[index], icon)
        self.icons[index].set_visible(bool(icon))
        # with an icon, both are aligned together
        align = {0.5: Gtk.Align.CENTER, 1.0: Gtk.Align.END}.get(widget.get_xalign(), Gtk.Align.FILL)
        self.icons[index].get_parent().set_halign(align if icon else Gtk.Align.FILL)

    # --- drop-down lists with icons ---

    def make_combo(self, index, editable):
        self.items[index] = []
        widget = Gtk.ComboBox(model=Gtk.ListStore.new([str, GdkPixbuf.Pixbuf]), has_entry=editable)
        icon = Gtk.CellRendererPixbuf(xpad=2)
        if editable:
            widget.set_entry_text_column(0)  # adds the text cell
            widget.pack_start(icon, False)
            widget.reorder(icon, 0)
            widget.get_child().connect('activate', lambda *_: self.dialog.accept())
        else:
            text = Gtk.CellRendererText()
            widget.pack_start(icon, False)
            widget.pack_start(text, True)
            widget.add_attribute(text, 'text', 0)
        widget.add_attribute(icon, 'pixbuf', 1)
        self.pictures[index] = self.dialog.animated_cells(widget, widget, icon, 1, lambda pixbuf: self.redraw_combo(widget, pixbuf))
        widget.connect('changed', self.item_chosen, index)
        widget.connect('notify::popup-shown', self.item_tooltips, index)
        return widget

    def redraw_combo(self, widget, pixbuf):
        """Draw a picture in it again. Returns whether it is visible."""
        widget.queue_draw()
        if widget.get_property('popup-shown'):
            for menu in Gtk.Menu.get_for_attach_widget(widget):
                menu.queue_draw()
            return True
        found, row = widget.get_active_iter()
        return found and not widget.get_has_entry() and widget.get_model().get_value(row, 1) == pixbuf

    def set_items(self, widget, index, value):
        """Each line is an item: LABEL!ICON!TOOLTIP."""
        model, items = widget.get_model(), self.items[index]
        model.clear()
        items.clear()
        active = 0
        # values from stdin or commands are a single line, and have \n between the items. In \\n, the backslash is a character
        value = '\\\\'.join(part.replace('\\n', '\n') for part in value.split('\\\\'))
        for line in filter(None, value.split('\n')):
            if line[0] == '^':
                active, line = len(items), line[1:]
            text, icon, tooltip = self.split_label(line)
            pixbuf = self.dialog.pixbuf(icon) if icon else None
            self.pictures[index].add(icon, pixbuf)
            items.append((text, icon, tooltip))
            row = model.append()
            model.set_value(row, 0, text)
            if pixbuf:
                model.set_value(row, 1, pixbuf)
        if widget.get_has_entry():
            widget.get_child().set_text('')
        widget.set_active(active)

    def item_chosen(self, widget, index):
        """Show the tooltip of the chosen item, or the one of the field. With an entry, also show the icon if the text is an item."""
        items, active = self.items[index], widget.get_active()
        if active < 0 and widget.get_has_entry():  # typed
            text = widget.get_child().get_text()
            active = next((number for number, item in enumerate(items) if item[0] == text), -1)
        _, icon, tooltip = items[active] if 0 <= active < len(items) else ('', '', '')
        self.dialog.set_tooltip(widget, tooltip or self.tooltips[index])
        if widget.get_has_entry():
            self.dialog.set_image(self.icons[index], icon)
            self.icons[index].set_visible(bool(icon))

    def item_tooltips(self, widget, _, index):
        """GTK has no tooltips for the items of a drop-down list, but its menu is made of normal menu items."""
        if widget.get_property('popup-shown'):
            for menu in Gtk.Menu.get_for_attach_widget(widget):
                for menu_item, (_, _, tooltip) in zip(menu.get_children(), self.items[index]):
                    if tooltip:
                        self.dialog.set_tooltip(menu_item, tooltip)

    def focus(self):
        number = self.options.focus_field
        if self.widget and 0 < number <= len(self.widgets):
            self.widgets[number - 1].grab_focus()
            return True
        return False

    def read_lines(self, lines):
        for line in lines:
            if self.next >= len(self.widgets):
                if not self.options.cycle_read:
                    return
                self.next = 0
            if line[:1] == '\f':
                for index in range(len(self.widgets)):
                    self.set_value(index, '')
                self.next = 0
                continue
            if line:
                self.set_value(self.next, line)
            self.next += 1

    def split(self, value):
        separator = self.options.item_separator
        return value.split(separator) if value and separator else [value] if value else []

    def split_items(self, value):
        """The same for a list of choices, where a backslash protects the separator."""
        separator = self.options.item_separator
        return split_escaped(value, (separator,)) if value and separator else self.split(value)

    def set_value(self, index, value):
        kind, widget = self.kinds[index], self.widgets[index]
        if value.lower() == '@disabled@':
            widget.set_sensitive(False)
            return
        widget.set_sensitive(kind != 'RO')
        if kind == 'NUM':
            parts = self.split(value)
            if len(parts) > 1 and '..' in parts[1]:
                low, _, high = parts[1].partition('..')
                widget.set_range(to_float(low), to_float(high))
            elif parts and not STRICT and to_float(parts[0]) > 65525:
                widget.set_range(0, 1e15)  # the limit in yad is arbitrary, and silently changes the value
            if len(parts) > 2:
                widget.set_increments(to_float(parts[2]), to_float(parts[2]) * 10)
            if len(parts) > 3:
                widget.set_digits(max(0, min(to_int(parts[3]), 20)))
            if parts:
                widget.set_value(to_float(parts[0]))
        elif kind == 'CHK':
            widget.set_active(value.upper() == 'TRUE')
        elif kind in ('CB', 'CBE'):
            widget.remove_all()
            active = 0
            for number, item in enumerate(self.split_items(value)):
                if item[:1] == '^':
                    active, item = number, item[1:]
                widget.append_text(strcompress(item))
            widget.set_active(active)
        elif kind in ('CBL', 'CBEL'):
            self.set_items(widget, index, value)
        elif kind == 'CE':
            items = self.split_items(value)
            default = next((item[1:] for item in reversed(items) if item[:1] == '^'), '')
            widget.set_completion(common.completion(self.options, [strcompress(item.removeprefix('^')) for item in items]))
            widget.set_text(default if STRICT else strcompress(default))
        elif kind in ('FL', 'DIR'):
            if value:
                path = self.dialog.path(value)
                if kind == 'DIR':
                    widget.set_current_folder(path)
                widget.set_filename(path)
            else:
                widget.unselect_all()
        elif kind == 'FN':
            widget.set_font(value)
        elif kind == 'CLR':
            color = common.parse_color(value)
            if color:
                widget.set_rgba(color)
        elif kind == 'SCL':
            widget.set_value(to_int(value))
        elif kind in ('BTN', 'FBTN'):
            self.commands[index] = value
        elif kind == 'TXT':
            widget.get_buffer().set_text(strcompress(value), -1)
        elif kind == 'LBL':
            # yad ignores this. Here, buttons and scripts can use it to change the label
            if not STRICT and value and isinstance(widget, Gtk.Label):
                text, icon, tooltip = self.split_label(value)
                self.show_label(widget, index, text, icon)
                self.dialog.set_tooltip(self.icons[index].get_parent(), tooltip)
        else:
            widget.set_text(value)

    def get_value(self, index):
        kind, widget = self.kinds[index], self.widgets[index]
        if kind == 'NUM':
            return f'{widget.get_value():.{widget.get_digits()}f}'
        if kind == 'CHK':
            return 'TRUE' if widget.get_active() else 'FALSE'
        if kind in ('CB', 'CBE'):
            return widget.get_active_text() or ''
        if kind == 'CBL':
            return self.items[index][widget.get_active()][0] if widget.get_active() >= 0 else ''
        if kind == 'CBEL':
            return widget.get_child().get_text()
        if kind in ('FL', 'DIR'):
            return widget.get_filename() or ''
        if kind == 'FN':
            return widget.get_font() or ''
        if kind == 'CLR':
            return common.format_color(self.options, widget.get_rgba())
        if kind == 'SCL':
            return str(int(widget.get_value()))
        if kind in ('BTN', 'FBTN', 'LBL'):
            return ''
        if kind == 'TXT':
            text = widget.get_buffer()
            return escape_lines(text.get_text(*text.get_bounds(), False))
        return widget.get_text()

    # --- buttons ---

    def expand(self, command):
        """Replace %1 with the value of the first field, and so on. "%%" is a percent sign."""
        def words(match):
            text = match.group()[1:]
            if text == '%':
                return '%'
            number = int(text)
            if not 0 < number <= len(self.kinds):
                return text if STRICT else match.group()
            if self.kinds[number - 1] in ('LBL', 'BTN', 'FBTN'):
                return ''
            value = self.get_value(number - 1)
            if self.kinds[number - 1] in ('NUM', 'CHK', 'SCL'):
                return value
            return GLib.shell_quote(value.replace('"', '\\"') if STRICT else value)
        if STRICT:
            import re
            command = re.sub(r'%(?![\d%])', '', command)
        return insert_all(command, r'%(?:\d+|%)', words)

    def button_clicked(self, _, index):
        command = self.commands.get(index)
        if command and command[0] == '@' and not self.busy:
            # yad waits for the command, which freezes the window
            self.busy = True

            def dim():
                if self.busy:
                    self.grid.set_sensitive(False)
                return False
            self.dialog.timer(150, dim)
            self.dialog.spawn(self.expand(command[1:]), self.command_done)
        elif command and command[0] != '@':
            self.dialog.spawn(self.expand(command))
        if not self.busy:
            self.focus()

    def command_done(self, code, output):
        self.busy = False
        self.grid.set_sensitive(True)
        if code == 0:
            for line in output.split('\n'):
                number, colon, value = line.strip(' \t' if STRICT else '\r').lstrip(' \t').partition(':')
                if not line and STRICT:
                    break
                if colon and number.isdigit() and 0 < int(number) <= len(self.kinds):
                    self.set_value(int(number) - 1, value)
        self.focus()

    def browse(self, entry, _, __, kind):
        action, title = {
            'MFL': (Gtk.FileChooserAction.OPEN, 'Select files'),
            'MDIR': (Gtk.FileChooserAction.SELECT_FOLDER, 'Select folders'),
            'SFL': (Gtk.FileChooserAction.SAVE, 'Select or create file'),
            'CDIR': (Gtk.FileChooserAction.CREATE_FOLDER, 'Select or create folder')}[kind]
        chooser = Gtk.FileChooserDialog(title=title, action=action, transient_for=entry.get_toplevel(), modal=True)
        chooser.add_button('gtk-cancel', Gtk.ResponseType.CANCEL)
        chooser.add_button('gtk-ok', Gtk.ResponseType.ACCEPT)
        chooser.set_default_response(Gtk.ResponseType.ACCEPT)
        multiple = kind in ('MFL', 'MDIR')
        chooser.set_select_multiple(multiple)
        value = self.split(entry.get_text())[0] if multiple and entry.get_text() else entry.get_text()
        path = self.dialog.path(value or '.')
        chooser.set_current_folder(path if os.path.isdir(path) else os.path.dirname(path))
        if kind == 'SFL' and value and not os.path.isdir(path):
            chooser.set_current_name(os.path.basename(path))
        common.setup_chooser(self.dialog, chooser)
        if chooser.run() == Gtk.ResponseType.ACCEPT:
            entry.set_text(self.options.item_separator.join(chooser.get_filenames()))
        chooser.destroy()
        entry.grab_focus()

    def pick_date(self, entry, *_):
        window = Gtk.Dialog(title='Select date', transient_for=entry.get_toplevel(), modal=True)
        window.add_button('gtk-cancel', Gtk.ResponseType.CANCEL)
        window.add_button('gtk-ok', Gtk.ResponseType.ACCEPT)
        calendar = Gtk.Calendar(visible=True)
        calendar.connect('day-selected-double-click', lambda _: window.response(Gtk.ResponseType.ACCEPT))
        window.get_content_area().pack_start(calendar, True, True, 5)
        date = common.parse_date(entry.get_text(), self.options.date_format)
        if date:
            calendar.select_month(date.tm_mon - 1, date.tm_year)
            calendar.select_day(date.tm_mday)
        if window.run() == Gtk.ResponseType.ACCEPT:
            entry.set_text(common.format_date(calendar, self.options.date_format))
        window.destroy()
        entry.grab_focus()

    # --- result ---

    def field_output(self, index):
        options, kind = self.options, self.kinds[index]
        if kind in ('CB', 'CBL') and options.num_output:
            return f'{self.widgets[index].get_active() + 1}{options.separator}'
        if STRICT and kind in ('CB', 'CBE') and self.widgets[index].get_active_text() is None and not options.quoted_output:
            return '(null)' + options.separator
        return self.dialog.quote(self.get_value(index)) + options.separator

    def result(self):
        if not self.widget:
            return '\n'
        count = len(self.kinds)
        order = range(count)
        if self.options.output_by_row:
            order = [index for row in range(self.rows) for index in range(row, count, self.rows)]
        return ''.join(map(self.field_output, order)) + '\n'
