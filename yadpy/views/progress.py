"""--progress and --multi-progress"""
from ..dialog import HORIZONTAL, VERTICAL, View, scrolled
from ..gtk import Gtk
from ..options import strcompress, to_int


def create(dialog):
    return ProgressView(dialog) if dialog.options.dialog == 'progress' else MultiProgressView(dialog)


class ProgressView(View):
    def __init__(self, dialog):
        super().__init__(dialog)
        options = self.options
        self.widget = Gtk.Box(orientation=VERTICAL)
        self.bar = Gtk.ProgressBar(name='yad-progress-widget', inverted=bool(options.rtl),
                                   fraction=max(0, min(options.percentage, 100)) / 100)
        (self.widget.pack_end if options.log_on_top else self.widget.pack_start)(self.bar, False, False, 0)
        if options.progress_text is not None:
            self.bar.set_text(options.progress_text)
        self.log = None
        if options.enable_log:
            self.log = Gtk.TextView(name='yad-text-widget', left_margin=5, right_margin=5, editable=False, cursor_visible=False)
            self.log.set_size_request(-1, options.log_height)
            window = scrolled(options, self.log)
            window.set_propagate_natural_height(True)
            expander = Gtk.Expander(label=options.enable_log, spacing=2, expanded=bool(options.log_expanded))
            expander.add(window)
            self.widget.pack_start(expander, True, True, 2)
        else:
            self.bar.set_show_text(True)
        self.pulse = 0
        dialog.read_input(self.read_lines, self.ended)

    def tick(self):
        if self.pulse:
            self.bar.pulse()
        return bool(self.pulse)

    def read_lines(self, lines):
        if self.options.pulsate and not self.pulse:
            self.pulse = self.dialog.timer(100, self.tick)
        for line in lines:
            if line[:1] == '#':
                text = strcompress(line[1:].strip())
                if self.log:
                    text_buffer = self.log.get_buffer()
                    text_buffer.insert(text_buffer.get_end_iter(), text + '\n', -1)
                    text_buffer.place_cursor(text_buffer.get_end_iter())
                    self.log.scroll_mark_onscreen(text_buffer.get_insert())
                else:
                    self.bar.set_text(text)
            elif line[:1].isdigit():
                percentage = to_int(line)
                self.bar.set_fraction(min(percentage, 100) / 100)
                if percentage >= 100 and self.options.auto_close and self.options.plug == -1:
                    self.dialog.accept()

    def ended(self, is_pipe):
        # with a regular file or /dev/null as input, yad does not notice the end
        self.pulse = 0
        if is_pipe:
            self.bar.set_fraction(1.0)
            if self.options.auto_close:
                self.dialog.accept()


class MultiProgressView(View):
    def __init__(self, dialog):
        super().__init__(dialog)
        options = self.options
        if not options.bars:
            return
        self.bars, self.pulsing = [], set()
        self.widget = Gtk.Grid(row_spacing=2, column_spacing=2)
        for index, (name, kind) in enumerate(options.bars):
            label = Gtk.Label(xalign=options.align)
            dialog.set_text(label, name)
            bar = Gtk.ProgressBar(name='yad-progress-widget', show_text=True, inverted=kind == 'rtl',
                                  orientation=VERTICAL if options.vertical else HORIZONTAL)
            if options.extra and index < len(options.extra) and options.extra[index][:1].isdigit():
                part = min(to_int(options.extra[index]), 100) / 100
                (bar.set_pulse_step if kind == 'pulse' else bar.set_fraction)(part)
            if options.vertical:
                bar.set_vexpand(True)
                self.widget.attach(label, index, 1, 1, 1)
                self.widget.attach(bar, index, 0, 1, 1)
            else:
                bar.set_hexpand(True)
                self.widget.attach(label, 0, index, 1, 1)
                self.widget.attach(bar, 1, index, 1, 1)
            self.bars.append(bar)
        dialog.read_input(self.read_lines)

    def read_lines(self, lines):
        for line in lines:
            number, colon, value = line.partition(':')
            index = to_int(number) - 1
            if not colon or not 0 <= index < len(self.bars):
                continue
            bar, kind = self.bars[index], self.options.bars[index][1]
            if value[:1] == '#':
                bar.set_text(strcompress(value[1:]))
            elif kind == 'pulse':
                bar.pulse()
            elif kind == 'perm':
                if value.startswith('start') and index not in self.pulsing:
                    self.pulsing.add(index)
                    self.dialog.timer(100, lambda index=index: index in self.pulsing and (self.bars[index].pulse() or True))
                elif value.startswith('stop'):
                    self.pulsing.discard(index)
            elif value[:1].isdigit():
                bar.set_fraction(min(to_int(value), 100) / 100)
                if self.options.auto_close and self.complete():
                    self.dialog.accept()

    def complete(self):
        watch = self.options.watch_bar
        if 0 < watch <= len(self.bars):
            return self.bars[watch - 1].get_fraction() == 1
        return all(bar.get_fraction() == 1 for bar, (_, kind) in zip(self.bars, self.options.bars) if kind != 'pulse')
