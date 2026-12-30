"""Load GTK 3 in about two thirds of the time of "from gi.repository import Gtk".

PyGObject comes with "overrides": a lot of Python code that makes GTK nicer to use from Python, at the cost of startup time.
This program does without the ones for Gtk and Gdk. So calls work like the C documentation says, for example
Gtk.TreeSelection.get_selected() returns (ok, model, iter).
"""
import sys
import types

for folder in ('/usr/lib/python3/dist-packages', f'/usr/lib/python{sys.version_info[0]}.{sys.version_info[1]}/site-packages',
               f'/usr/lib64/python{sys.version_info[0]}.{sys.version_info[1]}/site-packages'):
    if folder not in sys.path:
        sys.path.append(folder)

if 'gi' not in sys.modules:
    # command line parsing that is not used here, but loads the optparse and gettext modules
    sys.modules['gi._option'] = types.ModuleType('gi._option')

try:
    import gi
except ImportError:
    sys.exit('yad-py needs the Python bindings of GTK 3. On Debian, Ubuntu and Raspberry Pi OS: sudo apt install python3-gi gir1.2-gtk-3.0')
from gi.module import get_introspection_module  # noqa: E402
from gi.repository import GLib, GObject  # noqa: E402,F401


def load(namespace, version):
    name = 'gi.repository.' + namespace
    if name not in sys.modules:
        gi.require_version(namespace, version)
        sys.modules[name] = get_introspection_module(namespace)
    return sys.modules[name]


Gio = load('Gio', '2.0')
GdkPixbuf = load('GdkPixbuf', '2.0')
Pango = load('Pango', '1.0')
Gdk = load('Gdk', '3.0')
Gtk = load('Gtk', '3.0')
