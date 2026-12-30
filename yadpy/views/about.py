"""--about"""
from .. import VERSION, YAD_VERSION
from ..gtk import Gtk


def run():
    dialog = Gtk.AboutDialog(program_name='yad-py', version=VERSION, logo_icon_name='yad', license_type=Gtk.License.GPL_3_0,
                             comments=f'A drop-in replacement for yad {YAD_VERSION}, which was written by Victor Ananjevsky.\n'
                                      'Dialogs for shell scripts, which can share one window.')
    dialog.run()
    return 0
