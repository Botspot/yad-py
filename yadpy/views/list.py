"""--list"""
import time

from ..dialog import View, fix_markup, scrolled
from ..gtk import Gdk, GdkPixbuf, GLib, GObject, Gtk, Pango
from ..options import STRICT, to_float, to_int, warn

NUMBERS = ('NUM', 'SZ', 'BAR')
ATTRIBUTES = {'@fore@': 'foreground', '@back@': 'cell-background', '@font@': 'font'}
EAGER_ICONS = 40  # icons to load before the window opens. The others follow when it is visible
CLEAR_WAIT = 300  # milliseconds until a list is really cleared if nothing new arrives
MORE_WAIT = 40  # milliseconds without input after which the new content of a cleared list counts as complete
LONGEST_WAIT = 0.4  # seconds until something new must be visible


def create(dialog):
    return ListView(dialog)


def column_numbers(text, count):
    """Turn "1,3" into {0, 2}. All columns if there is no text."""
    if text is None:
        return set(range(count))
    return {to_int(number) - 1 for number in text.split(',')}


def wide(value):
    """PyGObject assumes that all numbers have 32 bits, unless told otherwise."""
    if type(value) is int and not -2**31 <= value < 2**31:
        return GObject.Value(GObject.TYPE_INT64, value)
    return value


class ListView(View):
    def __init__(self, dialog):
        super().__init__(dialog)
        options = self.options
        self.types = [kind for _, kind in options.column_list]
        self.count = len(self.types)
        if not self.count:
            warn('No column titles specified for List dialog.')
            return
        self.check = options.checklist or options.radiolist
        if self.check:
            self.types[0] = 'CHK' if options.checklist else 'RD'
        self.multiple = options.multiple and not self.check
        self.editing = None         # the cell editor, while there is one
        self.icons = []             # (row, column, file) of icons that are not loaded yet
        self.eager = EAGER_ICONS
        self.removed = False        # whether rows were removed while icons were waiting
        self.icon_source = 0
        self.pictures = {}          # column number: animation.Cells
        self.row = None             # row that is being filled from stdin, and its number of cells so far
        self.cells = 0
        self.rows_read = 0
        self.waiting = None         # lines that will replace the whole list, or None
        self.wait_source = 0
        self.cleared = self.replaced = 0.0
        self.following = True       # scroll to new rows with --tail

        # What is shown differs from the value for some types: formatted numbers, and text with markup mistakes in it.
        # Those get a second column in the model.
        self.shown = {}
        model_types = [{'CHK': bool, 'RD': bool, 'NUM': GObject.TYPE_INT64, 'SZ': GObject.TYPE_INT64, 'BAR': GObject.TYPE_INT64,
                        'FLT': float, 'IMG': GdkPixbuf.Pixbuf}.get(kind, str) for kind in self.types]
        for index, kind in enumerate(self.types):
            needs_markup = kind == 'TEXT' and not options.no_markup or index == options.tooltip_column - 1 and model_types[index] == str
            if kind in ('SZ', 'FLT') or (needs_markup and not STRICT):
                self.shown[index] = len(model_types)
                model_types.append(str)
        self.store = Gtk.ListStore.new(model_types)

        view = self.view = Gtk.TreeView(name='yad-list-widget', headers_visible=not options.no_headers,
                                        reorderable=bool(options.editable))
        view.set_rules_hint(not options.no_rules_hint)
        view.set_grid_lines({'horizontal': Gtk.TreeViewGridLines.HORIZONTAL, 'vertical': Gtk.TreeViewGridLines.VERTICAL,
                             'both': Gtk.TreeViewGridLines.BOTH}.get(options.grid_lines, Gtk.TreeViewGridLines.NONE))
        self.add_columns()

        if options.extra:
            words = options.extra
            for start in range(0, len(words), self.count):
                self.set_row(self.add_row(), words[start:start + self.count])
        selection = view.get_selection()
        self.select_handler = 0
        self.selections = 0         # how many times the --select-action has been started
        if options.listen or not options.extra:
            dialog.read_input(self.read_lines, early=True)
        view.set_model(self.store)

        search = options.search_column or (1 if options.checklist else 0)
        view.set_search_column(search - 1 if search <= self.count else search)
        if options.regex_search and 0 < search <= self.count and self.types[search - 1] == 'TEXT':
            view.set_search_equal_func(self.regex_search)
        if 0 < options.tooltip_column <= self.count:
            view.set_tooltip_column(self.shown.get(options.tooltip_column - 1, options.tooltip_column - 1))
        if 0 < options.sep_column <= self.count and options.sep_value is not None:
            view.set_row_separator_func(
                lambda model, row, *_: model.get_value(row, options.sep_column - 1) == options.sep_value)
        if options.no_selection:
            selection.set_mode(Gtk.SelectionMode.NONE)
            view.set_can_focus(False)
        else:
            if self.multiple:
                selection.set_mode(Gtk.SelectionMode.MULTIPLE)
            elif options.select_action:
                self.select_handler = selection.connect('changed', self.selected)
            view.connect('row-activated', self.activated)
            view.connect('key-press-event', self.key_pressed)
        if options.editable:
            view.connect('button-press-event', self.button_pressed)
        self.scroll_to_new()
        self.widget = scrolled(options, view)
        view.get_vadjustment().connect('value-changed', self.scrolled)

    def focus(self):
        if not self.count or self.options.extra or self.options.no_selection:
            return False
        # If the focus is left to GTK, it selects the first row, which would trigger the --select-action.
        # yad avoids that by accident, because it reads its input after the window has opened.
        self.view.grab_focus()
        return True

    def add_columns(self):
        options = self.options
        # the last column of each kind counts
        attributes = {self.types.index(kind): name for kind, name in ATTRIBUTES.items() if kind in self.types}
        editable = column_numbers(options.editable_cols, self.count) if options.editable else ()
        wrapped = column_numbers(options.wrap_cols, self.count) if options.wrap_width > 0 else ()
        ellipsized = column_numbers(options.ellipsize_cols, self.count) if options.ellipsize != 'none' else ()
        for index, (name, _) in enumerate(options.column_list):
            kind = self.types[index]
            if kind == 'HD' or index == options.hide_column - 1 or kind in ATTRIBUTES:
                continue
            source = self.shown.get(index, index)
            is_text = False
            if kind in ('CHK', 'RD'):
                cell, attribute = Gtk.CellRendererToggle(radio=kind == 'RD'), 'active'
                cell.connect('toggled', lambda _, path, column=index: self.toggle(self.store.get_iter_from_string(path)[1], column))
            elif kind == 'IMG':
                cell, attribute = Gtk.CellRendererPixbuf(), 'pixbuf'
            elif kind == 'BAR':
                cell, attribute = Gtk.CellRendererProgress(), 'value'
            else:
                is_text = True
                cell = Gtk.CellRendererText()
                attribute = 'text' if kind != 'TEXT' or options.no_markup else 'markup'
                if index in editable:
                    cell.set_property('editable', True)
                    cell.connect('editing-started', self.editing_started, index)
                    cell.connect('editing-canceled', self.editing_stopped)
                    cell.connect('edited', self.edited, index)
                if kind == 'TEXT':
                    if index in ellipsized:
                        mode = Pango.EllipsizeMode.START if STRICT else getattr(Pango.EllipsizeMode, options.ellipsize.upper())
                        cell.set_property('ellipsize', mode)
                    if index in wrapped:
                        cell.set_property('wrap-width', options.wrap_width)
                        cell.set_property('wrap-mode', Pango.WrapMode.WORD_CHAR)
            column = Gtk.TreeViewColumn(title=name)
            column.pack_start(cell, True)
            column.add_attribute(cell, attribute, source)
            for number, target in attributes.items():
                if is_text or target == 'cell-background':
                    column.add_attribute(cell, target, number)
            if kind not in ('CHK', 'RD', 'IMG'):
                column.set_sort_column_id(index)
                column.set_resizable(True)
            self.view.append_column(column)
            if kind == 'IMG':
                self.pictures[index] = self.dialog.animated_cells(
                    self.view, column, cell, index, lambda pixbuf, index=index, column=column: self.redraw(pixbuf, index, column))
            column.set_clickable(not options.no_click)
            if kind not in ('CHK', 'IMG') and options.expand_column in (0, index + 1):
                column.set_expand(True)

    def redraw(self, pixbuf, index, column):
        """Draw the visible cells with this picture again. Returns whether there are any."""
        found, start, end = self.view.get_visible_range()
        if not found:
            return False
        window, count = self.view.get_bin_window(), 0
        for number in range(int(start.to_string()), int(end.to_string()) + 1):
            found, row = self.store.iter_nth_child(None, number)
            if found and self.store.get_value(row, index) == pixbuf:
                window.invalidate_rect(self.view.get_cell_area(self.store.get_path(row), column), False)
                count += 1
        return count > 0

    # --- data ---

    def picture(self, index, name):
        """Returns the picture for a cell, and plays it if it is animated."""
        pixbuf = self.dialog.pixbuf(name)
        if index in self.pictures:
            self.pictures[index].add(name, pixbuf)
        return pixbuf

    def convert(self, index, text):
        """Returns the value for the model, and what to show if that is different."""
        kind = self.types[index]
        if kind in ('CHK', 'RD'):
            return text.lower() == 'true', None
        if kind == 'FLT':
            value = to_float(text)
            return value, f'{value:.{self.options.float_precision}f}'
        if kind in NUMBERS:
            value = to_int(text)
            if kind == 'BAR':
                return max(0, min(value, 100)), None
            value = max(-2**63, min(value, 2**63 - 1))
            if kind == 'SZ':
                flags = GLib.FormatSizeFlags.IEC_UNITS if self.options.iec_format else GLib.FormatSizeFlags.DEFAULT
                return value, GLib.format_size_full(value % 2**64, flags)
            return value, None
        if '\0' in text:
            text = text.partition('\0')[0]
        return text, fix_markup(text) if index in self.shown else None

    def set_row(self, row, texts, first=0, reuse=False):
        """Fill the cells of a row, starting at the column number "first".
        If reuse is set, the row has been in use before: only touch cells that are different, so that nothing else is drawn again.
        Returns whether some text in it is the same as before."""
        columns, values = [], []
        for index, text in enumerate(texts, first):
            if index >= self.count:
                break
            if self.types[index] == 'IMG':
                if (text, False) in self.dialog.pixbufs or self.eager > 0:
                    self.eager -= 1
                    columns.append(index)
                    values.append(self.picture(index, text))
                else:
                    self.icons.append((row, index, text))
                    if not self.icon_source:
                        # after drawing, but before reading more input
                        self.icon_source = GLib.idle_add(self.load_icons, priority=GLib.PRIORITY_HIGH_IDLE + 26)
                        self.dialog.sources.append(self.icon_source)
                    if reuse:
                        columns.append(index)
                        values.append(None)
                continue
            if not text and self.types[index] not in ('CHK', 'RD', 'FLT') + NUMBERS:
                if reuse:
                    columns += [index, self.shown.get(index, index)]
                    values += [None, None]
                continue  # leave it unset
            value, shown = self.convert(index, text)
            columns.append(index)
            values.append(value)
            if index in self.shown:
                columns.append(self.shown[index])
                values.append(shown)
        same_text = False
        for column, value in zip(columns, values):
            if reuse:
                if self.store.get_value(row, column) != value:
                    empty = value is None
                    self.store.set_value(row, column, GObject.Value(self.store.get_column_type(column)) if empty else wide(value))
                elif value and column < self.count and self.types[column] in ('TEXT', 'HD'):
                    same_text = True
            elif value is not None:  # not all pictures can be loaded
                self.store.set_value(row, column, wide(value))
        return same_text

    def load_icons(self):
        end = time.monotonic() + 0.01
        while self.icons and time.monotonic() < end:
            row, column, name = self.icons.pop(0)
            if not self.removed or self.store.iter_is_valid(row):
                pixbuf = self.picture(column, name)
                if pixbuf:
                    self.store.set_value(row, column, pixbuf)
        if self.icons:
            return True
        self.icon_source = 0
        self.removed = False
        return False

    def add_row(self):
        return self.store.prepend() if self.options.add_on_top else self.store.append()

    def remove_row(self, row):
        self.removed = bool(self.icons)
        self.store.remove(row)

    def clear(self):
        self.icons.clear()
        self.row, self.cells, self.rows_read, self.eager = None, 0, 0, EAGER_ICONS
        selection = self.view.get_selection()
        if self.select_handler:
            selection.handler_block(self.select_handler)
        self.store.clear()
        if self.select_handler:
            selection.handler_unblock(self.select_handler)

    # Scripts update a list by clearing it (with a form feed) and writing all of it again, maybe several times per second. To
    # make that invisible, a cleared list stays as it is until its new content has arrived. Then only the differences are applied.

    def read_lines(self, lines):
        clear = -1
        if self.view.get_model() and not STRICT:  # before the window opens, there is nothing to see
            clear = max((number for number, line in enumerate(lines) if line[:1] == '\f'), default=-1)
        if clear < 0 and self.waiting is None:
            self.add_lines(lines)
            self.scroll_to_new()
            return
        now = time.monotonic()
        if clear >= 0:
            if self.waiting and now - self.replaced > LONGEST_WAIT:
                self.replace_rows()  # that list was complete. Without this, very frequent changes would never be shown
            self.waiting, self.cleared = [], now
        self.waiting += lines[clear + 1:]
        if self.waiting and now - self.cleared > LONGEST_WAIT:
            self.replace_rows()  # the new list arrives slowly, so show what there is
            return
        if self.wait_source:
            GLib.source_remove(self.wait_source)
        self.wait_source = GLib.timeout_add(MORE_WAIT if self.waiting else CLEAR_WAIT, self.replace_rows)

    def replace_rows(self):
        """Make the list look like the lines in self.waiting."""
        if self.wait_source:
            GLib.source_remove(self.wait_source)
            self.wait_source = 0
        lines, self.waiting = self.waiting, None
        self.replaced = time.monotonic()
        if lines is None:
            return False
        options = self.options
        sorting = self.store.get_sort_column_id()[0]
        if options.limit > 0 or options.add_on_top or sorting or self.editing:
            self.clear()
            self.add_lines(lines)
            self.scroll_to_new()
            return False

        selection = self.view.get_selection()
        if self.select_handler:
            selection.handler_block(self.select_handler)
        if not options.no_selection:
            selection.unselect_all()
        self.icons.clear()
        self.eager = EAGER_ICONS
        old_count = self.store.iter_n_children(None)
        row_count = -(-len(lines) // self.count)
        same = 0
        found, row = self.store.get_iter_first()
        for number in range(min(old_count, row_count)):
            texts = lines[number * self.count:(number + 1) * self.count]
            self.row, self.cells = row.copy(), len(texts)
            same += self.set_row(self.row, texts + [''] * (self.count - len(texts)), 0, True)
            found = self.store.iter_next(row)
        while found:
            found = self.store.remove(row)
            self.removed = True
        self.rows_read = min(old_count, row_count)
        if not row_count:
            self.row, self.cells = None, 0
        if self.select_handler:
            selection.handler_unblock(self.select_handler)
        self.add_lines(lines[old_count * self.count:])
        if same * 2 <= max(old_count, row_count):  # something else is shown now, and not just an update
            self.following = True
            self.view.get_vadjustment().set_value(0)
        self.scroll_to_new()
        return False

    def add_lines(self, lines):
        options = self.options
        position, count = 0, len(lines)
        while position < count:
            if lines[position][:1] == '\f':
                self.clear()
                position += 1
                continue
            if self.row is None or self.cells == self.count:
                if options.limit > 0 and self.rows_read >= options.limit:
                    children = self.store.iter_n_children(None)
                    found, old = self.store.iter_nth_child(None, children - 1 if options.add_on_top and not STRICT else 0)
                    if found:
                        self.remove_row(old)
                self.row, self.cells = self.add_row(), 0
                self.rows_read += 1
            texts = lines[position:position + self.count - self.cells]
            for index, text in enumerate(texts):
                if text[:1] == '\f':
                    texts = texts[:index]
                    break
            self.set_row(self.row, texts, self.cells)
            self.cells += len(texts)
            position += len(texts)

    def scrolled(self, position):
        """With --tail, only follow new rows while the newest ones are visible."""
        if self.options.add_on_top:
            self.following = position.get_value() <= 5
        else:
            self.following = position.get_value() >= position.get_upper() - position.get_page_size() - 5

    def scroll_to_new(self):
        rows = self.store.iter_n_children(None)
        if self.options.tail and rows and self.view.get_model() and (self.following or STRICT):
            path = Gtk.TreePath.new_from_string('0' if self.options.add_on_top else str(rows - 1))
            self.view.scroll_to_cell(path, None, False, 1.0, 1.0)

    def row_words(self, row):
        """The cells of a row as words for a shell."""
        words = []
        for index, kind in enumerate(self.types):
            if kind == 'IMG':
                words.append("''")
                continue
            value = self.store.get_value(row, index)
            if kind in ('CHK', 'RD'):
                words.append('TRUE' if value else 'FALSE')
            elif kind == 'FLT':
                words.append(f'{value:f}')
            elif kind in NUMBERS:
                words.append(str(value))
            elif value is not None:
                words.append(GLib.shell_quote(value))
            elif not STRICT:
                words.append("''")  # yad skips empty cells, so all following cells get another number
        return ' '.join(words)

    # --- events ---

    def run_action(self, action, row, on_done=None, variables=()):
        from ..commands import insert
        words = ' ' + self.row_words(row)
        command = insert(action, words) if '%s' in action else action + ' ' + words
        self.dialog.spawn(command, on_done, variables)

    def selected(self, selection):
        found, _, row = selection.get_selected()
        if found:
            self.selections += 1  # tells panes which command is the newest, see Pane.outdated()
            self.run_action(self.options.select_action, row, variables={'YAD_SELECTION': f'{self.dialog.pid}:{self.selections}'})

    def activated(self, _, path, column):
        found, row = self.store.get_iter(path)
        action = self.options.dclick_action
        if not found:
            return
        if action and action[0] == '@':
            def update(code, output):
                if code == 0 and self.store.iter_is_valid(row):
                    self.set_row(row, output.split('\n')[:self.count])
            self.run_action(action[1:], row, update)
        elif action:
            self.run_action(action, row)
        elif self.check:
            self.toggle(row, 0)
        elif self.options.plug == -1:
            self.dialog.accept()

    def key_pressed(self, _, event):
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if self.options.dclick_action and not event.state & Gdk.ModifierType.CONTROL_MASK:
                return False
            self.dialog.accept()
            return True
        return False

    def toggle(self, row, column):
        value = self.store.get_value(row, column)
        if self.types[column] == 'RD':
            found, other = self.store.get_iter_first()
            while found:
                self.store.set_value(other, column, False)
                found = self.store.iter_next(other)
            value = False
        self.store.set_value(row, column, not value)

    def regex_search(self, model, column, key, row, *_):
        import re
        try:
            return not re.search(key, model.get_value(row, column) or '', re.IGNORECASE)
        except re.error:
            return True

    def editing_started(self, _, editor, path, index):
        self.editing = editor
        if index in self.shown and self.types[index] == 'TEXT':
            # edit the real text, without the markup having been removed or corrected
            editor.set_text(self.store.get_value(self.store.get_iter_from_string(path)[1], index) or '')

    def editing_stopped(self, _):
        self.editing = None

    def edited(self, _, path, text, index):
        self.editing = None
        found, row = self.store.get_iter_from_string(path)
        if found:
            value, shown = self.convert(index, text)
            self.store.set_value(row, index, wide(value))
            if index in self.shown:
                self.store.set_value(row, self.shown[index], shown)

    def button_pressed(self, _, event):
        if event.button != 3:
            return False
        menu = Gtk.Menu()
        menu.attach_to_widget(self.view)
        for label, icon, action in (('Add row', 'list-add', self.menu_add), ('Delete row', 'list-remove', self.menu_delete),
                                    ('Duplicate row', 'edit-copy', self.menu_copy)):
            item = Gtk.ImageMenuItem(label=label, image=Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU))
            item.connect('activate', action)
            menu.append(item)
        menu.show_all()
        menu.popup_at_pointer(event)
        return False  # let GTK select the row under the mouse

    def menu_add(self, _):
        row = self.add_row()
        self.scroll_to_new()
        if self.options.add_action:
            def update(code, output):
                if code == 0 and self.store.iter_is_valid(row):
                    self.set_row(row, output.split('\n')[:self.count])
            self.dialog.spawn(self.options.add_action, update)

    def selected_rows(self):
        paths = self.view.get_selection().get_selected_rows()[0]
        return [self.store.get_iter(path)[1] for path in paths]

    def menu_delete(self, _):
        for row in self.selected_rows():
            self.remove_row(row)

    def menu_copy(self, _):
        for row in self.selected_rows():
            new = self.store.insert_after(row)
            for column in range(self.store.get_n_columns()):
                value = self.store.get_value(row, column)
                if value is not None:
                    self.store.set_value(new, column, wide(value))

    # --- result ---

    def cell_output(self, row, index):
        kind = self.types[index]
        if kind in ATTRIBUTES:
            return ''
        if kind == 'IMG':
            return self.dialog.quote('') + self.options.separator
        value = self.store.get_value(row, index)
        if kind in ('CHK', 'RD'):
            text = 'TRUE' if value else 'FALSE'
        elif kind == 'FLT':
            text = f'{value:.{self.options.float_precision}f}'
        elif value is None:
            text = '(null)' if STRICT and not self.options.quoted_output else ''
        else:
            text = str(value)
        return self.dialog.quote(text) + self.options.separator

    def row_output(self, row):
        only = self.options.print_column
        columns = [only - 1] if 0 < only <= self.count and not self.options.print_all else range(self.count)
        return ''.join(self.cell_output(row, index) for index in columns) + '\n'

    def result(self):
        if not self.count:
            return ''
        if self.waiting is not None and (self.options.print_all or self.check):
            self.replace_rows()
        if not self.options.print_all and not self.check:
            return ''.join(map(self.row_output, self.selected_rows()))
        out = []
        found, row = self.store.get_iter_first()
        while found:
            if self.options.print_all or self.store.get_value(row, 0):
                out.append(self.row_output(row))
            found = self.store.iter_next(row)
        return ''.join(out)
