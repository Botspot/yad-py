"""Command line options. This module must stay free of GTK: pane clients use it, and they have to start instantly.

yad parses its options with GLib's GOption. parse() follows the same rules, including the unusual ones:
 - options are never abbreviated, but "--form-columns" works for "--columns" (group name as a prefix)
 - an option with an optional value takes the next word if that does not start with a dash
 - unknown options are skipped
"""
import os
import sys

# One entry per option: (name, kind, value name, help).
# kinds: b = switch, s = text, i = number, c = handled by a function below, o = like c but the value is optional
GROUPS = (
    ('general', 'General options', (
        ('title', 's', 'TITLE', 'Set the dialog title'),
        ('window-icon', 's', 'ICONPATH', 'Set the window icon'),
        ('width', 'i', 'WIDTH', 'Set the window width'),
        ('height', 'i', 'HEIGHT', 'Set the window height'),
        ('posx', 'i', 'NUMBER', 'Set the X position of a window'),
        ('posy', 'i', 'NUMBER', 'Set the Y position of a window'),
        ('geometry', 's', 'WxH+X+Y', 'Set the window geometry'),
        ('timeout', 'i', 'TIMEOUT', 'Set dialog timeout in seconds'),
        ('timeout-indicator', 's', 'POS', 'Show remaining time indicator (top, bottom, left, right)'),
        ('text', 's', 'TEXT', 'Set the dialog text'),
        ('text-align', 'c', 'TYPE', 'Set the dialog text alignment (left, center, right, fill)'),
        ('image', 's', 'IMAGE', 'Set the dialog image'),
        ('image-on-top', 'b', '', 'Show image above main widget'),
        ('icon-theme', 's', 'THEME', 'Use specified icon theme instead of default'),
        ('expander', 'o', '[TEXT]', 'Hide main widget with expander'),
        ('button', 'c', 'NAME:ID', 'Add dialog button (may be used multiple times)'),
        ('no-buttons', 'b', '', "Don't show buttons"),
        ('buttons-layout', 'c', 'TYPE', 'Set buttons layout type (spread, edge, start, end or center)'),
        ('no-markup', 'b', '', "Don't use pango markup language in dialog's text"),
        ('no-escape', 'b', '', "Don't close dialog if Escape was pressed"),
        ('escape-ok', 'b', '', 'Escape acts like OK button'),
        ('borders', 'i', 'NUMBER', 'Set window borders'),
        ('always-print-result', 'b', '', 'Always print result'),
        ('response', 'i', 'NUMBER', 'Set default return code'),
        ('selectable-labels', 'b', '', 'Dialog text can be selected'),
        ('sticky', 'b', '', 'Set window sticky'),
        ('fixed', 'b', '', 'Set window unresizable'),
        ('on-top', 'b', '', 'Place window on top'),
        ('center', 'b', '', 'Place window on center of screen'),
        ('mouse', 'b', '', 'Place window at the mouse position'),
        ('undecorated', 'b', '', 'Set window undecorated'),
        ('skip-taskbar', 'b', '', "Don't show window in taskbar"),
        ('maximized', 'b', '', 'Set window maximized'),
        ('fullscreen', 'b', '', 'Set window fullscreen'),
        ('no-focus', 'b', '', "Don't focus dialog window"),
        ('close-on-unfocus', 'b', '', 'Close window when it loses focus'),
        ('splash', 'b', '', 'Open window as a splashscreen'),
        ('plug', 'i', 'KEY', 'Show this dialog in a tab or pane of the --notebook or --paned dialog with this key'),
        ('tabnum', 'i', 'NUMBER', 'Tab number of this dialog'),
        ('kill-parent', 'o', '[SIGNAL]', 'Send SIGNAL to parent'),
        ('print-xid', 'o', '[FILENAME]', 'Print X Window Id to the file/stderr'),
    )),
    ('pane', 'Pane options (new in yad-py)', (
        ('add-pane', 'c', 'NAME[:SIDE[:SIZE]]', 'Reserve a pane beside this dialog. SIDE is right, left, top or bottom'),
        ('pane-text', 'c', 'TEXT', 'Text to show in the last added pane while it is empty'),
        ('pane-hide', 'b', '', 'Hide panes while they are empty'),
        ('pane', 's', 'NAME', 'Show this dialog in a pane of the host window'),
        ('close-pane', 's', 'NAME', 'Close the dialog in a pane, and exit'),
        ('host', 's', 'KEY', 'Name of the host window (default: $YAD_HOST)'),
    )),
    ('common', 'Common options', (
        ('date-format', 's', 'PATTERN', 'Set the format for the returned date'),
        ('float-precision', 'i', 'NUMBER', 'Set precision of floating numbers (default - 3)'),
        ('command', 's', 'CMD', 'Set command handler'),
        ('listen', 'b', '', 'Listen for data on stdin'),
        ('separator', 's', 'SEPARATOR', 'Set common separator character'),
        ('item-separator', 's', 'SEPARATOR', 'Set item separator character'),
        ('editable', 'b', '', 'Allow changes to text in some cases'),
        ('tail', 'b', '', 'Autoscroll to end of text'),
        ('quoted-output', 'b', '', 'Quote dialogs output'),
        ('num-output', 'b', '', 'Output number instead of text for combo-box'),
        ('fontname', 's', 'FONTNAME', 'Specify font name to use'),
        ('multiple', 'b', '', 'Allow multiple selection'),
        ('add-preview', 'b', '', 'Enable preview'),
        ('show-hidden', 'b', '', 'Show hidden files in file selection dialogs'),
        ('filename', 's', 'FILENAME', 'Set source filename'),
        ('vertical', 'b', '', 'Set vertical orientation'),
        ('key', 'i', 'KEY', 'Identifier of embedded dialogs'),
        ('complete', 'c', 'TYPE', 'Set extended completion for entries (any, all, or regex)'),
        ('iec-format', 'b', '', 'Use IEC (base 1024) units for size values'),
    )),
    ('calendar', 'Calendar options', (
        ('calendar', 'b', '', 'Display calendar dialog'),
        ('day', 'i', 'DAY', 'Set the calendar day'),
        ('month', 'i', 'MONTH', 'Set the calendar month'),
        ('year', 'i', 'YEAR', 'Set the calendar year'),
        ('details', 's', 'FILENAME', 'Set the filename with dates details'),
        ('show-weeks', 'b', '', 'Show week numbers at the left side of calendar'),
    )),
    ('color', 'Color selection options', (
        ('color', 'b', '', 'Display color selection dialog'),
        ('color-selection', 'b', '', 'Alias for --color'),
        ('init-color', 's', 'COLOR', 'Set initial color value'),
        ('gtk-palette', 'b', '', 'Show system palette in color dialog'),
        ('palette', 'o', '[FILENAME]', 'Set path to palette file. Default - /etc/X11/rgb.txt'),
        ('expand-palette', 'b', '', 'Expand user palette'),
        ('mode', 'c', 'MODE', 'Set output mode to MODE. Values are hex (default) or rgb'),
        ('extra', 'b', '', 'Use #rrrrggggbbbb format instead of #rrggbb'),
        ('alpha', 'b', '', 'Add opacity to output color value'),
    )),
    ('dnd', 'DND options', (
        ('dnd', 'b', '', 'Display drag-n-drop box'),
        ('tooltip', 'b', '', 'Use dialog text as tooltip'),
        ('exit-on-drop', 'i', 'NUMBER', 'Exit after NUMBER of drops'),
    )),
    ('entry', 'Text entry options', (
        ('entry', 'b', '', 'Display text entry or combo-box dialog'),
        ('entry-label', 's', 'TEXT', 'Set the entry label'),
        ('entry-text', 's', 'TEXT', 'Set the entry text'),
        ('hide-text', 'b', '', 'Hide the entry text'),
        ('completion', 'b', '', 'Use completion instead of combo-box'),
        ('numeric', 'b', '', 'Use spin button for text entry'),
        ('licon', 's', 'IMAGE', 'Set the left entry icon'),
        ('licon-action', 's', 'CMD', 'Set the left entry icon action'),
        ('ricon', 's', 'IMAGE', 'Set the right entry icon'),
        ('ricon-action', 's', 'CMD', 'Set the right entry icon action'),
    )),
    ('file', 'File selection options', (
        ('file', 'b', '', 'Display file selection dialog'),
        ('file-selection', 'b', '', 'Alias for --file'),
        ('directory', 'b', '', 'Activate directory-only selection'),
        ('save', 'b', '', 'Activate save mode'),
        ('confirm-overwrite', 'o', '[TEXT]', 'Confirm file selection if filename already exists'),
    )),
    ('font', 'Font selection options', (
        ('font', 'b', '', 'Display font selection dialog'),
        ('font-selection', 'b', '', 'Alias for --font'),
        ('preview', 's', 'TEXT', 'Set text string for preview'),
        ('separate-output', 'b', '', 'Separate output of font description'),
    )),
    ('form', 'Form options', (
        ('form', 'b', '', 'Display form dialog'),
        ('field', 'c', 'LABEL[:TYPE]', 'Add field to form (the types are listed in "man yad-py")'),
        ('align', 'c', 'TYPE', 'Set alignment of field labels (left, center or right)'),
        ('columns', 'i', 'NUMBER', 'Set number of columns in form'),
        ('scroll', 'b', '', 'Make form scrollable'),
        ('output-by-row', 'b', '', 'Order output fields by rows'),
        ('focus-field', 'i', 'NUMBER', 'Set focused field'),
        ('cycle-read', 'b', '', 'Cycled reading of stdin data'),
    )),
    ('icons', 'Icons box options', (
        ('icons', 'b', '', 'Display icons box dialog'),
        ('read-dir', 's', 'DIR', 'Read data from .desktop files in specified directory'),
        ('compact', 'b', '', 'Use compact (list) view'),
        ('generic', 'b', '', 'Use GenericName field instead of Name for icon label'),
        ('item-width', 'i', 'NUMBER', 'Set the width of dialog items'),
        ('term', 's', 'PATTERN', 'Use specified pattern for launch command in terminal (default: xterm -e %s)'),
        ('sort-by-name', 'b', '', 'Sort items by name instead of filename'),
        ('descend', 'b', '', 'Sort items in descending order'),
        ('single-click', 'b', '', 'Activate items by single click'),
        ('monitor', 'b', '', 'Watch for changes in directory'),
    )),
    ('list', 'List options', (
        ('list', 'b', '', 'Display list dialog'),
        ('column', 'c', 'COLUMN[:TYPE]', 'Set the column header (the types are listed in "man yad-py")'),
        ('checklist', 'b', '', 'Use checkboxes for first column'),
        ('radiolist', 'b', '', 'Use radioboxes for first column'),
        ('no-headers', 'b', '', "Don't show column headers"),
        ('no-click', 'b', '', 'Disable clickable column headers'),
        ('no-rules-hint', 'b', '', 'Disable rules hints'),
        ('grid-lines', 'c', 'TYPE', 'Set grid lines (hor[izontal], vert[ical] or both)'),
        ('print-all', 'b', '', 'Print all data from list'),
        ('editable-cols', 's', 'LIST', 'Set the list of editable columns'),
        ('wrap-width', 'i', 'NUMBER', 'Set the width of a column for start wrapping text'),
        ('wrap-cols', 's', 'LIST', 'Set the list of wrapped columns'),
        ('ellipsize', 'c', 'TYPE', 'Set ellipsize mode for text columns (none, start, middle or end)'),
        ('ellipsize-cols', 's', 'LIST', 'Set the list of ellipsized columns'),
        ('print-column', 'i', 'NUMBER', 'Print a specific column. By default or if 0 is specified will be printed all columns'),
        ('hide-column', 'i', 'NUMBER', 'Hide a specific column'),
        ('expand-column', 'i', 'NUMBER', 'Set the column expandable by default. 0 sets all columns expandable'),
        ('search-column', 'i', 'NUMBER', 'Set the quick search column. Default is first column'),
        ('tooltip-column', 'i', 'NUMBER', 'Set the tooltip column'),
        ('sep-column', 'i', 'NUMBER', 'Set the row separator column'),
        ('sep-value', 's', 'TEXT', 'Set the row separator value'),
        ('limit', 'i', 'NUMBER', 'Set the limit of rows in list'),
        ('dclick-action', 's', 'CMD', 'Set double-click action'),
        ('select-action', 's', 'CMD', 'Set select action'),
        ('add-action', 's', 'CMD', 'Set add action'),
        ('regex-search', 'b', '', 'Use regex in search'),
        ('no-selection', 'b', '', 'Disable selection'),
        ('add-on-top', 'b', '', 'Add new records on the top of a list'),
    )),
    ('multi-progress', 'Multi progress bars options', (
        ('multi-progress', 'b', '', 'Display multi progress bars dialog'),
        ('bar', 'c', 'LABEL[:TYPE]', 'Add the progress bar (norm, rtl, pulse or perm)'),
        ('watch-bar', 'i', 'NUMBER', 'Watch for specific bar for auto close'),
    )),
    ('notebook', 'Notebook options', (
        ('notebook', 'b', '', 'Display notebook dialog'),
        ('tab', 'c', 'LABEL', 'Add a tab to notebook'),
        ('tab-pos', 'c', 'TYPE', 'Set position of a notebook tabs (top, bottom, left or right)'),
        ('tab-borders', 'i', 'NUMBER', 'Set tab borders'),
        ('active-tab', 'i', 'NUMBER', 'Set active tab'),
    )),
    ('notification', 'Notification icon options', (
        ('notification', 'b', '', 'Display notification'),
        ('menu', 's', 'STRING', 'Set initial popup menu'),
        ('no-middle', 'b', '', 'Disable exit on middle click'),
        ('hidden', 'b', '', "Doesn't show icon at startup"),
        ('icon-size', 'i', 'SIZE', 'Set icon size for fully specified icons (default - 16)'),
    )),
    ('paned', 'Paned dialog options', (
        ('paned', 'b', '', 'Display paned dialog'),
        ('orient', 'c', 'TYPE', 'Set orientation (hor[izontal] or vert[ical])'),
        ('splitter', 'i', 'POS', 'Set initial splitter position'),
    )),
    ('picture', 'Picture dialog options', (
        ('picture', 'b', '', 'Display picture dialog'),
        ('size', 'c', 'TYPE', 'Set initial size (fit or orig)'),
        ('inc', 'i', 'NUMBER', 'Set increment for picture scaling (default - 5)'),
    )),
    ('print', 'Print dialog options', (
        ('print', 'b', '', 'Display printing dialog'),
        ('type', 'c', 'TYPE', 'Set source type (text, image or raw)'),
        ('headers', 'b', '', 'Add headers to page'),
    )),
    ('progress', 'Progress options', (
        ('progress', 'b', '', 'Display progress indication dialog'),
        ('progress-text', 's', 'TEXT', 'Set progress text'),
        ('percentage', 'i', 'PERCENTAGE', 'Set initial percentage'),
        ('pulsate', 'b', '', 'Pulsate progress bar'),
        ('auto-close', 'b', '', 'Dismiss the dialog when 100% has been reached'),
        ('auto-kill', 'b', '', 'Kill parent process if cancel button is pressed'),
        ('rtl', 'b', '', 'Right-To-Left progress bar direction'),
        ('enable-log', 'o', '[TEXT]', 'Show log window'),
        ('log-expanded', 'b', '', 'Expand log window'),
        ('log-on-top', 'b', '', 'Place log window above progress bar'),
        ('log-height', 'i', 'NUMBER', 'Height of log window'),
    )),
    ('scale', 'Scale options', (
        ('scale', 'b', '', 'Display scale dialog'),
        ('value', 'i', 'VALUE', 'Set initial value'),
        ('min-value', 'i', 'VALUE', 'Set minimum value'),
        ('max-value', 'i', 'VALUE', 'Set maximum value'),
        ('step', 'i', 'VALUE', 'Set step size'),
        ('page', 'i', 'VALUE', 'Set paging size'),
        ('print-partial', 'b', '', 'Print partial values'),
        ('hide-value', 'b', '', 'Hide value'),
        ('invert', 'b', '', 'Invert direction'),
        ('inc-buttons', 'b', '', 'Show +/- buttons in scale'),
        ('mark', 'c', 'NAME:VALUE', 'Add mark to scale (may be used multiple times)'),
    )),
    ('text', 'Text information options', (
        ('text-info', 'b', '', 'Display text information dialog'),
        ('fore', 's', 'COLOR', 'Use specified color for text'),
        ('back', 's', 'COLOR', 'Use specified color for background'),
        ('wrap', 'b', '', 'Enable text wrapping'),
        ('justify', 'c', 'TYPE', 'Set justification (left, right, center or fill)'),
        ('margins', 'i', 'SIZE', 'Set text margins'),
        ('show-cursor', 'b', '', 'Show cursor in read-only mode'),
        ('show-uri', 'b', '', 'Make URI clickable'),
        ('uri-color', 's', 'COLOR', 'Use specified color for links'),
    )),
    ('filter', 'File filter options', (
        ('file-filter', 'c', 'NAME | PATTERN1 PATTERN2 ...', 'Sets a filename filter'),
        ('mime-filter', 'c', 'NAME | MIME1 MIME2 ...', 'Sets a mime-type filter'),
        ('image-filter', 'o', '[NAME]', 'Add filter for images'),
    )),
    ('misc', 'Miscellaneous options', (
        ('about', 'b', '', 'Show about dialog'),
        ('version', 'b', '', 'Print version'),
        ('gtkrc', 's', 'FILENAME', 'Load additional GTK settings (CSS) from file'),
        ('hscroll-policy', 'c', 'TYPE', 'Set policy for horizontal scrollbars (auto, always, never)'),
        ('vscroll-policy', 'c', 'TYPE', 'Set policy for vertical scrollbars (auto, always, never)'),
        ('image-path', 'c', 'PATH', 'Add path for search icons by name'),
        ('rest', 's', 'FILENAME', 'Load extra arguments from file'),
    )),
    ('gtk', 'GTK+ Options', (
        ('class', 's', 'CLASS', 'Program class as used by the window manager'),
        ('name', 's', 'NAME', 'Program name as used by the window manager'),
        ('display', 's', 'DISPLAY', 'X display to use'),
        ('gtk-module', 's', 'MODULES', 'Ignored, use $GTK_MODULES'),
        ('g-fatal-warnings', 'b', '', 'Ignored, use $G_DEBUG'),
    )),
)

KINDS = {option[0]: option[1] for group in GROUPS for option in group[2]}
PREFIXED = {f'{group[0]}-{option[0]}': option[0] for group in GROUPS for option in group[2]}

# if several modes are given, the first one in this order is used
MODES = ('calendar', 'color', 'dnd', 'entry', 'file', 'font', 'form', 'icons', 'list', 'multi_progress', 'notebook',
         'notification', 'paned', 'picture', 'print', 'progress', 'scale', 'text_info', 'about', 'version')

DEFAULTS = dict(
    window_icon='yad', width=-1, height=-1, timeout=0, timeout_indicator='none', text_align='left', buttons=(),
    buttons_layout='end', borders=2, response=0, plug=-1, tabnum=0, kill_parent=0, float_precision=3, separator='|',
    item_separator='!', date_format='%x', key=-1, complete='simple', align=0.0, exit_on_drop=0, confirm_text='File exist. Overwrite?',
    fields=(), columns=1, focus_field=1, item_width=-1, term="xterm -e '%s'", column_list=(), print_column=0, hide_column=0,
    expand_column=-1, search_column=0, tooltip_column=0, sep_column=0, limit=0, wrap_width=0, ellipsize='none', bars=(), watch_bar=0,
    tabs=(), tab_pos='top', tab_borders=5, active_tab=1, icon_size=16, orient='vertical', splitter=-1, size='orig', inc=5,
    type='text', percentage=0, log_height=-1, min_value=0, max_value=100, step=1, page=-1, marks=(), justify='left', margins=0,
    hscroll_policy='auto', vscroll_policy='auto', image_paths=(), filters=(), panes=(), mode='hex')

SETTINGS = dict(show_remain=False, combo_always_editable=False, open_command="xdg-open '%s'", ignore_unknown_options=True)

FIELD_TYPES = ('H', 'RO', 'NUM', 'CHK', 'CB', 'CBE', 'CBL', 'CBEL', 'CE', 'FL', 'SFL', 'DIR', 'CDIR', 'FN', 'CLR', 'MFL', 'MDIR', 'DT', 'SCL',
               'BTN', 'FBTN', 'LBL', 'TXT')
COLUMN_TYPES = ('NUM', 'CHK', 'RD', 'FLT', 'IMG', 'HD', 'BAR', 'SZ', 'TEXT')

# exact imitation of every quirk in docs/QUIRKS.md, for comparing against the real yad
STRICT = os.environ.get('YAD_STRICT') == '1'


class OptionError(Exception):
    pass


def warn(message):
    print('yad:', message, file=sys.stderr)


def to_int(text):
    """Like strtoll(): use the digits at the start of the text, 0 if there are none."""
    try:
        return int(text)
    except ValueError:
        text = text.strip()
        end = 1 if text[:1] in ('-', '+') else 0
        while text[end:end + 1] in tuple('0123456789'):
            end += 1
        return int(text[:end]) if text[:end].strip('+-') else 0


def to_float(text):
    try:
        return float(text)
    except ValueError:
        end = len(text)
        while end:
            end -= 1
            try:
                return float(text[:end])
            except ValueError:
                pass
        return 0.0


def strcompress(text):
    """Replace backslash sequences, like GLib's g_strcompress()."""
    if '\\' not in text:
        return text
    out = bytearray()
    data = text.encode('utf-8', 'surrogateescape')
    pos, length = 0, len(data)
    while pos < length:
        char = data[pos]
        pos += 1
        if char != 92:
            out.append(char)
            continue
        if pos == length:
            if not STRICT:
                out.append(92)
            break
        char = data[pos]
        pos += 1
        if 48 <= char <= 55:
            number = char - 48
            for _ in range(2):
                if pos < length and 48 <= data[pos] <= 55:
                    number = number * 8 + data[pos] - 48
                    pos += 1
                else:
                    break
            out.append(number & 255)
        else:
            out.append({98: 8, 102: 12, 110: 10, 114: 13, 116: 9, 118: 11}.get(char, char))
    return out.decode('utf-8', 'surrogateescape')


def split_type(value):
    """Split "LABEL:TYPE" at the last colon without a backslash. The type is '' if there is none."""
    *name, kind = split_escaped(value, ':')
    return (':'.join(name), kind) if name and kind else (':'.join(name + [kind]), '')


def split_escaped(text, separators, limit=0):
    """Split at any of the separators, into at most limit parts. A separator after a backslash is part of the text.

    Other backslash sequences stay as they are, for strcompress().
    """
    if len(separators) == 1 and ('\\' not in text or STRICT):
        return text.split(separators[0], limit - 1)
    parts, pos = [''], 0
    while pos < len(text):
        escaped = text[pos] == '\\' and not STRICT
        found = next((item for item in separators if text.startswith(item, pos + escaped)), '')
        if found and escaped:
            parts[-1] += found
            pos += 1 + len(found)
        elif found and len(parts) != limit:
            parts.append('')
            pos += len(found)
        else:
            parts[-1] += text[pos:pos + 1 + escaped]
            pos += 1 + escaped
    return parts


class Options:
    """Every option is an attribute, with underscores instead of dashes. None or False if it was not given."""

    def __init__(self, env=os.environ):
        self.env = env
        self.settings = dict(SETTINGS)
        self.extra = None   # words that are not options
        self.modes = set()
        self.given = set()
        self.read_config()

    def __getattr__(self, name):  # only called for attributes that were not set
        if name.startswith('__'):
            raise AttributeError(name)
        return DEFAULTS.get(name)

    def read_config(self):
        folder = self.env.get('XDG_CONFIG_HOME') or self.env.get('HOME', '') + '/.config'
        try:
            with open(folder + '/yad.conf', encoding='utf-8', errors='replace') as file:
                lines = file.read().split('\n')
        except OSError:
            return
        for line in lines:
            key, equals, value = line.strip().partition('=')
            key, value = key.strip(), value.strip()
            if not equals or key.startswith('#'):
                continue
            if key in ('width', 'height', 'timeout'):
                setattr(self, key, to_int(value))
            elif key in ('timeout_indicator', 'date_format'):
                setattr(self, key, value)
            elif key == 'terminal':
                self.term = value
            elif key in SETTINGS:
                self.settings[key] = value.lower() in ('true', '1') if SETTINGS[key] in (True, False) else value

    def add(self, name, item):
        setattr(self, name, getattr(self, name) + (item,))

    def choose(self, name, value, allowed, what=None):
        """For options that only accept certain words. yad complains about others but keeps going."""
        if value.lower() in allowed:
            setattr(self, name, value.lower())
        else:
            warn(f'Unknown {what or name.replace("_", " ")}: {value}')

    def handle(self, name, value):
        """Options that need more than storing the value."""
        if name == 'button':
            label, action = split_type(value)
            if action[:1].isdigit() and action[0] in '0123456789':
                self.add('buttons', (label, to_int(action), None))
            else:
                self.add('buttons', (label, len(self.buttons) if not action else 0, action or None))
        elif name == 'field':
            label, kind = split_type(value)
            if kind.upper() in FIELD_TYPES:
                kind = kind.upper()
            else:
                if kind and not STRICT:
                    warn(f'Unknown field type: {kind} (write \\: for a colon in the label)')
                kind = ''
            self.add('fields', (label, kind))
        elif name == 'column':
            label, kind = split_type(value)
            special = label.lower()
            kind = special if special in ('@fore@', '@back@', '@font@') else kind.upper()
            self.add('column_list', [label, kind if kind in COLUMN_TYPES or kind[:1] == '@' else 'TEXT'])
        elif name == 'bar':
            label, kind = split_type(value)
            self.add('bars', (label, kind.lower()))
        elif name == 'mark':
            label, number = split_type(value)
            if number:
                self.add('marks', (label, to_int(number)))
            else:
                warn(f"Mark {label} doesn't have a value")
        elif name == 'tab':
            self.add('tabs', value)
        elif name in ('file-filter', 'mime-filter', 'image-filter'):
            self.add('filters', (name, value))
        elif name == 'image-path':
            self.add('image_paths', value)
        elif name in ('text-align', 'justify'):
            self.choose(name.replace('-', '_'), value, ('left', 'right', 'center', 'fill'), 'align type')
        elif name == 'align':
            sides = {'left': 0.0, 'center': 0.5, 'right': 1.0}
            if value.lower() in sides:
                self.align = sides[value.lower()]
            else:
                warn(f'Unknown align type: {value}')
        elif name == 'buttons-layout':
            self.choose('buttons_layout', value, ('spread', 'edge', 'start', 'end', 'center'), 'buttons layout type')
        elif name == 'tab-pos':
            self.choose('tab_pos', value, ('top', 'bottom', 'left', 'right'), 'tab position type')
        elif name in ('hscroll-policy', 'vscroll-policy'):
            self.choose(name.replace('-', '_'), value, ('auto', 'always', 'never'), 'scrollbar policy type')
        elif name == 'complete':
            self.choose('complete', value, ('any', 'all', 'regex'), 'completion type')
        elif name == 'mode':
            self.choose('mode', value, ('hex', 'rgb'), 'color mode')
        elif name == 'size':
            self.choose('size', value, ('fit', 'orig'), 'size type')
        elif name == 'type':
            self.choose('type', value, ('text', 'image', 'raw'), 'source type')
        elif name == 'ellipsize':
            self.choose('ellipsize', value, ('none', 'start', 'middle', 'end'), 'ellipsize type')
        elif name in ('orient', 'grid-lines'):
            lower = value.lower()
            if lower.startswith('hor'):
                value = 'horizontal'
            elif lower.startswith('vert'):
                value = 'vertical'
            elif not (name == 'grid-lines' and lower.startswith('both')):
                return warn(f'Unknown {name}: {value}')
            setattr(self, name.replace('-', '_'), value.lower())
        elif name == 'expander':
            self.expander = value or ''
        elif name == 'palette':
            self.palette = value or '/etc/X11/rgb.txt'
        elif name == 'confirm-overwrite':
            self.confirm_overwrite = True
            if value:
                self.confirm_text = value
        elif name == 'enable-log':
            self.enable_log = value or 'Progress log'
        elif name == 'print-xid':
            self.print_xid = value or '-'
        elif name == 'kill-parent':
            import signal
            text = (value or 'TERM').upper()
            number = to_int(text) or getattr(signal, 'SIG' + text.removeprefix('SIG'), 0)
            if 0 < number < 65:
                self.kill_parent = int(number)
            else:
                warn(f'Unknown signal: {value}')
        elif name == 'add-pane':
            parts = value.split(':')
            side = parts[1].lower() if len(parts) > 1 and parts[1] else 'right'
            if side not in ('right', 'left', 'top', 'bottom'):
                raise OptionError(f"--add-pane={value}: side must be right, left, top or bottom, not '{side}'")
            if not parts[0]:
                raise OptionError(f'--add-pane={value}: the pane needs a name')
            self.add('panes', [parts[0], side, to_int(parts[2]) if len(parts) > 2 else 0, ''])
        elif name == 'pane-text':
            if not self.panes:
                raise OptionError('--pane-text must come after --add-pane')
            self.panes[-1][3] = value

    def store(self, name, value):
        kind = KINDS[name]
        self.given.add(name)
        if kind == 'b':
            name = {'color-selection': 'color', 'file-selection': 'file', 'font-selection': 'font'}.get(name, name)
            attribute = name.replace('-', '_') if name != 'extra' else 'extra_digits'  # "extra" is for words that are not options
            if attribute in MODES:
                self.modes.add(attribute)
            else:
                setattr(self, attribute, True)
        elif kind == 's':
            setattr(self, name.replace('-', '_'), value)
        elif kind == 'i':
            try:
                number = int(value, 0) if value[:1] != '0' or not value.isdigit() else int(value, 8)
            except ValueError:
                raise OptionError(f"Cannot parse integer value '{value}' for --{name}") from None
            setattr(self, name.replace('-', '_'), number)
        else:
            self.handle(name, value)

    def parse(self, args):
        index, count = 0, len(args)
        while index < count:
            arg = args[index]
            index += 1
            if arg[:1] != '-' or arg == '-':
                self.extra = (self.extra or []) + [arg]
                continue
            if arg == '--':
                self.extra = (self.extra or []) + args[index:]
                break
            name, equals, value = arg[2:].partition('=')
            if arg[1] == '-' and name in ('help', 'help-all') or arg in ('-h', '-?') or arg[2:].startswith('help-'):
                print_help(name[5:] if arg[1] == '-' else '')
            name = name if name in KINDS else PREFIXED.get(name, name)
            kind = KINDS.get(name) if arg[1] == '-' else None
            if kind is None or (kind == 'b' and equals):
                if not self.settings['ignore_unknown_options']:
                    raise OptionError(f'Unknown option {arg}')
                warn(f'ignoring unknown option {arg}')
                continue
            if kind == 'b':
                value = None
            elif not equals:
                value = None
                if index < count and (kind != 'o' or args[index][:1] != '-'):
                    value = args[index]
                    index += 1
                elif kind != 'o':
                    raise OptionError(f'Missing argument for --{name}')
            self.store(name, value)

    def finish(self):
        """Work that is done once after all options are known."""
        self.dialog = next((mode for mode in MODES if mode in self.modes), 'message')
        self.separator = strcompress(self.separator)
        self.item_separator = strcompress(self.item_separator)
        return self


def parse(args, env=os.environ):
    options = Options(env)
    if env.get('YAD_OPTIONS'):
        import shlex
        try:
            options.parse(shlex.split(env['YAD_OPTIONS']))
        except (ValueError, OptionError) as error:
            warn(f'Unable to parse YAD_OPTIONS: {error}')
    options.parse(args)
    return options.finish()


def print_help(topic):
    lines = ['Usage:', '  yad [OPTION…] - Yet another dialoging program', '']
    if topic in ('', 'all'):
        lines += ['Help Options:', '  -h, --help                                     Show help options',
                  '  --help-all                                     Show all help options']
        lines += [f'  {"--help-" + group[0]:<46} Show {group[1][0].lower() + group[1][1:]}' for group in GROUPS] + ['']
    for name, title, options in GROUPS:
        if topic in ('all', name) or (topic == '' and name == 'pane'):
            lines.append(title)
            for option, kind, value, text in options:
                left = f'--{option}={value}' if value else f'--{option}'
                lines.append(f'  {left:<46} {text}')
            lines.append('')
    print('\n'.join(lines))
    sys.exit(0)
