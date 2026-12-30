"""--notebook and --paned: dialogs that consist of other dialogs, which are started with --plug=KEY --tabnum=NUMBER.

yad uses X11 embedding and shared memory for this, and does not open until all plugs have started. Here they are panes.
"""
import sys

from ..dialog import CANCEL, HORIZONTAL, VERTICAL, View
from ..gtk import Gtk
from ..options import warn
from ..panes import Pane, Server


def create(dialog):
    return TabsView(dialog)


class TabsView(View):
    def __init__(self, dialog):
        super().__init__(dialog)
        options = self.options
        if dialog.window.dialog is not dialog:
            warn(f'--{options.dialog} cannot be used inside a pane')
            return
        if options.key == -1:
            warn(f'--{options.dialog} needs a --key')
            sys.exit(255)
        try:
            self.server = Server(dialog.window, f'plug-{options.key}')
        except (OSError, ValueError) as error:
            warn(str(error))
            sys.exit(255)
        if options.dialog == 'notebook':
            book = self.widget = Gtk.Notebook(name='yad-notebook-widget', border_width=5,
                                              tab_pos=getattr(Gtk.PositionType, options.tab_pos.upper()))
            for number, label in enumerate(options.tabs, 1):
                pane = self.server.panes[str(number)] = Pane(self.server, border=options.tab_borders)
                book.append_page(pane.content, dialog.button_content(label, 0))
            book.show_all()
            book.set_current_page(max(options.active_tab, 1) - 1)
        else:
            split = self.widget = Gtk.Paned(name='yad-paned-widget', orientation=VERTICAL if options.orient == 'vertical' else HORIZONTAL)
            first, second = (self.server.panes.setdefault(number, Pane(self.server)) for number in '12')
            split.pack1(first.content, False, True)
            split.pack2(second.content, True, True)
            if options.splitter >= 0:
                split.set_position(options.splitter)

    def children_exit(self, prints):
        if not self.widget:
            return
        for pane in self.server.panes.values():
            if pane.dialog:
                pane.dialog.close(pane.dialog.options.response if prints else CANCEL)
        self.server.close_socket()
