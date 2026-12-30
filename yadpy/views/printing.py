"""--print. The dialog, including preview and "Print to File", comes from GTK."""
import os

from ..gtk import Gdk, GdkPixbuf, GLib, Gtk, Pango, load
from ..options import warn
from ..dialog import decode

HEADER = 45.0  # height of the header with the space below it, in points
LINE = 11.0


def run(options):
    name = options.filename
    if not name:
        warn('Filename is not specified.')
        return 1
    if not os.path.exists(name):
        warn(f'File {name} not found.')
        return 1
    return print_raw(options) if options.type == 'raw' else Printer(options).run()


class Printer:
    def __init__(self, options):
        self.options = options
        self.top = HEADER if options.headers else 0
        operation = self.operation = Gtk.PrintOperation(unit=Gtk.Unit.POINTS, job_name=f'yad-{os.path.basename(options.filename)}-{os.getpid()}',
                                                        embed_page_setup=True)
        if options.type == 'image':
            operation.set_n_pages(1)
            operation.connect('draw-page', self.draw_image)
        else:
            with open(options.filename, 'rb') as file:
                self.lines = decode(file.read()).expandtabs().split('\n')
            operation.connect('begin-print', self.count_pages)
            operation.connect('draw-page', self.draw_text)

    def run(self):
        try:
            result = self.operation.run(Gtk.PrintOperationAction.PRINT_DIALOG, None)
        except GLib.GError as error:
            warn(f'Printing failed: {error.message}')
            return 1
        return 1 if result in (Gtk.PrintOperationResult.CANCEL, Gtk.PrintOperationResult.ERROR) else 0

    def count_pages(self, operation, context):
        self.per_page = max(int((context.get_height() - self.top) / LINE), 1)
        operation.set_n_pages(-(-len(self.lines) // self.per_page))

    def show(self, context, text, x, y, font):
        pango_cairo = load('PangoCairo', '1.0')
        layout = context.create_pango_layout()
        layout.set_font_description(font)
        layout.set_text(text, -1)
        cairo = context.get_cairo_context()
        width = layout.get_pixel_size()[0]
        cairo.move_to(x if x >= 0 else context.get_width() + x - width, y)
        pango_cairo.show_layout(cairo, layout)

    def draw_header(self, context, page):
        if self.options.headers:
            font = Pango.FontDescription.from_string('Sans 9')
            self.show(context, os.path.basename(self.options.filename), 0, 5, font)
            self.show(context, f'{page + 1}/{self.operation.get_property("n-pages")}', -4, 5, font)
            cairo = context.get_cairo_context()
            cairo.move_to(0, 28)
            cairo.line_to(context.get_width(), 28)
            cairo.set_line_width(1)
            cairo.stroke()

    def draw_text(self, _, context, page):
        self.draw_header(context, page)
        if self.options.fontname:
            font = Pango.FontDescription.from_string(self.options.fontname)
        else:
            font = Pango.FontDescription.from_string('Monospace')
            font.set_absolute_size(LINE * 0.85 * Pango.SCALE)
        start = page * self.per_page
        self.show(context, '\n'.join(self.lines[start:start + self.per_page]), 0, self.top, font)

    def draw_image(self, _, context, page):
        self.draw_header(context, page)
        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_file(self.options.filename)
        except GLib.GError as error:
            return warn(error.message)
        cairo = context.get_cairo_context()
        factor = min(context.get_width() / pixbuf.get_width(), (context.get_height() - self.top) / pixbuf.get_height(), 1)
        cairo.translate(0, self.top)
        cairo.scale(factor, factor)  # keeps the full resolution of the picture, unlike shrinking it first
        Gdk.cairo_set_source_pixbuf(cairo, pixbuf, 0, 0)
        cairo.paint()


def print_raw(options):
    """Send a .ps or .pdf file to the printer as it is. CUPS accepts both for every printer."""
    if not options.filename.endswith(('.ps', '.pdf')):
        warn('This file type is not supported for raw printing.')
        return 1
    load('GdkX11', '3.0')
    dialog = Gtk.PrintUnixDialog(title=options.title or 'Print')
    dialog.set_manual_capabilities(Gtk.PrintCapabilities.COPIES | Gtk.PrintCapabilities.COLLATE)
    if dialog.run() != Gtk.ResponseType.OK:
        return 1
    job = Gtk.PrintJob.new(f'yad-{os.path.basename(options.filename)}', dialog.get_selected_printer(), dialog.get_settings(),
                           dialog.get_page_setup())
    failed = []

    def done(_, __, error):
        if error:
            warn(f'Printing failed: {error.message}')
            failed.append(error)
        Gtk.main_quit()
    try:
        job.set_source_file(options.filename)
    except GLib.GError as error:
        warn(f'Load source file failed: {error.message}')
        return 1
    dialog.hide()
    job.send(done)
    Gtk.main()
    return 1 if failed else 0
