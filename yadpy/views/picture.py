"""--picture"""
from ..dialog import View, scrolled
from ..gtk import GdkPixbuf, GLib, Gtk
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
        animation = None
        if options.filename:
            try:
                animation = GdkPixbuf.PixbufAnimation.new_from_file(dialog.path(options.filename))
            except GLib.GError as error:
                warn(error.message)
        if animation is None:
            self.image.set_from_icon_name('image-missing', Gtk.IconSize.DIALOG)
        elif animation.is_static_image():
            self.original = self.current = animation.get_static_image()
            self.image.set_from_pixbuf(self.current)
            self.widget.get_child().connect('button-press-event', self.pressed)
            if options.size == 'fit':
                self.width = 0
                self.widget.connect('size-allocate', lambda _, area: GLib.idle_add(self.fit_once, area.width, area.height))
        else:
            self.image.set_from_animation(animation)

    def show(self, pixbuf):
        if pixbuf:
            self.current = pixbuf
            self.image.set_from_pixbuf(pixbuf)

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
        self.show(self.original.scale_simple(max(1, int(width * factor)), max(1, int(height * factor)), GdkPixbuf.InterpType.BILINEAR))

    def grow(self, change):
        # yad adds the same number of pixels to both sides, which distorts pictures that are not square
        width, height = self.current.get_width(), self.current.get_height()
        factor = max(width + change, 1) / width
        self.show(self.current.scale_simple(max(1, round(width * factor)), max(1, round(height * factor)), GdkPixbuf.InterpType.BILINEAR))

    def pressed(self, widget, event):
        if event.button != 3:
            return False
        rotation, change = GdkPixbuf.PixbufRotation, self.options.inc
        menu = Gtk.Menu()
        menu.attach_to_widget(widget)
        for label, icon, action in (
                ('Fit to window', 'zoom-fit-best', self.fit),
                ('Original size', 'zoom-original', lambda: self.show(self.original)),
                ('Increase size', 'zoom-in', lambda: self.grow(change)),
                ('Decrease size', 'zoom-out', lambda: self.grow(-change)),
                ('Rotate left', 'object-rotate-left', lambda: self.show(self.current.rotate_simple(rotation.COUNTERCLOCKWISE))),
                ('Rotate right', 'object-rotate-right', lambda: self.show(self.current.rotate_simple(rotation.CLOCKWISE))),
                ('Flip vertical', 'object-flip-vertical', lambda: self.show(self.current.flip(False))),
                ('Flip horizontal', 'object-flip-horizontal', lambda: self.show(self.current.flip(True)))):
            if label.startswith('Rotate left'):
                menu.append(Gtk.SeparatorMenuItem())
            item = Gtk.ImageMenuItem(label=label, image=Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU))
            item.connect('activate', lambda _, action=action: action())
            menu.append(item)
        menu.show_all()
        menu.popup_at_pointer(event)
        return True
