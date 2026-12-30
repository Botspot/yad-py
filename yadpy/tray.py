"""A tray icon for current desktops, which use D-Bus instead of X11: the StatusNotifierItem and com.canonical.dbusmenu interfaces.

It knows nothing about yad options. The owner has these attributes and methods:
  icon_data() -> (icon name, pixbuf or None)      tooltip -> (text, markup)
  menu_entries() -> [(label, icon name, pixbuf or None)], where a separator has an empty label
  activated(), middle_clicked(), menu_clicked(index)
"""
import os

from .gtk import Gio, GLib
from .options import warn

WATCHER = 'org.kde.StatusNotifierWatcher'
ITEM = 'org.kde.StatusNotifierItem'
MENU = 'com.canonical.dbusmenu'
ITEM_PATH, MENU_PATH = '/StatusNotifierItem', '/MenuBar'

XML = '''<node>
<interface name="org.kde.StatusNotifierItem">
  <property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/>
  <property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/>
  <property name="WindowId" type="i" access="read"/><property name="IconThemePath" type="s" access="read"/>
  <property name="IconName" type="s" access="read"/><property name="IconPixmap" type="a(iiay)" access="read"/>
  <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
  <property name="ItemIsMenu" type="b" access="read"/><property name="Menu" type="o" access="read"/>
  <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
  <signal name="NewTitle"/><signal name="NewIcon"/><signal name="NewToolTip"/><signal name="NewStatus"><arg type="s"/></signal>
</interface>
<interface name="com.canonical.dbusmenu">
  <property name="Version" type="u" access="read"/><property name="TextDirection" type="s" access="read"/>
  <property name="Status" type="s" access="read"/><property name="IconThemePath" type="as" access="read"/>
  <method name="GetLayout">
    <arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
    <arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/>
  </method>
  <method name="GetGroupProperties">
    <arg type="ai" direction="in"/><arg type="as" direction="in"/><arg type="a(ia{sv})" direction="out"/>
  </method>
  <method name="GetProperty"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/></method>
  <method name="Event">
    <arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="u" direction="in"/>
  </method>
  <method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/></method>
  <method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
  <method name="AboutToShowGroup"><arg type="ai" direction="in"/><arg type="ai" direction="out"/><arg type="ai" direction="out"/></method>
  <signal name="ItemsPropertiesUpdated"><arg type="a(ia{sv})"/><arg type="a(ias)"/></signal>
  <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
</interface>
</node>'''


def pixmap(pixbuf):
    """The format of icons without a name: width, height, and 4 bytes for each pixel in the order ARGB."""
    if pixbuf is None:
        return []
    if not pixbuf.get_has_alpha():
        pixbuf = pixbuf.add_alpha(False, 0, 0, 0)
    width, height, stride = pixbuf.get_width(), pixbuf.get_height(), pixbuf.get_rowstride()
    source = pixbuf.read_pixel_bytes().get_data()
    source = b''.join(source[row * stride:row * stride + width * 4] for row in range(height))
    pixels = bytearray(len(source))
    pixels[0::4], pixels[1::4], pixels[2::4], pixels[3::4] = source[3::4], source[0::4], source[1::4], source[2::4]
    return [(width, height, bytes(pixels))]


class Tray:
    """on_change(available) is called when a desktop panel with a tray appears or disappears, and once at the start."""

    def __init__(self, owner, on_change):
        self.owner, self.on_change = owner, on_change
        self.bus = None
        self.name = f'{ITEM}-{os.getpid()}-1'
        self.owned = 0  # the number of our bus name, while the icon is visible
        self.visible = False
        self.available = False
        self.revision = 1
        self.has_menu = False
        Gio.bus_watch_name(Gio.BusType.SESSION, WATCHER, Gio.BusNameWatcherFlags.NONE, self.appeared, self.vanished)

    # --- the panel ---

    def appeared(self, bus, *_):
        if self.bus is None:
            self.bus = bus
            for interface, path in zip(Gio.DBusNodeInfo.new_for_xml(XML).interfaces, (ITEM_PATH, MENU_PATH)):
                bus.register_object(path, interface, self.called, self.get_property, None)
        self.available = True
        self.on_change(True)
        self.show(self.visible)

    def vanished(self, *_):
        self.available = False
        self.on_change(False)

    def show(self, visible):
        """The icon exists as long as its bus name does. Panels do not agree on what to do with "passive" icons."""
        self.visible = visible
        if not self.bus:
            return
        if not visible and self.owned:
            Gio.bus_unown_name(self.owned)
            self.owned = 0
        elif visible and not self.owned:
            self.owned = Gio.bus_own_name_on_connection(self.bus, self.name, Gio.BusNameOwnerFlags.NONE, lambda *_: self.register(), None)
        elif visible:
            self.register()  # the panel was restarted

    def register(self):
        def done(bus, result):
            try:
                bus.call_finish(result)
            except GLib.GError as error:
                warn(f'the system tray does not accept the icon: {error.message}')
        if self.available:
            self.bus.call(WATCHER, '/StatusNotifierWatcher', WATCHER, 'RegisterStatusNotifierItem', GLib.Variant('(s)', (self.name,)),
                          None, Gio.DBusCallFlags.NONE, -1, None, done)

    # --- changes ---

    def signal(self, path, interface, name, value=None):
        if self.bus:
            self.bus.emit_signal(None, path, interface, name, value)

    def icon_changed(self):
        self.signal(ITEM_PATH, ITEM, 'NewIcon')

    def tooltip_changed(self):
        self.signal(ITEM_PATH, ITEM, 'NewTitle')
        self.signal(ITEM_PATH, ITEM, 'NewToolTip')

    def menu_changed(self):
        self.revision += 1
        self.signal(MENU_PATH, MENU, 'LayoutUpdated', GLib.Variant('(ui)', (self.revision, 0)))

    # --- requests from the panel ---

    def get_property(self, _bus, _sender, _path, interface, name):
        if interface == MENU:
            return {'Version': GLib.Variant('u', 3), 'TextDirection': GLib.Variant('s', 'ltr'), 'Status': GLib.Variant('s', 'normal'),
                    'IconThemePath': GLib.Variant('as', [])}[name]
        if name in ('IconName', 'IconPixmap'):
            icon, pixbuf = self.owner.icon_data()
            return GLib.Variant('s', icon) if name == 'IconName' else GLib.Variant('a(iiay)', pixmap(pixbuf))
        if name == 'ToolTip':  # the description may contain markup, but the title may not
            return GLib.Variant('(sa(iiay)ss)', ('', [], '', self.owner.tooltip[1]))
        return {
            'Category': GLib.Variant('s', 'ApplicationStatus'), 'Id': GLib.Variant('s', 'yad'), 'WindowId': GLib.Variant('i', 0),
            'Title': GLib.Variant('s', self.owner.tooltip[0]), 'Status': GLib.Variant('s', 'Active'),
            'IconThemePath': GLib.Variant('s', ''), 'ItemIsMenu': GLib.Variant('b', False),
            'Menu': GLib.Variant('o', MENU_PATH if self.has_menu else '/NO_DBUSMENU'),
        }[name]

    def called(self, _bus, _sender, _path, interface, method, parameters, invocation):
        args = parameters.unpack()
        result, action = None, None
        if interface == ITEM:
            action = {'Activate': self.owner.activated, 'SecondaryActivate': self.owner.middle_clicked}.get(method)
        elif method == 'GetLayout':
            result = GLib.Variant('(u(ia{sv}av))', (self.revision, self.layout(args[0], args[1])))
        elif method == 'GetGroupProperties':
            items = self.items()
            result = GLib.Variant('(a(ia{sv}))', ([(number, items[number]) for number in args[0] or items if number in items],))
        elif method == 'GetProperty':
            result = GLib.Variant('(v)', (self.items().get(args[0], {}).get(args[1], GLib.Variant('s', '')),))
        elif method == 'AboutToShow':
            result = GLib.Variant('(b)', (False,))
        elif method == 'AboutToShowGroup':
            result = GLib.Variant('(aiai)', ([], []))
        else:
            events = [args] if method == 'Event' else args[0]
            clicked = [event[0] for event in events if event[1] == 'clicked' and event[0] > 0]
            if clicked:
                action = lambda: self.owner.menu_clicked(clicked[0] - 1)
            if method == 'EventGroup':
                result = GLib.Variant('(ai)', ([],))
        invocation.return_value(result)
        if action:  # not before the answer is on its way, because this may end the program
            self.bus.flush(None, lambda *_: action())

    def items(self):
        """The properties of all menu items. Item 0 is the menu, and the others are numbered from 1."""
        items = {0: {'children-display': GLib.Variant('s', 'submenu')}}
        for number, (label, icon, pixbuf) in enumerate(self.owner.menu_entries(), 1):
            if not label:
                items[number] = {'type': GLib.Variant('s', 'separator')}
                continue
            items[number] = {'label': GLib.Variant('s', label)}
            if icon:
                items[number]['icon-name'] = GLib.Variant('s', icon)
            elif pixbuf:
                items[number]['icon-data'] = GLib.Variant('ay', pixbuf.save_to_bufferv('png', [], [])[1])
        return items

    def layout(self, parent, depth):
        items = self.items()
        children = []
        if parent == 0 and depth != 0:
            children = [GLib.Variant('(ia{sv}av)', (number, items[number], [])) for number in items if number]
        return parent, items.get(parent, {}), children
