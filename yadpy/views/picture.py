"""--picture"""
from ..dialog import View, scrolled
from ..gtk import Gdk, GdkPixbuf, GLib, Gtk
from ..options import warn


def create(dialog):
    return PictureView(dialog)


class PictureView(View):
    def __init__(self, dialog):
        super().__init__(dialog)
        options = self.options
        self.image = Gtk.Image()
        self.original = self.current = None
        self.widget = scrolled(options, self.image, Gtk.ShadowType.NONE)
        self.changes = []  # functions that make the current picture from the original one
        animation = dialog.animation(options.filename) if options.filename else None
        if animation:
            animation.attach(self.image, self.show_frame)
        elif options.filename:
            try:
                self.show_frame(GdkPixbuf.Pixbuf.new_from_file(dialog.path(options.filename)))
            except GLib.GError as error:
                warn(error.message)
        if self.original is None:
            self.image.set_from_icon_name('image-missing', Gtk.IconSize.DIALOG)
            return
        self.widget.get_child().add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.widget.get_child().connect('button-press-event', self.pressed)
        if options.size == 'fit':
            self.width = 0
            self.widget.connect('size-allocate', lambda _, area: GLib.idle_add(self.fit_once, area.width, area.height))

    def show_frame(self, pixbuf):
        self.original = self.current = pixbuf
        for change in self.changes:
            self.current = change(self.current) or self.current
        self.image.set_from_pixbuf(self.current)

    def change(self, function):
        """Change the current picture, and the following ones if it is animated."""
        self.changes.append(function)
        self.current = function(self.current) or self.current
        self.image.set_from_pixbuf(self.current)

    def reset(self, *changes):
        self.changes = list(changes)
        self.show_frame(self.original)

    def scale(self, width, height):
        """Returns a function that scales a picture to this size."""
        width, height = max(1, width), max(1, height)
        return lambda pixbuf: pixbuf.scale_simple(width, height, GdkPixbuf.InterpType.BILINEAR)

    def fit_once(self, width, height):
        """Fit the picture, and again when the window is resized."""
        if (width, height) != self.width:
            self.width = (width, height)
            self.fit()
        return False

    def fit(self):
        area = self.widget.get_allocation()
        width, height = self.original.get_width(), self.original.get_height()
        factor = min(1, (area.width - 2) / width, (area.height - 2) / height)
        self.reset(self.scale(int(width * factor), int(height * factor)))

    def grow(self, change):
        # yad adds the same number of pixels to both sides, which distorts pictures that are not square
        width, height = self.current.get_width(), self.current.get_height()
        factor = max(width + change, 1) / width
        self.change(self.scale(round(width * factor), round(height * factor)))

    def pressed(self, widget, event):
        if event.button != 3:
            return False
        rotation, change = GdkPixbuf.PixbufRotation, self.options.inc
        menu = Gtk.Menu()
        menu.attach_to_widget(widget)
        for label, icon, action in (
                ('Fit to window', 'zoom-fit-best', self.fit),
                ('Original size', 'zoom-original', self.reset),
                ('Increase size', 'zoom-in', lambda: self.grow(change)),
                ('Decrease size', 'zoom-out', lambda: self.grow(-change)),
                ('Rotate left', 'object-rotate-left', lambda: self.change(lambda pixbuf: pixbuf.rotate_simple(rotation.COUNTERCLOCKWISE))),
                ('Rotate right', 'object-rotate-right', lambda: self.change(lambda pixbuf: pixbuf.rotate_simple(rotation.CLOCKWISE))),
                ('Flip vertical', 'object-flip-vertical', lambda: self.change(lambda pixbuf: pixbuf.flip(False))),
                ('Flip horizontal', 'object-flip-horizontal', lambda: self.change(lambda pixbuf: pixbuf.flip(True)))):
            if label.startswith('Rotate left'):
                menu.append(Gtk.SeparatorMenuItem())
            item = Gtk.ImageMenuItem(label=label, image=Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU))
            item.connect('activate', lambda _, action=action: action())
            menu.append(item)
        menu.show_all()
        menu.popup_at_pointer(event)
        return True
