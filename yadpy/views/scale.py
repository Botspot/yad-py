"""--scale"""
from ..dialog import HORIZONTAL, VERTICAL, View
from ..gtk import Gtk
from ..options import warn


def create(dialog):
    return ScaleView(dialog)


class ScaleView(View):
    def __init__(self, dialog):
        super().__init__(dialog)
        options = self.options
        low, high, step = options.min_value, options.max_value, options.step
        self.scale = None
        if low >= high:
            warn('Maximum value must be greater than minimum value.')
            return
        value = low if options.value is None else options.value
        if not low <= value <= high:
            warn('Initial value less than minimal.' if value < low else 'Initial value greater than maximum.')
            value = max(low, min(value, high))
        page = step * 10 if options.page == -1 else options.page
        direction = VERTICAL if options.vertical else HORIZONTAL
        scale = self.scale = Gtk.Scale(orientation=direction, name='yad-scale-widget', draw_value=not options.hide_value,
                                       adjustment=Gtk.Adjustment.new(value, low, high, step, page, 0))
        scale.set_digits(0)
        scale.set_inverted(bool(options.vertical) != bool(options.invert))
        for name, number in options.marks:
            scale.add_mark(number, Gtk.PositionType.LEFT if options.vertical else Gtk.PositionType.BOTTOM, name)
        self.widget = Gtk.Box(orientation=direction, spacing=1)
        self.widget.pack_start(scale, True, True, 2)
        self.buttons = []
        if options.inc_buttons:
            for label, change in (('-', -step), ('+', step)):
                button = Gtk.Button(label=label, relief=Gtk.ReliefStyle.NONE)
                button.connect('clicked', lambda _, change=change: scale.set_value(scale.get_value() + change))
                first = (label == '+') == bool(options.vertical)
                (self.widget.pack_start if first else self.widget.pack_end)(button, False, False, 0)
                if first:
                    self.widget.reorder_child(button, 0)
                self.buttons.append(button)
        self.update()
        scale.connect('value-changed', self.changed)

    def focus(self):
        if self.scale:
            self.scale.grab_focus()
        return bool(self.scale)

    def update(self):
        if self.buttons:
            self.buttons[0].set_sensitive(self.scale.get_value() > self.options.min_value)
            self.buttons[1].set_sensitive(self.scale.get_value() < self.options.max_value)

    def changed(self, _):
        if self.options.print_partial:
            self.dialog.write(self.result())
        self.update()

    def result(self):
        return f'{self.scale.get_value():.0f}\n' if self.scale else ''
