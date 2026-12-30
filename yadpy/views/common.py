"""Things that several dialog types use."""
import time

from ..gtk import Gdk, GdkPixbuf, GLib, Gtk
from ..options import STRICT


def parse_color(text):
    color = Gdk.RGBA()
    text = text.strip()
    # hexadecimal colors with alpha, which --alpha prints, but GTK 3 cannot read
    digits = text[1:]
    if text[:1] == '#' and len(digits) in (8, 16) and all(char in '0123456789abcdefABCDEF' for char in digits):
        size = len(digits) // 4
        numbers = [int(digits[i:i + size], 16) / (16 ** size - 1) for i in range(0, len(digits), size)]
        color.red, color.green, color.blue, color.alpha = numbers
        return color
    return color if color.parse(text) else None


def format_color(options, color):
    red, green, blue, alpha = (round(part * 65535) for part in (color.red, color.green, color.blue, color.alpha))
    if options.mode == 'rgb':
        scale = 255 if STRICT else 257  # yad prints up to 257 instead of 255
        text = ', '.join(f'{part / scale:.1f}' for part in (red, green, blue))
        return f'rgba({text}, {alpha / 65535:.1f})' if options.alpha else f'rgb({text})'
    if options.extra_digits:
        return f'#{red:04x}{green:04x}{blue:04x}' + (f'{alpha:x}' if STRICT else f'{alpha:04x}') * bool(options.alpha)
    return f'#{red >> 8:02x}{green >> 8:02x}{blue >> 8:02x}' + (f'{alpha >> 8:x}' if STRICT else f'{alpha >> 8:02x}') * bool(options.alpha)


def completion(options, words):
    import re
    result = Gtk.EntryCompletion()
    store = Gtk.ListStore.new([str])
    for word in words:
        store.set_value(store.append(), 0, word)
    result.set_model(store)
    result.set_text_column(0)
    kind = options.complete

    def matches(_, key, row, *__):
        value = (store.get_value(row, 0) or '').lower()
        if not key:
            return False
        if kind == 'regex':
            try:
                return bool(re.search(key, value, re.IGNORECASE))
            except re.error:
                return False
        found = [word.lower() in value for word in key.split()]
        return any(found) if kind == 'any' else all(found)
    if kind != 'simple':
        result.set_match_func(matches)
    return result


def parse_date(text, form):
    for option in (form, '%x', '%Y-%m-%d'):
        try:
            return time.strptime(text, option)
        except ValueError:
            pass
    return None


def format_date(calendar, form):
    year, month, day = calendar.get_date()
    seconds = time.mktime((year, month + 1, day, 12, 0, 0, 0, 0, -1))
    return time.strftime(form, time.localtime(seconds))


def setup_chooser(dialog, chooser):
    """Add the filters, preview and --show-hidden to a file chooser."""
    options = dialog.options
    for kind, text in options.filters:
        file_filter = Gtk.FileFilter()
        name, bar, patterns = (text or '').partition('|')
        if kind == 'image-filter':
            file_filter.set_name(text or 'Images')
            file_filter.add_pixbuf_formats()
        else:
            file_filter.set_name(name.strip())
            for pattern in (patterns if bar else name).split():
                (file_filter.add_mime_type if kind == 'mime-filter' else file_filter.add_pattern)(pattern)
        chooser.add_filter(file_filter)
    if options.show_hidden:
        chooser.connect('map', lambda widget: widget.set_show_hidden(True))
    if options.add_preview:
        image = Gtk.Image()
        chooser.set_preview_widget(image)

        def update(widget):
            path, pixbuf = widget.get_preview_filename(), None
            if path:
                try:
                    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(path, 256, 256)
                except GLib.GError:
                    pass
            if pixbuf:
                image.set_from_pixbuf(pixbuf)
            widget.set_preview_widget_active(bool(pixbuf))
        chooser.connect('update-preview', update)
