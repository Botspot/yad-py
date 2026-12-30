"""--dnd"""
from ..commands import insert
from ..dialog import View
from ..gtk import Gdk, GLib, Gtk
from ..options import STRICT


def create(dialog):
    return DropView(dialog)


class DropView(View):
    def accept_drops(self, widget):
        """Called with the whole dialog, because dropping something on the text or image should work too."""
        # boxes have no window of their own, which is needed for a tooltip on their empty parts
        self.drops = 0
        widget.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY | Gdk.DragAction.MOVE)
        widget.drag_dest_add_uri_targets()
        widget.drag_dest_add_text_targets()
        widget.connect('drag-data-received', self.received)
        if not STRICT:
            widget.set_size_request(50, 50)  # with --tooltip, yad leaves almost nothing to drop things on
        if self.options.tooltip and self.options.text is not None:
            self.dialog.set_tooltip(widget, self.options.text)

    def received(self, _, __, ___, ____, selection, *_____):
        items = selection.get_uris() or [selection.get_text()]
        command = self.options.command
        for item in filter(None, items):
            text = GLib.uri_unescape_string(item, None) or item
            if command:
                self.dialog.spawn(insert(command, GLib.shell_quote(text)) if '%s' in command else f'{command} {GLib.shell_quote(text)}')
            else:
                self.dialog.write(text + '\n')
        self.drops += 1
        if self.drops == self.options.exit_on_drop:
            self.dialog.accept()
