"""--text-info"""
import re

from ..dialog import JUSTIFY, View, decode, scrolled
from ..gtk import Gdk, Gtk, Pango
from ..options import STRICT, warn
from .common import parse_color

if STRICT:
    URL = re.compile(r'(?:https?|ftp)://[a-zA-Z0-9./_%#&-]+', re.IGNORECASE)
else:
    # Everything that can be part of an address, such as https://web.archive.org/web/2024*/https://example.com/?a=b,c
    URL = re.compile(r'\b(?:https?|ftp|file)://[^\s<>"`{}|\\^\x00-\x1f]+', re.IGNORECASE)


def trim_url(url):
    """Remove punctuation that belongs to the sentence around the address, and not to the address."""
    while url:
        last = url[-1]
        if last in '.,;:!?\'*' or (last in ')]' and url.count(last) > url.count('(['[')]'.index(last)])):
            url = url[:-1]
        else:
            break
    return url


def create(dialog):
    return TextView(dialog)


class TextView(View):
    def __init__(self, dialog):
        super().__init__(dialog)
        options = self.options
        self.buffer = Gtk.TextBuffer()
        view = self.view = Gtk.TextView(
            name='yad-text-widget', buffer=self.buffer, editable=bool(options.editable), justification=JUSTIFY[options.justify],
            left_margin=options.margins, right_margin=options.margins, cursor_visible=bool(options.editable or options.show_cursor))
        if options.wrap:
            view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        for text, apply in ((options.fore, view.override_color), (options.back, view.override_background_color)):
            color = text and parse_color(text)
            if color:
                apply(Gtk.StateFlags.NORMAL, color)
        view.override_font(Pango.FontDescription.from_string(options.fontname or 'Monospace'))
        view.connect('key-press-event', self.key_pressed)

        self.tag = None
        if options.show_uri:
            self.tag = Gtk.TextTag(foreground=options.uri_color or 'blue', underline=Pango.Underline.SINGLE)
            self.buffer.get_tag_table().add(self.tag)
            self.over_link = False
            view.connect('motion-notify-event', self.mouse_moved)
            view.connect('button-release-event', self.clicked)
            if options.editable:
                self.buffer.connect_after('changed', lambda _: self.linkify(self.buffer.get_start_iter()))
        if options.filename is not None:
            try:
                with open(dialog.path(options.filename), 'rb') as file:
                    self.append(decode(file.read()))
            except OSError as error:
                warn(f"Cannot open file '{options.filename}': {error.strerror}")
        self.widget = scrolled(options, view)
        self.bottom = self.widget.get_vadjustment()
        self.following = True
        if options.listen or options.filename is None:
            self.line_start, self.skipping = True, False
            dialog.read_input(self.read_text, early=True, raw=True)
        if not options.tail:
            self.buffer.place_cursor(self.buffer.get_start_iter())
        else:
            # Keep showing the end, until the user scrolls away from it. yad jumps back with every line
            self.bottom.connect('changed', self.follow)
            self.bottom.connect('value-changed', self.scrolled)

    def follow(self, bottom):
        if self.following or STRICT:
            bottom.set_value(bottom.get_upper() - bottom.get_page_size())

    def scrolled(self, bottom):
        self.following = bottom.get_value() >= bottom.get_upper() - bottom.get_page_size() - 5

    def read_text(self, text):
        if self.skipping:
            _, newline, text = text.partition('\n')
            self.skipping, self.line_start = not newline, True
        # a line that starts with a form feed character clears the text, and is not shown itself
        clear = max(text.rfind('\n\f') + 1, 0 if self.line_start and text[:1] == '\f' else -1)
        if clear > 0 or (clear == 0 and self.line_start and text[:1] == '\f'):
            self.buffer.set_text('', 0)
            _, newline, text = text[clear:].partition('\n')
            self.skipping, self.line_start = not newline, True
        if text:
            self.append(text)
            self.line_start = text[-1] == '\n'

    def append(self, text):
        end = self.buffer.get_end_iter()
        offset = end.get_offset()
        self.buffer.insert(end, text.replace('\0', '\ufffd'), -1)
        if self.tag and not self.options.editable:
            self.linkify(self.buffer.get_iter_at_offset(offset))

    # --- links ---

    def linkify(self, start):
        """Find the links from here to the end."""
        start.set_line_offset(0)
        end = self.buffer.get_end_iter()
        self.buffer.remove_tag(self.tag, start, end)
        base = start.get_offset()
        text = self.buffer.get_slice(start, end, True)
        for match in URL.finditer(text):
            url = match.group() if STRICT else trim_url(match.group())
            self.buffer.apply_tag(self.tag, self.buffer.get_iter_at_offset(base + match.start()),
                                  self.buffer.get_iter_at_offset(base + match.start() + len(url)))

    def link_at(self, event):
        x, y = self.view.window_to_buffer_coords(Gtk.TextWindowType.TEXT, int(event.x), int(event.y))
        found, place = self.view.get_iter_at_location(x, y)
        return place if found and place.has_tag(self.tag) else None

    def mouse_moved(self, _, event):
        over = self.link_at(event) is not None
        if over != self.over_link:
            self.over_link = over
            window = self.view.get_window(Gtk.TextWindowType.TEXT)
            window.set_cursor(Gdk.Cursor.new_from_name(self.view.get_display(), 'pointer' if over else 'text'))
        return False

    def clicked(self, _, event):
        # on release, so that the text of a link can be selected with the mouse
        if event.button == 1 and not self.buffer.get_has_selection():
            place = self.link_at(event)
            if place:
                end = place.copy()
                if not place.starts_tag(self.tag):
                    place.backward_to_tag_toggle(self.tag)
                end.forward_to_tag_toggle(self.tag)
                self.dialog.open_link(place.get_text(end))
        return False

    # --- searching ---

    def key_pressed(self, _, event):
        if event.state & Gdk.ModifierType.CONTROL_MASK and event.keyval in (Gdk.KEY_s, Gdk.KEY_S, Gdk.KEY_f, Gdk.KEY_F):
            self.show_search()
            return True
        return False

    def show_search(self):
        if not hasattr(self, 'search'):
            self.search = Gtk.Popover(relative_to=self.widget, position=Gtk.PositionType.TOP)
            self.entry = Gtk.SearchEntry(visible=True, placeholder_text='Search')
            self.search.add(self.entry)
            self.entry.connect('search-changed', lambda _: self.find(False))
            self.entry.connect('activate', lambda _: self.find(True))
            self.search.set_pointing_to(Gdk.Rectangle())
        self.search.popup()
        self.entry.grab_focus()

    def find(self, following):
        """Select the first match, or the next one. The search text can be a regular expression, like in yad."""
        key = self.entry.get_text()
        if not key:
            return
        text = self.buffer.get_slice(*self.buffer.get_bounds(), True)
        try:
            regex = re.compile(key, re.IGNORECASE)
        except re.error:
            regex = re.compile(re.escape(key), re.IGNORECASE)
        start = 0
        if following:
            selected, _, end = self.buffer.get_selection_bounds()
            start = end.get_offset() if selected else 0
        match = regex.search(text, start) or regex.search(text)
        if match:
            begin, end = (self.buffer.get_iter_at_offset(offset) for offset in match.span())
            self.buffer.select_range(begin, end)
            self.view.scroll_to_iter(begin, 0.1, False, 0, 0)

    def result(self):
        return self.buffer.get_text(*self.buffer.get_bounds(), False) if self.options.editable else ''
