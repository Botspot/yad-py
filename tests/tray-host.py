#!/usr/bin/python3
"""A minimal system tray for tests, without a window. It prints what a panel would know about each tray icon, as JSON.

Commands on stdin: click, middle, menu NUMBER, show
"""
import json
import sys

from gi.repository import Gio, GLib

WATCHER, ITEM, MENU = 'org.kde.StatusNotifierWatcher', 'org.kde.StatusNotifierItem', 'com.canonical.dbusmenu'
XML = f'''<node><interface name="{WATCHER}">
<method name="RegisterStatusNotifierItem"><arg type="s" direction="in"/></method>
<property name="IsStatusNotifierHostRegistered" type="b" access="read"/></interface></node>'''
item = None


def call(path, interface, method, value=None):
    return bus.call_sync(item, path, interface, method, value, None, 0, 20000, None).unpack()


def show():
    data = call('/StatusNotifierItem', 'org.freedesktop.DBus.Properties', 'GetAll', GLib.Variant('(s)', (ITEM,)))[0]
    icons = [(width, height, list(pixels[:4])) for width, height, pixels in data['IconPixmap']]
    menu = []
    if data['Menu'] == '/MenuBar':
        menu = [child[1] for child in call('/MenuBar', MENU, 'GetLayout', GLib.Variant('(iias)', (0, -1, [])))[1][2]]
        menu = [entry.get('label', entry.get('type')) for entry in menu]
    print(json.dumps({'icon': data['IconName'], 'pixmap': icons, 'tooltip': data['ToolTip'][3], 'title': data['Title'], 'menu': menu}), flush=True)


def registered(_bus, _sender, _path, _interface, _method, parameters, invocation):
    global item
    item = parameters.unpack()[0]
    invocation.return_value(None)
    show()


def gone(*_):
    print('"gone"', flush=True)


def command(*_):
    words = sys.stdin.readline().split()
    if not words:
        loop.quit()
        return False
    if words[0] == 'show':
        show()
    elif words[0] == 'menu':
        call('/MenuBar', MENU, 'Event', GLib.Variant('(isvu)', (int(words[1]), 'clicked', GLib.Variant('i', 0), 0)))
    else:
        call('/StatusNotifierItem', ITEM, {'click': 'Activate', 'middle': 'SecondaryActivate'}[words[0]], GLib.Variant('(ii)', (0, 0)))
    return True


bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
bus.register_object('/StatusNotifierWatcher', Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], registered, lambda *_: GLib.Variant('b', True), None)
bus.signal_subscribe('org.freedesktop.DBus', 'org.freedesktop.DBus', 'NameOwnerChanged', '/org/freedesktop/DBus', None, 0,
                     lambda *args: args[5].unpack()[0] == item and not args[5].unpack()[2] and gone())
Gio.bus_own_name_on_connection(bus, WATCHER, 0, None, None)
GLib.io_add_watch(sys.stdin, GLib.IO_IN | GLib.IO_HUP, command)
loop = GLib.MainLoop()
loop.run()
