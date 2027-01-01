#!/usr/bin/python3
"""Test what yad-py does better than yad: panes, --notebook without X11, and the fixed quirks.

Usage: tests/features.py [text...]     only run tests whose name contains one of the texts

Runs on private X servers, like compare.py. Each test is a function that gets a Session.
"""
import concurrent.futures
import fcntl
import inspect
import json
import os
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
import zlib

from compare import CANCEL, NEW, OK, Display

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))


class Session:
    """Starts yad processes, and ends them after the test."""

    def __init__(self, display, folder):
        self.display, self.folder = display, folder
        self.env = dict(display.env, YAD_HOST=f'test-{os.getpid()}-{display.env["DISPLAY"][1:]}')
        self.processes = []

    def start(self, *args, data=None, **options):
        process = subprocess.Popen([NEW, *args], env=dict(self.env, **options.pop('env', {})), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True, **options)
        self.processes.append(process)
        if data is not None:
            process.stdin.write(data)
            process.stdin.flush()
        return process

    def window(self, process):
        """Wait for the window of a process."""
        def visible():
            ended = process.poll() is not None
            windows = self.display.xdotool('search', '--all', '--onlyvisible', '--pid', str(process.pid), '--class', '')
            assert windows or not ended, 'it ended without showing a window'
            return windows
        found = wait(visible)
        time.sleep(0.15)
        return found[0]

    def host(self, *args, **options):
        process = self.start('--text=host', '--width=200', '--height=200', '--add-pane=side:right:300', '--add-pane=low:bottom:100', *args, **options)
        self.window(process)
        return process

    def pane(self, *args, **options):
        """Start a dialog in the pane, and wait until it is there."""
        process = self.start('--pane=side', *args, **options)

        def connected():  # it handles SIGUSR1 (number 10) from the moment when it has found the host
            with open(f'/proc/{process.pid}/status', encoding='ascii') as file:
                handled = next((line for line in file if line.startswith('SigCgt')), 'x: 0')
            return process.poll() is not None or int(handled.split()[1], 16) & 1 << 9
        wait(connected)
        time.sleep(0.35)
        assert process.poll() is None or '--timeout=1' in args, (process.poll(), process.communicate())
        return process

    def key(self, window, *keys):
        self.display.xdotool('windowfocus', window)
        time.sleep(0.15)
        for key in keys:
            self.display.xdotool('key', key)
            time.sleep(0.05)


def wait(function, seconds=60):
    end = time.monotonic() + seconds
    while True:
        result = function()
        if result:
            return result
        assert time.monotonic() < end, 'waited too long'
        time.sleep(0.02)


def unread(process):
    """Returns how many bytes of its standard input the process has not read yet."""
    return int.from_bytes(fcntl.ioctl(process.stdin, termios.FIONREAD, bytes(4)), sys.byteorder)


def finish(process):
    """Returns the exit code and output, without waiting forever."""
    out, error = process.communicate(timeout=60)
    assert 'Traceback' not in error and 'CRITICAL' not in error and 'Warning' not in error, error
    return process.returncode, out


# --- panes ---

def test_pane_result(session):
    session.host()
    client = session.pane('--entry', '--entry-text=hello')
    client.send_signal(OK)
    assert finish(client) == (0, 'hello\n')


def test_pane_cancel(session):
    session.host()
    client = session.pane('--entry', '--entry-text=hello')
    client.send_signal(CANCEL)
    assert finish(client) == (1, '')


def test_pane_reads_stdin(session):
    session.host()
    client = session.pane('--list', '--column=a', '--print-all', data='1\n2\n')
    client.stdin.write('3\n')
    client.stdin.flush()
    time.sleep(0.2)
    client.send_signal(OK)
    assert finish(client) == (0, '1|\n2|\n3|\n')


def test_pane_timeout(session):
    session.host()
    assert finish(session.pane('--text=x', '--timeout=1'))[0] == 70


def test_pane_replaced(session):
    host = session.host()
    first = session.pane('--entry', '--entry-text=1')
    second = session.pane('--entry', '--entry-text=2')
    assert finish(first) == (252, '')
    second.send_signal(OK)
    assert finish(second) == (0, '2\n')
    assert host.poll() is None


def test_pane_client_killed(session):
    host = session.host()
    client = session.pane('--entry')
    client.kill()
    time.sleep(0.2)
    assert finish(session.start('--close-pane=side'))[0] == 0
    host.send_signal(OK)
    assert finish(host)[0] == 0


def test_pane_terminated_client(session):
    session.host()
    client = session.pane('--entry')
    client.terminate()
    assert client.wait(5) == -signal.SIGTERM


def test_pane_close(session):
    session.host()
    client = session.pane('--entry')
    assert finish(session.start('--close-pane=side'))[0] == 0
    assert finish(client)[0] == 252
    assert finish(session.start('--close-pane=nothing'))[0] == 1
    # many at once, because the window may answer before the other side is ready for it
    processes = [session.start('--close-pane=' + name) for name in ['side', 'nothing'] * 15]
    assert [finish(process)[0] for process in processes] == [0, 1] * 15


def test_host_closes(session):
    host = session.host()
    client = session.pane('--entry')
    host.send_signal(OK)
    assert finish(host)[0] == 0
    assert finish(client)[0] == 252


def test_host_killed(session):
    host = session.host()
    client = session.pane('--entry')
    host.kill()
    assert finish(client)[0] == 252
    session.host()  # the name can be used again


def test_two_panes(session):
    session.host()
    side = session.pane('--entry', '--entry-text=s')
    low = session.pane('--pane=low', '--entry', '--entry-text=l')
    for client, text in ((side, 's\n'), (low, 'l\n')):
        client.send_signal(OK)
        assert finish(client) == (0, text)


def test_pane_folder_and_environment(session):
    with open(session.folder + '/note', 'w', encoding='utf-8') as file:
        file.write('from a relative path')
    session.host()
    client = session.pane('--text-info', '--editable', '--filename=note', cwd=session.folder)
    client.send_signal(OK)
    assert finish(client) == (0, 'from a relative path')
    client = session.pane('--form', '--field=x:FBTN', "sh -c 'echo $PWD $NAME $YAD_PID; kill -USR1 $YAD_PID'", cwd=session.folder, env={'NAME': 'value'})
    session.key(session.window(session.processes[0]), 'space')
    code, out = finish(client)
    assert code == 0 and out.startswith(f'{session.folder} value {client.pid}\n'), out


def test_pane_escape(session):
    host = session.host()
    client = session.pane('--entry')
    window = session.window(host)
    session.key(window, 'Escape')  # the entry has the focus, so only the pane closes
    assert finish(client)[0] == 252
    assert host.poll() is None


def test_pane_does_not_steal_focus(session):
    host = session.start('--list', '--column=a', '--add-pane=side', '--select-action=echo', data='1\n2\n3\n')
    window = session.window(host)
    session.key(window, 'Home')
    client = session.pane('--text-info', data='x\n')
    session.key(window, 'Down', 'Return')
    assert finish(host)[1].split() == ["1", "2", '2|']
    assert finish(client)[0] == 252


def test_pane_from_action(session):
    """A command that a dialog starts finds the window by itself."""
    del session.env['YAD_HOST']
    host = session.start('--form', '--field=x:FBTN', '--add-pane=side', f'sh -c \'"{NEW}" --pane=side --entry --entry-text=inner --timeout=1; echo $?\'')
    session.key(session.window(host), 'space')
    time.sleep(2)
    host.send_signal(OK)
    assert finish(host) == (0, '70\n|\n')


def test_pane_without_host(session):
    """Falls back to a normal window."""
    del session.env['YAD_HOST']
    client = session.start('--pane=side', '--entry', '--entry-text=x')
    session.window(client)
    client.send_signal(OK)
    assert finish(client) == (0, 'x\n')


def test_pane_client_first(session):
    """A script can start both at the same time."""
    client = session.start('--pane=side', '--entry', '--entry-text=x')
    host = session.start('--text=host', '--add-pane=side')
    session.window(host)
    time.sleep(0.4)
    client.send_signal(OK)
    assert finish(client) == (0, 'x\n')


def test_pane_hidden(session):
    host = session.start('--text=host', '--width=200', '--height=100', '--add-pane=side:right:300', '--pane-hide')
    window = session.window(host)

    def width():
        return int(session.display.xdotool('getwindowgeometry', '--shell', window)[3].split('=')[1])
    assert width() == 200
    client = session.pane('--text=x')
    wait(lambda: width() > 450)
    client.send_signal(OK)
    finish(client)
    wait(lambda: width() < 250)


def test_two_instances(session):
    """The same script can run twice: a pane name only counts inside of its own window."""
    env = {key: value for key, value in session.env.items() if key != 'YAD_HOST'}
    script = f'{session.folder}/twice'
    with open(script, 'w', encoding='utf-8') as file:
        file.write(f'#!/bin/bash\nexec "{NEW}" --form --width=200 --field=x:FBTN --field=y:FBTN --add-pane=details:right:200 --no-buttons '
                   f'\'sh -c "{NEW} --pane=details --entry --entry-text=$NAME; echo $NAME closed"\' "env NAME=third {script}"\n')
    os.chmod(script, 0o755)

    def start(name):
        process = subprocess.Popen([script], env=dict(env, NAME=name), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True)
        session.processes.append(process)
        return process, session.window(process)

    def clients():  # the names of the dialogs that are open in a pane, with the window that each of them belongs to
        found = {}
        for pid in filter(str.isdigit, os.listdir('/proc')):
            try:
                with open(f'/proc/{pid}/cmdline', encoding='utf-8') as file:
                    words = file.read().split('\0')
                with open(f'/proc/{pid}/environ', encoding='utf-8') as file:
                    variables = dict(line.split('=', 1) for line in file.read().split('\0') if '=' in line)
            except OSError:
                continue
            if '--pane=details' in words and variables.get('DISPLAY') == env['DISPLAY'] and NEW in words:
                found[variables['NAME']] = variables['YAD_HOST']
        return found

    (first, first_window), (second, second_window) = start('first'), start('second')
    session.key(first_window, 'space')
    wait(lambda: 'first' in clients())
    session.key(second_window, 'space')
    wait(lambda: len(clients()) == 2)
    time.sleep(0.5)
    assert clients() == {'first': f'pid-{first.pid}', 'second': f'pid-{second.pid}'}, clients()

    # a third one, started by a button of the first
    before = session.display.xdotool('search', '--all', '--onlyvisible', '--class', '')
    session.display.xdotool('windowraise', first_window)  # the keyboard is in the pane now, so use the mouse
    session.display.xdotool('mousemove', '--window', first_window, '100', '60')
    time.sleep(0.2)
    session.display.xdotool('click', '1')
    third_window = wait(lambda: [window for window in session.display.xdotool('search', '--all', '--onlyvisible', '--class', '')
                                 if window not in before])[0]
    time.sleep(0.3)
    session.key(third_window, 'space')
    wait(lambda: 'third' in clients())
    time.sleep(0.5)
    hosts = clients()
    assert len(set(hosts.values())) == 3, hosts

    second.send_signal(CANCEL)
    assert finish(second) == (1, 'second closed\n'), 'closing a window only ends its own dialogs'
    time.sleep(0.3)
    assert set(clients()) == {'first', 'third'}, clients()
    session.display.xdotool('windowclose', third_window)


def test_man_page(_):
    """The manual page describes every option and type, and nothing that does not exist."""
    import re
    from yadpy.options import COLUMN_TYPES, FIELD_TYPES, KINDS
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), 'docs', 'yad-py.1'), encoding='utf-8') as file:
        page = file.read().replace('\\-', '-')
    heads = re.findall(r'^\.TP.*\n(.*)', page, re.MULTILINE)
    options = [name for head in heads for name in re.findall(r'--([a-z][a-z-]*)', head) if not name.startswith('help')]
    assert set(options) == set(KINDS), set(options) ^ set(KINDS)
    assert len(options) == len(set(options)), 'an option is described twice'
    for option, types in (('--field=', FIELD_TYPES), ('--column=', COLUMN_TYPES)):
        part = page[page.index('.BI ' + option):]
        described = re.findall(r'^\.TP.*\n\.B ([A-Z]+)$', part[:part.index('\n.RE')], re.MULTILINE)
        assert sorted(described) == sorted(types), set(described) ^ set(types)


def test_slow_select_action(session):
    """When moving through a list quickly, a slow command of an older row must not replace the details of the newest one."""
    del session.env['YAD_HOST']
    script, log = f'{session.folder}/details', f'{session.folder}/log'
    with open(script, 'w', encoding='utf-8') as file:
        file.write(f'[ "$1" = 2 ] && sleep 1.5\n[ "$1" = 4 ] && sleep 1 && "{NEW}" --close-pane=side\n'
                   f'[ "$1" = 4 ] || "{NEW}" --pane=side --entry --no-focus --entry-text="$1" --button=Again:4 --response=4\n'
                   f'echo "$1 $?" >> "{log}"\n'
                   f'[ "$1" = 3 ] && "{NEW}" --pane=side --text=again; echo "$1 $?" >> "{log}"\n')
    with open(log, 'w', encoding='utf-8'):
        pass  # on a busy computer, it would be read before the first command has written to it

    def results():
        with open(log, encoding='utf-8') as file:
            return file.read().split('\n')[:-1]
    host = session.start('--list', '--column=a', '--add-pane=side:right:300', f'--select-action=bash "{script}" %s', data='1\n2\n3\n4\n5\n')
    window = session.window(host)
    session.key(window, 'Home', 'Down', 'Down')
    wait(lambda: '2 252' in results())
    assert '3 252' not in results(), ('the newest one was replaced', results())
    # the pane cannot be emptied by an older command either
    session.key(window, 'Down', 'Down')
    wait(lambda: '4 0' in results())
    time.sleep(0.5)
    assert '3 252' in results() and '5 252' not in results(), results()
    host.send_signal(CANCEL)
    finish(host)
    wait(lambda: '5 252' in results())


def test_selection_continues(session):
    """The command of the newest row can open one dialog after the other."""
    del session.env['YAD_HOST']
    command = f'bash -c \'"{NEW}" --pane=side --entry --timeout=1; "{NEW}" --pane=side --entry --timeout=1; echo $?\''
    host = session.start('--list', '--column=a', '--add-pane=side:right:300', '--select-action=' + command, data='1\n2\n')
    session.key(session.window(host), 'Home')
    time.sleep(4)
    host.send_signal(CANCEL)
    assert finish(host) == (1, '70\n')


def test_pane_borders(session):
    """--borders does not move the buttons of a dialog in a pane away from the edge."""
    host = session.start('--text=host', '--width=200', '--height=200', '--no-buttons', '--add-pane=side:right:300')
    window = session.window(host)
    client = session.pane('--text=x', '--borders=40', '--button=OK:4')
    size = dict(line.split('=') for line in session.display.xdotool('getwindowgeometry', '--shell', window) if '=' in line)
    session.display.xdotool('mousemove', '--window', window, str(int(size['WIDTH']) - 15), str(int(size['HEIGHT']) - 15))
    session.display.xdotool('click', '1')
    assert finish(client)[0] == 4


def test_pane_size(session):
    """A pane gets the size that was asked for, in addition to the main dialog, also if that one has no --width."""
    args = '--list', '--column=Item', 'one', 'two'
    (width, height), _ = size_and_minimum(session, *args)
    (new_width, new_height), _ = size_and_minimum(session, *args, '--add-pane=a:right:400', '--add-pane=b:bottom:200')
    assert abs(new_width - width - 400) < 12 and abs(new_height - height - 200) < 12, (width, height, new_width, new_height)
    (new_width, _), _ = size_and_minimum(session, *args, '--width=300', '--add-pane=a:left:250')
    assert new_width == 555, new_width


def test_pane_large_output(session):
    text = 'line of text\n' * 20000
    session.host()
    client = session.pane('--text-info', '--editable', data=text)
    wait(lambda: not unread(client))
    time.sleep(0.4)
    client.send_signal(OK)
    assert finish(client) == (0, text)


# --- tabs ---

def test_notebook(session):
    key = str(1000 + int(session.display.env['DISPLAY'][1:]))
    first = session.start('--plug=' + key, '--tabnum=1', '--entry', '--entry-text=1')  # before the notebook, like most scripts do
    book = session.start('--notebook', '--key=' + key, '--tab=a', '--tab=b')
    second = session.start('--plug=' + key, '--tabnum=2', '--form', '--field=x', '2')
    session.window(book)
    time.sleep(0.6)
    book.send_signal(OK)
    assert finish(book) == (0, '') and finish(first) == (0, '1\n') and finish(second) == (0, '2|\n')


def test_paned_cancel(session):
    key = str(2000 + int(session.display.env['DISPLAY'][1:]))
    split = session.start('--paned', '--key=' + key, '--orient=hor')
    clients = [session.start('--plug=' + key, f'--tabnum={number}', '--entry') for number in (1, 2)]
    session.window(split)
    time.sleep(0.6)
    split.send_signal(CANCEL)
    assert [finish(process) for process in [split, *clients]] == [(1, '')] * 3


# --- fixed quirks ---

def test_markup(_):
    from yadpy.dialog import fix_markup
    for text, fixed in (('a & b', 'a &amp; b'), ('a &amp; b', 'a &amp; b'), ('<b>R&D</b>', '<b>R&amp;D</b>'), ('1 < 2', '1 &lt; 2'),
                        ('<b>x</b> <y@z>', '<b>x</b> &lt;y@z>'), ('&#38; &nbsp;', '&#38; &amp;nbsp;'), ('<b>open', '&lt;b>open')):
        assert fix_markup(text) == fixed, (text, fix_markup(text))
    link = '<a href="https://x.y/?a=1&amp;b=2">x</a>'
    assert fix_markup(link, True) == link
    assert fix_markup(link.replace('&amp;', '&'), True) == link, 'a plain & in the address of a link'


def test_links(_):
    from yadpy.views.text import URL, trim_url
    archive = 'https://web.archive.org/web/20240101/https://example.com/a?b=c:d,e~f+g@h#i'
    for text, urls in ((f'see {archive}.', [archive]), ('(https://a.b/c_(d))', ['https://a.b/c_(d)']), ('<https://a.b>', ['https://a.b']),
                       ('https://a.b, https://c.d!', ['https://a.b', 'https://c.d']), ('https://münchen.de/ä x', ['https://münchen.de/ä'])):
        assert [trim_url(match.group()) for match in URL.finditer(text)] == urls, text


def test_empty_cells(session):
    process = session.start('--list', '--column=a', '--column=b', '--column=c', '--select-action=printf "<%b>" %s', data='1\n\n3\n')
    session.key(session.window(process), 'Home', 'Return')
    assert finish(process) == (0, "<1><><3>1||3|\n")


def test_quotes_in_actions(session):
    process = session.start('--list', '--column=a', '--select-action=bash -c "printf \'<%b>\' %s"', '--no-buttons', '--timeout=4',
                            data='a "quoted" $HOME `id` \\ it\'s\n')
    session.key(session.window(process), 'Home')
    assert finish(process) == (70, '<a "quoted" $HOME `id` \\ it\'s>')


def test_percent_in_commands(session):
    process = session.start('--form', '--field=a:FBTN', '--field=b', "sh -c 'printf \"%%s\" %2; date -d @0 +_%Y_'", 'x "y" z')
    session.key(session.window(process), 'space')
    time.sleep(0.2)
    process.send_signal(OK)
    out = finish(process)[1]
    assert out.startswith('x') and ('_1970_' in out or '_1969_' in out), out


def test_escaped_separators(_):
    """A backslash before : or ! makes it a normal character."""
    from yadpy.options import split_escaped, split_type
    assert split_type('Note\\: be careful') == ('Note: be careful', '')
    assert split_type('A\\!B\\::CHK') == ('A\\!B:', 'CHK')
    assert split_type('Open:xdg-open https\\://x') == ('Open', 'xdg-open https://x')
    assert split_escaped('Stop\\!!icon!Really! Yes\\!', '!', 3) == ['Stop!', 'icon', 'Really! Yes!']
    assert split_escaped('C:\\\\!icon', '!', 3) == ['C:\\\\', 'icon']
    assert split_escaped('a\\nb!c', '!') == ['a\\nb', 'c']


def test_escaped_items(session):
    process = session.start('--form', '--field=Note\\: now:CB', '--field=b:CBE', '--field=c:CE', 'x!^Stop\\!!y', '^a\\!b!c', 'x!^d\\!')
    session.window(process)
    process.send_signal(OK)
    assert finish(process) == (0, 'Stop!|a!b|d!|\n')


def test_line_combos(session):
    """CBL and CBEL: one LABEL!ICON!TOOLTIP per line."""
    items = 'one!folder!First\n^two\\!!!Second\n\nthree\n'
    process = session.start('--form', '--field=a:CBL', '--field=b:CBEL', '--field=c:CBL', '--field=d:CBL', items, items, 'only!folder', '')
    session.window(process)
    process.send_signal(OK)
    assert finish(process) == (0, 'two!|two!|only||\n')
    process = session.start('--form', '--num-output', '--field=a:CBL', '--field=b:CBEL', data='x!folder\\n^y\\\\n\\nz\nk\\n^l!folder\n')
    session.window(process)
    time.sleep(0.3)
    process.send_signal(OK)
    assert finish(process) == (0, '2|l|\n')


def test_icon_size(session):
    """Image files are not scaled down, wherever a form shows them."""
    picture = os.path.join(session.folder, 'big.ppm')
    with open(picture, 'wb') as file:
        file.write(b'P6 64 64 255\n' + b'\xc0\x20\x20' * 64 * 64)
    for field, value in (('a:CBL', f'x!{picture}'), ('a:CBEL', f'x!{picture}'), (f'a!{picture}:CB', 'x'), (f'a!{picture}:BTN', 'true')):
        process = session.start('--form', '--no-buttons', '--borders=0', f'--field={field}', value)
        window = session.window(process)
        height = int(session.display.xdotool('getwindowgeometry', '--shell', window)[4].split('=')[1])
        assert height >= 64, (field, height)


def write_apng(path, plays=0, size=64):
    """Three frames: all red, green on the left half, and blue on the right half after the green was removed again."""
    from yadpy.animation import SIGNATURE, chunk

    def data(width, color):
        return zlib.compress((b'\0' + bytes(color) * width) * size)
    half = size // 2
    with open(path, 'wb') as file:
        file.write(SIGNATURE + chunk(b'IHDR', struct.pack('>2I5B', size, size, 8, 6, 0, 0, 0)) + chunk(b'acTL', struct.pack('>2I', 3, plays))
                   + chunk(b'fcTL', struct.pack('>5I2H2B', 0, size, size, 0, 0, 1, 5, 0, 0)) + chunk(b'IDAT', data(size, (255, 0, 0, 255)))
                   + chunk(b'fcTL', struct.pack('>5I2H2B', 1, half, size, 0, 0, 1, 5, 2, 1)) + chunk(b'fdAT', b'\0\0\0\2' + data(half, (0, 255, 0, 255)))
                   + chunk(b'fcTL', struct.pack('>5I2H2B', 3, half, size, half, 0, 1, 5, 0, 1)) + chunk(b'fdAT', b'\0\0\0\4' + data(half, (0, 0, 255, 128)))
                   + chunk(b'IEND', b''))
    return path


def test_apng_frames(session):
    from yadpy.animation import load
    animation = load(write_apng(f'{session.folder}/a.png', plays=2))
    red, colors = (255, 0, 0, 255), []
    while animation.due is not None:
        pixels, stride = animation.pixbuf.get_pixels(), animation.pixbuf.get_rowstride()
        colors.append((tuple(pixels[stride:stride + 4]), tuple(pixels[stride + 63 * 4:stride + 64 * 4])))
        animation.advance()
    assert colors[2][1][0] in (126, 127, 128) and colors[2][1][2] in (127, 128, 129), colors
    assert colors == [(red, red), ((0, 255, 0, 255), red), (red, colors[2][1])] * 2, colors
    with open(f'{session.folder}/a.png', 'rb') as file:
        data = file.read()
    for end in range(0, len(data), 7):  # a broken file must not raise anything
        with open(f'{session.folder}/broken.png', 'wb') as file:
            file.write(data[:end])
        load(f'{session.folder}/broken.png')
    assert load('/usr/share/pixmaps/debian-logo.png') is None and load(session.folder) is None and load('folder') is None


def test_animations(session):
    """APNG pictures move wherever a single picture is shown, and end when they should."""
    file, once = write_apng(f'{session.folder}/a.png'), write_apng(f'{session.folder}/once.png', plays=1)

    def pictures(*args):
        process = session.start(*args)
        window = session.window(process)
        found = set()
        for _ in range(12):
            found.add(picture(session, window))
            time.sleep(0.1)
        last = picture(session, window)
        time.sleep(0.3)
        ended = last == picture(session, window)
        process.send_signal(CANCEL)
        assert finish(process)[0] == 1
        return len(found), ended
    for args in (('--picture', '--filename=' + file), ('--picture', '--size=fit', '--width=50', '--filename=' + file), ('--image=' + file,),
                 (f'--button=a!{file}',), ('--form', f'--field=a!{file}:CB', 'x'), ('--form', f'--field=a!{file}:LBL', ''),
                 ('--form', '--field=a:CBEL', f'x!{file}'), ('--form', '--field=a:CBL', f'x!{file}'),
                 ('--list', '--column=a:IMG', '--column=b', file, 'x', 'folder', 'y')):
        count, _ = pictures(*args)
        assert count >= 2, (args, count)
    assert pictures('--image=' + once)[1], 'it should only be played once'


def test_animated_rows(session):
    """An animation in a list continues while the list is rewritten, and only uses the CPU while it is visible."""
    file = write_apng(f'{session.folder}/a.png')

    def changes(window):
        found = set()
        for _ in range(8):
            found.add(picture(session, window))
            time.sleep(0.1)
        return len(found) - 1
    process = session.start('--list', '--height=300', '--column=a:IMG', '--column=b', data=f'{file}\nwait\n')
    window = session.window(process)
    for number in range(3):
        process.stdin.write(f'\f\n{file}\nwait {number}\nfolder\ndone\n')
        process.stdin.flush()
        wait(lambda: not unread(process))
        time.sleep(0.4)
        assert changes(window), 'it does not move'
    process.stdin.write('\f\nfolder\ndone\n' + 'folder\nx\n' * 50 + f'{file}\nlast\n')
    process.stdin.flush()
    wait(lambda: not unread(process))
    time.sleep(1)
    assert not changes(window), 'the animation should be outside of the visible part'
    session.key(window, 'End')
    time.sleep(0.5)
    assert changes(window), 'it does not move after scrolling to it'
    process.send_signal(CANCEL)
    assert finish(process)[0] == 1

    for option in ((), ('--compact',)):
        process = session.start('--icons', '--listen', *option, data=f'a\nb\n{file}\ntrue\nfalse\n')
        window = session.window(process)
        time.sleep(0.3)
        assert changes(window), ('--icons', option)
        process.send_signal(CANCEL)
        assert finish(process)[0] == 1


def test_picture_menu(session):
    process = session.start('--picture', '--filename=/usr/share/pixmaps/debian-logo.png', '--width=300', '--height=300')
    window = session.window(process)

    def windows():
        return session.display.xdotool('search', '--all', '--onlyvisible', '--pid', str(process.pid), '--class', '')
    count = len(windows())
    session.display.xdotool('mousemove', '--window', window, '150', '100', 'click', '3')
    wait(lambda: len(windows()) > count, 15)


def test_file_location(session):
    """Enter in the location entry (Ctrl+L) opens the typed folder, and accepts a file or the folder that is already open."""
    folder = session.folder + '/sub'
    os.mkdir(folder)
    with open(folder + '/one.txt', 'w', encoding='ascii'):
        pass

    def enter(window, text):
        session.key(window, 'ctrl+a')
        session.display.xdotool('type', '--delay', '20', text)
        time.sleep(0.5)  # GTK may still add the rest of the name
        session.key(window, 'Delete', 'Return')
        time.sleep(0.5)

    for options, last, result in ((['--directory'], folder, folder), ([], 'one.txt', folder + '/one.txt'),
                                  (['--save'], 'new.txt', folder + '/new.txt')):
        process = session.start('--file', *options, '--width=600', '--height=400', cwd='/usr')
        window = session.window(process)
        session.key(window, 'ctrl+l')
        if '--save' not in options:
            enter(window, '/usr/missing')
        enter(window, folder + '/')
        assert process.poll() is None, (options, process.communicate())
        enter(window, last)
        assert finish(process) == (0, result + '\n'), options


def test_newline_separator(session):
    """With --item-separator='\\n', labels can still have several lines, and CBL items can have icons."""
    process = session.start('--form', '--item-separator=\\n', '--field=One\nTwo!folder!tip:CBL', '--field=b:CB', '--field=c:MFL',
                            'x!folder!tip\n^y!folder', 'Wow!\n^Stop!', '/a!b\n/c')
    session.window(process)
    process.send_signal(OK)
    assert finish(process) == (0, 'y|Stop!|/a!b\n/c|\n')

    def height(label):
        process = session.start('--form', '--item-separator=\\n', f'--field={label}:LBL', '')
        window = session.window(process)
        return int(session.display.xdotool('getwindowgeometry', '--shell', window)[4].split('=')[1])
    assert height('One\nTwo\nThree') > height('One') + 20, 'lines are missing'


def test_line_combo_keyboard(session):
    process = session.start('--form', '--field=a:CBL', '--field=b:FBTN', 'one!folder\ntwo\nthree',
                            "@printf '1:four\\\\n^%%s now!folder!tip\\n' %1")
    window = session.window(process)
    session.key(window, 'space')
    time.sleep(0.4)
    session.display.xdotool('key', 'Down')
    time.sleep(0.1)
    session.display.xdotool('key', 'Return')
    time.sleep(0.4)
    session.key(window, 'Tab', 'space')
    time.sleep(0.6)
    process.send_signal(OK)
    assert finish(process) == (0, 'two now||\n')  # the button has replaced the list, and selected what was chosen


def test_field_labels(session):
    """Every type of field takes LABEL!ICON!TOOLTIP, and the icon makes no difference for the result."""
    from yadpy.options import FIELD_TYPES
    kinds = ('', *FIELD_TYPES)
    results = []
    for extra in ('', '!folder!A <b>tip</b> & more'):
        process = session.start('--form', '--columns=2', '--align=right', *(f'--field=Name{extra}:{kind}' for kind in kinds),
                                *('@disabled@' if kind == 'RO' else '' for kind in kinds))
        session.window(process)
        process.send_signal(OK)
        results.append(finish(process))
    assert results[0][0] == 0 and results[0] == results[1], results


def test_label_field_changes(session):
    """The value of a LBL field replaces its text, icon and tooltip."""
    process = session.start('--form', '--no-buttons', '--field=x:LBL', data='')
    window = session.window(process)
    plain = picture(session, window)
    process.stdin.write('x!folder!tip\n')
    process.stdin.flush()
    time.sleep(0.4)
    assert picture(session, window) != plain, 'the icon is missing'


def test_button_tooltip_area(session):
    """The tooltip belongs to the whole button. In yad, it only appears above the text and icon."""
    process = session.start('--form', '--width=300', '--field=x!!tip:FBTN', '--field=x!!tip:BTN', '--button=x!!tip:0', '', '')
    window = session.window(process)
    height = int(session.display.xdotool('getwindowgeometry', '--shell', window)[4].split('=')[1])

    def windows():
        return len(session.display.xdotool('search', '--all', '--onlyvisible', '--pid', str(process.pid), '--class', ''))
    for name, x, y in (('FBTN', 12, 18), ('BTN', 12, 55), ('--button', 290, height - 12)):
        session.display.xdotool('mousemove', '--window', window, '150', str(height + 60))  # outside
        wait(lambda: windows() == 1, 5)
        session.display.xdotool('mousemove', '--window', window, str(x), str(y))
        time.sleep(0.1)
        session.display.xdotool('mousemove', '--window', window, str(x + 1), str(y))
        try:
            wait(lambda: windows() == 2, 5)
        except AssertionError:
            raise AssertionError(f'no tooltip at the edge of {name}') from None


def test_slow_button_keeps_window_alive(session):
    """The original freezes until the command is done, so that Wayland compositors want to kill it."""
    process = session.start('--form', '--field=a:FBTN', '--field=b', '@sh -c "sleep 12; echo 2:done"', 'x')
    session.key(session.window(process), 'space')
    time.sleep(0.5)
    process.send_signal(OK)
    start = time.monotonic()
    process.wait(60)
    assert process.returncode == 0 and time.monotonic() - start < 8
    assert process.stdout.readline() == '|x|\n'


def test_clicks_during_slow_button(session):
    """yad saves up all clicks while it is frozen, and then acts on them. They have to be discarded, also those on other buttons."""
    log = f'{session.folder}/clicks-{time.monotonic()}'
    process = session.start('--form', '--no-buttons', '--width=300', '--field=a:FBTN', '--field=b:FBTN',
                            f'@sh -c "echo a >>{log}; sleep 4; echo done >>{log}"', f'@sh -c "echo b >>{log}"')
    window = session.window(process)
    height = int(session.display.xdotool('getwindowgeometry', '--shell', window)[4].split('=')[1])

    def click(button, times=1):
        session.display.xdotool('mousemove', '--window', window, '150', str(height * (1 + 2 * button) // 4))
        time.sleep(0.15)
        session.display.xdotool('click', '--repeat', str(times), '--delay', '60', '1')

    def clicks():
        if not os.path.exists(log):
            return []
        with open(log, encoding='ascii') as file:
            return file.read().split()
    click(0, 2)
    wait(clicks)
    click(1, 2)
    click(0)
    assert clicks() == ['a'], 'the clicks have to happen while the command is running'
    wait(lambda: 'done' in clicks())
    time.sleep(1)
    assert clicks() == ['a', 'done'], clicks()
    click(1)
    wait(lambda: clicks() == ['a', 'done', 'b'])


def test_button_updates_label(session):
    process = session.start('--form', '--field=a:FBTN', '--field=b:NUM', '@printf "\\n2:7\\n"', '1')
    session.key(session.window(process), 'space')
    time.sleep(0.4)
    process.send_signal(OK)
    assert finish(process) == (0, '|7|\n')


def test_terminal_settings_stay(session):
    """yad makes its stdin non-blocking, also for the shell that started it."""
    process = session.start('--text-info', data='x\n')
    session.window(process)
    flags = int(next(line for line in open(f'/proc/{process.pid}/fdinfo/0', encoding='ascii') if line.startswith('flags')).split()[1], 8)
    assert not flags & os.O_NONBLOCK
    process.kill()
    process.communicate()


def test_endless_input(session):
    """The window opens and can be closed while the other side never stops writing."""
    source = subprocess.Popen(['yes'], stdout=subprocess.PIPE)
    process = subprocess.Popen([NEW, '--list', '--column=a', '--limit=100'], env=session.env, stdin=source.stdout, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True)
    session.processes += [process]
    try:
        session.window(process)
        process.send_signal(CANCEL)
        assert finish(process) == (1, '')
    finally:
        source.kill()
        source.wait()


def size_and_minimum(session, *args):
    """Returns the size of the window, and the smallest size that it can be given."""
    window = session.window(session.start(*args))
    time.sleep(0.3)
    lines = session.display.xdotool('getwindowgeometry', '--shell', window)
    size = [int(line.split('=')[1]) for line in lines[3:5]]
    hints = subprocess.run(['xprop', '-id', window, 'WM_NORMAL_HINTS'], env=session.env, capture_output=True, text=True, check=True).stdout
    minimum = next(line for line in hints.split('\n') if 'minimum size' in line).split()
    return size, [int(minimum[-3]), int(minimum[-1])]


LONG = 'This is a long paragraph that wraps, and it goes on for a while to show what happens to the height of the window. ' * 3


def test_minimum_height(session):
    """yad makes the window as tall as the text would be if the window was as narrow as possible."""
    (width, height), (_, minimum) = size_and_minimum(session, '--text=' + LONG, '--width=500')
    assert width == 500 and height < 200 and minimum <= height, (width, height, minimum)
    (width, height), _ = size_and_minimum(session, '--form', '--width=500', f'--field={LONG}:LBL', '--field=x')
    assert width == 500 and height < 250, (width, height)


def test_fixed_width(session):
    """With --fixed, yad makes the window as wide as the text wants to be."""
    size, _ = size_and_minimum(session, '--text=' + LONG, '--width=500', '--fixed')
    assert size[0] == 500 and size[1] < 200, size


def status_list(done, count=60):
    """The list that Pi-Apps shows while it updates apps: a clear, then everything again."""
    return '\f\n' + ''.join(f'folder\n{"Refreshed" if number < done else "Will refresh"}\nApp {number}\n' for number in range(count))


def picture(session, window):
    return subprocess.run(['xwd', '-silent', '-id', window], env=session.env, capture_output=True, check=True).stdout


def flicker(session, process, window, lists=40):
    """Rewrite the list many times, and count the pictures in which it looks different."""
    before, changed = picture(session, window), 0
    for _ in range(lists):
        process.stdin.write(status_list(5)[:2])
        process.stdin.flush()  # the clear and the new list arrive separately
        process.stdin.write(status_list(5)[2:])
        process.stdin.flush()
        changed += picture(session, window) != before
        time.sleep(0.02)
    time.sleep(0.6)
    return changed + (picture(session, window) != before)


def test_rewritten_list(session):
    """yad flickers and scrolls when a script updates a list by writing all of it again."""
    process = session.start('--list', '--tail', '--no-headers', '--no-selection', '--column=:IMG', '--column=Text', '--column=App',
                            '--width=300', '--height=300', '--no-buttons', data=status_list(5),
                            env={'GTK_OVERLAY_SCROLLING': '0'})  # those scrollbars fade out after a while
    window = session.window(process)
    time.sleep(0.5)
    end = picture(session, window)
    assert flicker(session, process, window) == 0, 'at the end of the list'
    session.display.xdotool('mousemove', '--window', window, '100', '100')
    session.display.xdotool('click', '--repeat', '40', '--delay', '10', '4')
    time.sleep(0.8)
    top = picture(session, window)
    assert top != end
    assert flicker(session, process, window) == 0, 'scrolled up'

    process.stdin.write(status_list(6))
    process.stdin.flush()
    time.sleep(0.5)
    assert picture(session, window) != top, 'changes have to be visible'
    process.stdin.write(status_list(5))
    process.stdin.flush()
    time.sleep(0.5)
    assert picture(session, window) == top
    process.stdin.write('\f\n')
    process.stdin.flush()
    time.sleep(0.8)
    empty = picture(session, window)
    assert empty not in (top, end)
    process.stdin.write(status_list(5))
    process.stdin.flush()
    time.sleep(0.6)
    assert picture(session, window) == end, 'the content is new, so it follows the end again'


def test_rewritten_list_content(session):
    """The result is the same as if the list had really been cleared."""
    args = '--list', '--print-all', '--column=a', '--column=n:NUM', '--column=c:CHK', '--column=d'
    for texts, expected in (('x\n1\nTRUE\ny\nz\n2\nTRUE\nw\n', 'x|1|TRUE|y|\nz|2|TRUE|w|\n'), ('q\n', 'q|0|FALSE||\n'),
                            ('\n\n\n\nz\n', '|0|FALSE||\nz|0|FALSE||\n'), ('', '')):
        for pause in (0.8, 0.15):  # also when the dialog ends while it is still waiting for new content
            process = session.start(*args, data='a\n5\nTRUE\nb\nc\n6\nTRUE\nd\ne\n7\nTRUE\nf\n')
            session.window(process)
            process.stdin.write('\f\n' + texts)
            process.stdin.flush()
            time.sleep(pause)
            wait(lambda: not unread(process))
            process.send_signal(OK)
            assert finish(process) == (0, expected), (texts, pause)
    # it continues in the row where the new content ended
    process = session.start(*args, data='a\n5\nTRUE\nb\nc\n6\nTRUE\nd\n')
    session.window(process)
    process.stdin.write('\f\nx\n1\n')
    process.stdin.flush()
    time.sleep(0.5)
    process.stdin.write('TRUE\ny\nz\n')
    process.stdin.flush()
    time.sleep(0.5)
    process.send_signal(OK)
    assert finish(process) == (0, 'x|1|TRUE|y|\nz|0|FALSE||\n')


class PrivateTray:
    """A session bus with a system tray, so that no icons appear on the real desktop."""

    def __init__(self, session):
        config = f'{session.folder}/bus.conf'
        with open(config, 'w', encoding='ascii') as file:  # like the usual one, but it cannot start any services
            file.write('<busconfig><type>session</type><listen>unix:tmpdir=/tmp</listen><policy context="default">'
                       '<allow send_destination="*" eavesdrop="true"/><allow eavesdrop="true"/><allow own="*"/></policy></busconfig>')
        self.daemon = subprocess.Popen(['dbus-daemon', '--config-file=' + config, '--nofork', '--print-address'], stdout=subprocess.PIPE, text=True)
        self.env = dict(session.env, DBUS_SESSION_BUS_ADDRESS=self.daemon.stdout.readline().strip())
        session.processes.append(self.daemon)
        host = os.path.dirname(os.path.realpath(__file__)) + '/tray-host.py'
        self.host = subprocess.Popen([host], env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        session.processes.append(self.host)

    def read(self):
        return json.loads(self.host.stdout.readline())

    def send(self, command):
        self.host.stdin.write(command + '\n')
        self.host.stdin.flush()


def test_tray(session):
    """The original only knows the X11 tray, which Wayland desktops do not have."""
    tray = PrivateTray(session)
    process = session.start('--notification', '--image=folder', '--text=Rock & <b>Roll</b>', '--command=echo clicked',
                            '--menu=Say hi!echo hi||Quit!quit', env=tray.env)
    assert tray.read() == {'icon': 'folder', 'pixmap': [], 'tooltip': 'Rock &amp; <b>Roll</b>', 'title': 'Rock & Roll',
                           'menu': ['Say hi', 'separator', 'Quit']}
    tray.send('click')
    assert process.stdout.readline() == 'clicked\n'
    tray.send('menu 1')
    assert process.stdout.readline() == 'hi\n'
    tray.send('menu 3')
    assert finish(process) == (0, '')
    assert tray.read() == 'gone'


def test_tray_listen(session):
    tray = PrivateTray(session)
    process = session.start('--notification', '--listen', '--hidden', env=tray.env, data='tooltip:one\nmenu:a!echo a\n')
    time.sleep(1)
    process.stdin.write('visible:true\n')
    process.stdin.flush()
    first = tray.read()
    assert (first['tooltip'], first['menu']) == ('one', ['a']) and first['icon'] in ('yad', 'dialog-information'), first
    picture = f'{session.folder}/red.ppm'
    with open(picture, 'wb') as file:
        file.write(b'P6 2 2 255\n' + b'\xff\x00\x01' * 4)
    process.stdin.write(f'tooltip:two\nmenu:b|c\nicon:{picture}\n')
    process.stdin.flush()
    time.sleep(1)
    tray.send('show')
    second = tray.read()
    assert (second['tooltip'], second['menu'], second['pixmap']) == ('two', ['b', 'c'], [[48, 48, [255, 255, 0, 1]]]), second
    process.stdin.write('visible:false\n')
    process.stdin.flush()
    assert tray.read() == 'gone'
    process.stdin.write('visible:true\n')
    process.stdin.flush()
    assert tray.read()['tooltip'] == 'two'
    tray.send('middle')
    process.wait(60)  # finish() closes stdin, which would end it too
    assert finish(process) == (252, '')


def test_version(session):
    assert finish(session.start('--version'))[1].startswith('0.40.0 (GTK+ 3.')


def main():
    names = sys.argv[1:]
    tests = {name[5:]: function for name, function in globals().items() if name.startswith('test_') and inspect.isfunction(function)}
    tests = {name: function for name, function in tests.items() if not names or any(text in name for text in names)}
    workers = min(3, len(tests) or 1)
    displays = [Display() for _ in range(workers)]
    failed = 0
    start = time.monotonic()

    def work(name):
        display = displays.pop()
        with tempfile.TemporaryDirectory() as folder:
            session = Session(display, folder)
            try:
                tests[name](session)
                return name, None
            except Exception as error:  # pylint: disable=broad-except
                line = error.__traceback__
                while line.tb_next:
                    line = line.tb_next
                messages = [f'{type(error).__name__} in line {line.tb_lineno}: {error}']
                for process in session.processes:
                    process.kill()
                    try:
                        messages.append(f'{process.args[1:3]}: {process.communicate(timeout=5)}')
                    except ValueError:
                        pass
                    except subprocess.TimeoutExpired:  # a command that it has started is still running, and has the same stdout
                        messages.append(f'{process.args[1:3]}: its output is still open')
                return name, '\n         '.join(messages)
            finally:
                for process in session.processes:
                    if process.poll() is None:
                        process.kill()
                        process.wait()
                displays.append(display)
    try:
        with concurrent.futures.ThreadPoolExecutor(workers) as pool:
            for name, error in pool.map(work, tests):
                failed += error is not None
                print(f'{"ok    " if error is None else "FAILED"} {name}' + (f'\n         {error}' if error else ''), flush=True)
    finally:
        for display in displays:
            display.close()
    print(f'{len(tests) - failed} of {len(tests)} tests passed ({time.monotonic() - start:.0f} s)')
    return failed > 0


if __name__ == '__main__':
    sys.exit(main())
