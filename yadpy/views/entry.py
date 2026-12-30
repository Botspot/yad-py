"""--entry"""
from ..dialog import HORIZONTAL, View
from ..gtk import Gdk, Gtk
from ..options import STRICT, to_float, to_int, warn
from . import common


def create(dialog):
    return EntryView(dialog)


class EntryView(View):
    def __init__(self, dialog):
        super().__init__(dialog)
        options = self.options
        words = options.extra or []
        self.widget = Gtk.Box(orientation=HORIZONTAL, spacing=5)
        self.combo = None
        if options.numeric:
            entry = outer = self.number_entry(words)
        elif words and not options.completion:
            editable = options.editable or options.settings['combo_always_editable']
            outer = self.combo = Gtk.ComboBoxText.new_with_entry() if editable else Gtk.ComboBoxText.new()
            outer.set_name('yad-entry-edit-combo' if editable else 'yad-entry-combo')
            for word in words:
                outer.append_text(word)
            active = 0
            if options.entry_text is not None:
                same = [index for index, word in enumerate(words) if word.lower() == options.entry_text.lower()]
                if same:
                    active = same[-1]
                else:
                    outer.prepend_text(options.entry_text)
            if not options.editable or (options.entry_text is not None and not STRICT):
                outer.set_active(active)
            entry = outer.get_child() if editable else outer
            if editable:
                self.combo = None
        else:
            entry = outer = Gtk.Entry(name='yad-entry-widget', text=options.entry_text or '', visibility=not options.hide_text)
            if options.completion:
                entry.set_completion(common.completion(options, words))
        self.entry = entry
        if self.combo:
            entry.connect('key-press-event', self.key_pressed)
        else:
            entry.connect('activate', lambda _: dialog.accept())
            if not options.numeric:
                for name, position in ((options.licon, Gtk.EntryIconPosition.PRIMARY), (options.ricon, Gtk.EntryIconPosition.SECONDARY)):
                    if name:
                        entry.set_icon_from_pixbuf(position, dialog.pixbuf(name))
                entry.connect('icon-press', self.icon_pressed)
        if options.entry_label is not None:
            label = Gtk.Label(name='yad-entry-label')
            dialog.set_text(label, options.entry_label, True)
            label.set_mnemonic_widget(entry)
            self.widget.pack_start(label, False, False, 1)
        self.widget.pack_start(outer, True, True, 1)

    def number_entry(self, words):
        low, high, step, digits = 0.0, 65535.0, 1.0, 0
        if words:
            numbers = [to_float(word) for word in words]
            low, high, step = (numbers + [high, step][len(numbers) - 1:])[:3] if len(numbers) < 3 else numbers[:3]
            digits = max(0, min(to_int(words[3]), 20)) if len(words) > 3 else 0
        if low >= high:
            warn('Maximum value must be greater than minimum value.')
            low, high = 0.0, 65535.0
        entry = Gtk.SpinButton.new_with_range(low, high, step or 1.0)
        entry.set_name('yad-entry-spin')
        entry.set_alignment(1.0)
        entry.set_digits(digits)
        value = to_float(self.options.entry_text or '0')
        if self.options.entry_text is not None and not low <= value <= high:
            warn('Initial value less than minimal.' if value < low else 'Initial value greater than maximum.')
        entry.set_value(value)
        return entry

    def focus(self):
        self.entry.grab_focus()
        return True

    def key_pressed(self, _, event):
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.dialog.accept()
            return True
        return False

    def icon_pressed(self, entry, position, _):
        action = self.options.licon_action if position == Gtk.EntryIconPosition.PRIMARY else self.options.ricon_action

        def show(code, output):
            if code == 0:
                entry.set_text(output.removesuffix('\n'))
                entry.set_position(-1)
        if action:
            self.dialog.spawn_args(['sh', '-c', action], show)
        else:
            entry.set_text('')

    def result(self):
        if self.options.numeric:
            return f'{self.entry.get_value():.{self.entry.get_digits()}f}\n'
        if self.combo:
            if self.options.num_output:
                return f'{self.combo.get_active() + 1}\n'
            return (self.combo.get_active_text() or '') + '\n'
        return self.entry.get_text() + '\n'
