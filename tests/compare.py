#!/usr/bin/python3
"""Run the same command with the original yad and with yad-py, and compare what a script would see: stdout, exit code, and
the position and size of the window.

Usage: tests/compare.py [-v] [N/M] [text...]
  -v    also show the cases that are the same
  N/M   only run part N of M, like 1/2
  text  only run cases whose name contains one of the texts

Everything happens on a private X server (Xvfb), so no windows appear on your screen. The original yad is found as
/usr/bin/yad, or set $YAD_ORIGINAL. yad-py runs with YAD_STRICT=1, which also copies the behavior listed in docs/QUIRKS.md.
"""
import concurrent.futures
import fcntl
import os
import re
import signal
import subprocess
import sys
import tempfile
import termios
import time

from consumers import CONSUMERS

HERE = os.path.dirname(os.path.realpath(__file__))
NEW = os.path.dirname(HERE) + '/bin/yad'
OLD = os.environ.get('YAD_ORIGINAL', '/usr/bin/yad')
OK, CANCEL, TERM = signal.SIGUSR1, signal.SIGUSR2, signal.SIGTERM
FORM = ['--form', '--field=a', '--field=b:NUM', '--field=c:CHK', '--field=d:CB', '--field=e:TXT', '--field=f:LBL', '--field=g:SCL']
VALUES = ['text', '5!1..10!2', 'TRUE', 'x!^y!z', 'one\\ntwo\\ttab \\\\ slash', '', '30']
DATE = ['--calendar', '--day=3', '--month=2', '--year=2020']

# name: (arguments, stdin, signal to send when the window is open. None: it closes by itself)
CASES = {
    'message ok': ([], None, OK),
    'message cancel': (['--text=hi'], None, CANCEL),
    'message terminated': ([], None, TERM),
    'message response': (['--response=6'], None, OK),
    'message timeout': (['--timeout=1'], None, None),
    'unknown options': (['--info', '--font-name=12', '--no-columns', '--text=x'], None, OK),
    'separate value': (['--text', 'x', '--width', '400', '--timeout', '1'], None, None),
    'no-wrap value': (['--wrap=1', '--text=x'], None, OK),
    'missing value': (['--text'], None, None),
    'bad number': (['--width=abc'], None, None),
    'hex number': (['--response=0x10'], None, OK),
    'entry': (['--entry', '--entry-text=a b'], None, OK),
    'entry cancel': (['--entry', '--entry-text=a b'], None, CANCEL),
    'entry always print': (['--entry', '--entry-text=a b', '--always-print-result', '--response=1'], None, OK),
    'entry odd response': (['--entry', '--entry-text=a b', '--response=3'], None, OK),
    'entry even response': (['--entry', '--entry-text=a b', '--response=4'], None, OK),
    'entry custom button': (['--entry', '--entry-text=a', '--button=Go:0', '--button=Stop:1'], None, OK),
    'entry prefixed option': (['--entry', '--entry-entry-text=a'], None, OK),
    'entry combo': (['--entry', 'one', 'two', 'three'], None, OK),
    'entry combo default': (['--entry', '--entry-text=TWO', 'one', 'two', 'three'], None, OK),
    'entry combo other default': (['--entry', '--entry-text=four', 'one', 'two'], None, OK),
    'entry combo number': (['--entry', '--entry-text=two', '--num-output', 'one', 'two'], None, OK),
    'entry combo editable': (['--entry', '--editable', '--entry-text=two', 'one', 'two'], None, OK),
    'entry completion': (['--entry', '--completion', '--entry-text=x', 'one', 'two'], None, OK),
    'entry numeric': (['--entry', '--numeric', '--entry-text=7', '1', '20', '1', '2'], None, OK),
    'entry numeric defaults': (['--entry', '--numeric'], None, OK),
    'entry numeric range': (['--entry', '--numeric', '--entry-text=100', '1', '20'], None, OK),
    'scale': (['--scale', '--value=30'], None, OK),
    'scale limits': (['--scale', '--value=30', '--max-value=20'], None, OK),
    'scale negative': (['--scale', '--min-value=-20', '--max-value=-5'], None, OK),
    'calendar': (DATE + ['--date-format=%Y-%m-%d'], None, OK),
    'calendar default format': (DATE, None, OK),
    'color': (['--color', '--init-color=#102030'], None, OK),
    'color extra': (['--color', '--init-color=#102030', '--extra'], None, OK),
    'color alpha': (['--color', '--init-color=#102030', '--alpha'], None, OK),
    'color rgb': (['--color', '--init-color=red', '--mode=rgb'], None, OK),
    'color rgb alpha': (['--color', '--init-color=red', '--mode=rgb', '--alpha'], None, OK),
    'font': (['--font', '--fontname=Sans Bold 14'], None, OK),
    'font separate': (['--font', '--fontname=Sans Bold 14', '--separate-output', '--separator=;'], None, OK),
    'text': (['--text-info'], 'some\ntext\n', OK),
    'text editable': (['--text-info', '--editable'], 'some\ntext <b>&\n\n', OK),
    'text editable no newline': (['--text-info', '--editable'], 'some\ntext', OK),
    'text editable cleared': (['--text-info', '--editable'], 'old\n\fignored\nnew\n', OK),
    'text latin1': (['--text-info', '--editable'], b'caf\xe9\n', OK),
    'text file': (['--text-info', '--editable', '--filename=/etc/hostname'], None, OK),
    'progress': (['--progress'], '10\n# hello\n50\n', OK),
    'progress auto-close 100': (['--progress', '--auto-close'], '10\n100\n', None),
    'progress auto-close end': (['--progress', '--auto-close'], '10\n', None),
    'progress pulsate auto-close': (['--progress', '--pulsate', '--auto-close'], '# text\n', None),
    'progress cancel': (['--progress'], '10\n', CANCEL),
    'multi-progress auto-close': (['--multi-progress', '--bar=a', '--bar=b', '--auto-close'], '1:100\n2:#x\n2:100\n', None),
    'multi-progress watch': (['--multi-progress', '--bar=a', '--bar=b', '--watch-bar=2', '--auto-close'], '2:100\n', None),
    'list nothing selected': (['--list', '--column=a'], 'x\ny\n', OK),
    'list print all': (['--list', '--column=a', '--column=b', '--print-all'], '1\n2\n3\n4\n', OK),
    'list incomplete row': (['--list', '--column=a', '--column=b', '--print-all'], '1\n2\n3\n', OK),
    'list empty cell': (['--list', '--column=a', '--column=b', '--print-all'], '1\n\n3\n4\n', OK),
    'list arguments': (['--list', '--column=a', '--column=b', '--print-all', '1', '2', '3', '4'], None, OK),
    'list types': (['--list', '--column=a:NUM', '--column=b:FLT', '--column=c:CHK', '--column=d:SZ', '--column=e:BAR', '--column=f:HD',
                    '--column=g:TIP', '--column=@fore@', '--print-all'], '12x\n1.23456\ntrue\n5000\n150\nh\nt\nred\n', OK),
    'list quoted': (['--list', '--column=a', '--column=b:NUM', '--column=c:CHK', '--print-all', '--quoted-output'], "it's\n5\nTRUE\n", OK),
    'list separator': (['--list', '--column=a', '--column=b', '--print-all', '--separator=\\n'], '1\n2\n', OK),
    'list empty separator': (['--list', '--column=a', '--column=b', '--print-all', '--separator='], '1\n2\n', OK),
    'list float precision': (['--list', '--column=a:FLT', '--float-precision=1', '--print-all'], '1.26\n', OK),
    'list clear': (['--list', '--column=a', '--print-all'], '1\n2\n\f\n3\n', OK),
    'list clear in row': (['--list', '--column=a', '--column=b', '--print-all'], '1\n2\n3\n\f\n4\n5\n', OK),
    'list limit': (['--list', '--column=a', '--limit=2', '--print-all'], '1\n2\n3\n4\n', OK),
    'list add on top': (['--list', '--column=a', '--add-on-top', '--print-all'], '1\n2\n3\n', OK),
    'list markup': (['--list', '--column=a', '--print-all'], '<b>x</b> & y\n', OK),
    'list image': (['--list', '--column=a:IMG', '--column=b', '--print-all'], 'gtk-ok\nx\n', OK),
    'checklist': (['--list', '--checklist', '--column=a', '--column=b'], 'TRUE\none\nFALSE\ntwo\ntrue\nthree\n', OK),
    'checklist print column': (['--list', '--checklist', '--column=a', '--column=b', '--print-column=2'], 'TRUE\none\nTRUE\ntwo\n', OK),
    'checklist typed': (['--list', '--column=a:CHK', '--column=b'], 'TRUE\none\nTRUE\ntwo\n', OK),
    'radiolist': (['--list', '--radiolist', '--column=a', '--column=b', '--print-column=2'], 'FALSE\none\nTRUE\ntwo\n', OK),
    'form': (FORM + VALUES, None, OK),
    'form stdin': (FORM, '\n'.join(VALUES) + '\n', OK),
    'form no values': (FORM, None, OK),
    'form quoted': (FORM + ['--quoted-output'] + VALUES, None, OK),
    'form separator': (FORM + ['--separator=;', '--item-separator=,', 'q', '5,1..10', 'FALSE', 'a!b,^c'], None, OK),
    'form by row': (['--form', '--columns=2', '--output-by-row'] + [f'--field={x}' for x in 'abcde'] + list('12345'), None, OK),
    'form by column': (['--form', '--columns=2'] + [f'--field={x}' for x in 'abcde'] + list('12345'), None, OK),
    'form number output': (['--form', '--field=a:CB', '--field=b:CBE', '--num-output', 'x!^y', 'x!^y'], None, OK),
    'form cycle': (['--form', '--field=a', '--field=b', '--cycle-read'], '1\n2\n3\n4\n5\n', OK),
    'form clear': (['--form', '--field=a', '--field=b'], '1\n\f\n3\n4\n', OK),
    'form disabled': (['--form', '--field=a', '--field=b', '@disabled@', 'x'], None, OK),
    'form hidden and read-only': (['--form', '--field=a:H', '--field=b:RO', 'x', 'y'], None, OK),
    'form number decimals': (['--form', '--field=a:NUM', '3.14159!0..10!0.01!2'], None, OK),
    'form number too high': (['--form', '--field=a:NUM', '100000'], None, OK),
    'form color and font': (['--form', '--field=a:CLR', '--field=b:FN', '#102030', 'Sans 12'], None, OK),
    'form files': (['--form', '--field=a:SFL', '--field=b:MFL', '--field=c:DT', '--field=d:CDIR', '/x', '/a!/b', '1.1.2020', '/tmp'], None, OK),
    'form file': (['--form', '--field=a:FL', '--field=b:DIR', '/etc/hostname', '/usr/share'], None, OK),
    'form lowercase type': (['--form', '--field=a:num', '5'], None, OK),
    'form unknown type': (['--form', '--field=a:XYZ', '5'], None, OK),
    'form combo escapes': (['--form', '--field=a:CB', 'x\\ty!z'], None, OK),
    'form completion': (['--form', '--field=a:CE', 'one!^two!three'], None, OK),
    'form no fields': (['--form'], None, OK),
    'icons': (['--icons', '--read-dir=FOLDER'], None, OK),  # yad crashes with /usr/share/applications
    'picture': (['--picture', '--filename=/usr/share/pixmaps/debian-logo.png'], None, OK),
    'dnd': (['--dnd', '--text=x', '--tooltip'], None, OK),
    'rest file': (['--entry', '--rest=REST'], None, OK),
}

# These run a command that prints something, by pressing a key or clicking in the window: keys for xdotool
KEY_CASES = {
    'escape': ([], None, ['Escape']),
    'escape disabled': (['--no-escape', '--timeout=1'], None, ['Escape']),
    'escape ok': (['--entry', '--entry-text=x', '--escape-ok'], None, ['Escape']),
    'enter in entry': (['--entry', '--entry-text=x'], None, ['Return']),
    'enter in form': (['--form', '--field=a', 'x'], None, ['Return']),
    'ctrl enter in text': (['--text-info', '--editable'], 'x\n', ['ctrl+Return']),
    'type in entry': (['--entry'], None, ['a', 'b', 'Return']),
    'list selection': (['--list', '--column=a', '--column=b'], '1\n2\n3\n4\n', ['Down', 'Down', 'Return']),
    'list multiple': (['--list', '--multiple', '--column=a'], '1\n2\n3\n', ['Home', 'shift+Down', 'Return']),
    'list print column': (['--list', '--column=a', '--column=b', '--print-column=2'], '1\n2\n3\n4\n', ['Home', 'Return']),
    'list print column too high': (['--list', '--column=a', '--print-column=2'], '1\n2\n', ['Home', 'Return']),
    'list select action': (['--list', '--column=a', '--column=b:IMG', '--column=c', '--column=d:NUM', '--select-action=printf "<%b>" %s',
                            '--timeout=1'], 'a b\ngtk-ok\nit\'s\n5\n', ['Home']),
    'list select action in quotes': (['--list', '--column=a', '--column=b', '--select-action=bash -c "printf \\"<%b>\\" %s"',
                                      '--timeout=1'], 'a b\nc\n', ['Home']),
    'list select action appended': (['--list', '--column=a', '--column=b', '--select-action=echo x', '--timeout=1'], 'a b\nc\n', ['Home']),
    'list enter with action': (['--list', '--column=a', '--dclick-action=echo x %s', '--timeout=1'], 'a\nb\n', ['Home', 'Return']),
    'list ctrl enter with action': (['--list', '--column=a', '--dclick-action=echo x %s'], 'a\nb\n', ['Home', 'ctrl+Return']),
    'checklist space': (['--list', '--checklist', '--column=a', '--column=b'], 'FALSE\none\nTRUE\ntwo\n', ['Home', 'space', 'Return']),
    'form button': (['--form', '--field=a', '--field=b:FBTN', '--focus-field=2', '--timeout=1', "it's", "sh -c 'echo \"[$1]\"' x %1"], None,
                    ['space']),
    'form sync button': (['--form', '--field=a', '--field=b:FBTN', '--field=c:NUM', '--focus-field=2', '--response=0', 'x',
                          '@printf "1:new\\n3:7\\n"', '1'], None, ['space', 'OK']),
}


class Display:
    """A private X server."""

    def __init__(self):
        # not one of the low numbers, which a desktop or login screen might want to use
        for number in range(90, 200):
            if os.path.exists(f'/tmp/.X{number}-lock'):
                continue
            self.process = subprocess.Popen(['Xvfb', f':{number}', '-screen', '0', '1280x800x24', '-nolisten', 'tcp', '-noreset'],
                                            stderr=subprocess.DEVNULL)
            while self.process.poll() is None and not os.path.exists(f'/tmp/.X11-unix/X{number}'):
                time.sleep(0.02)
            try:  # another test may have started one with the same number at the same time
                with open(f'/tmp/.X{number}-lock', encoding='ascii') as file:
                    if int(file.read()) == self.process.pid:
                        break
            except (OSError, ValueError):
                pass
            self.process.kill()
            self.process.wait()
        else:
            sys.exit('cannot start Xvfb')
        self.env = {key: value for key, value in os.environ.items()
                    if key not in ('WAYLAND_DISPLAY', 'XAUTHORITY', 'YAD_OPTIONS', 'YAD_HOST', 'YAD_STRICT')}
        self.env.update(DISPLAY=f':{number}',GDK_BACKEND='x11', NO_AT_BRIDGE='1', LC_ALL='C.UTF-8', GTK_THEME='Adwaita')

    def close(self):
        self.process.terminate()
        self.process.wait()

    def xdotool(self, *args):
        try:
            return subprocess.run(['xdotool', *args], env=self.env, capture_output=True, text=True, timeout=30).stdout.split()
        except subprocess.TimeoutExpired:
            return []


def run(display, program, args, data, action, folder):
    """Returns (exit code, stdout, position and size of the window), stderr."""
    geometry = None
    env = dict(display.env, YAD_STRICT='1') if program == NEW else display.env
    args = [arg.replace('REST', folder + '/rest').replace('FOLDER', folder) for arg in args]
    if isinstance(data, str):
        data = data.encode()
    process = subprocess.Popen([program, *args], env=env, stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if data is not None:
        try:
            process.stdin.write(data)
            process.stdin.flush()
        except BrokenPipeError:
            pass
        if action is None:
            process.stdin.close()
            process.stdin = None
    if action is not None:
        end = time.monotonic() + 60  # only against real hangs: a busy computer must not make tests fail
        window = []
        while not window and process.poll() is None and time.monotonic() < end:
            window = display.xdotool('search', '--all', '--onlyvisible', '--pid', str(process.pid), '--class', '')
        while data and process.poll() is None and time.monotonic() < end:  # until it has read everything
            unread = fcntl.ioctl(process.stdin.fileno(), termios.FIONREAD, b'    ')
            if unread == b'\0\0\0\0':
                break
            time.sleep(0.02)
        time.sleep(0.15)
        if isinstance(action, list):
            if window:
                geometry = [line.split('=')[1] for line in display.xdotool('getwindowgeometry', '--shell', window[0])[1:5]]
                display.xdotool('windowfocus', window[0])
                time.sleep(0.2)
            for key in action:
                if key == 'OK':
                    time.sleep(0.4)
                    process.send_signal(OK)
                else:
                    display.xdotool('key', '--clearmodifiers', key)
                    time.sleep(0.05)
        elif process.poll() is None:
            geometry = [line.split('=')[1] for line in display.xdotool('getwindowgeometry', '--shell', window[0])[1:5]]
            process.send_signal(action)
    try:
        out, error = process.communicate(timeout=30)
        code = process.returncode
    except subprocess.TimeoutExpired:
        process.kill()
        out, error = process.communicate()
        code = 'did not exit'
    return (code, out, '{},{} {}x{}'.format(*geometry) if geometry else ''), error.decode(errors='replace')


def same_window(old, new, args):
    """Windows with wrapped text may be less tall than those of yad: see "Minimum height" in docs/QUIRKS.md."""
    if old == new or not (old and new):
        return old == new
    if '--text' not in args and ':LBL' not in args:
        return False
    (old_place, old_size), (new_place, new_size) = old.split(), new.split()
    (old_width, old_height), (new_width, new_height) = (map(int, size.split('x')) for size in (old_size, new_size))
    return old_width == new_width and new_height <= old_height and (old_place == new_place or '--center' in args)


def main():
    part = next((arg for arg in sys.argv[1:] if re.fullmatch('[0-9]+/[1-9][0-9]*', arg)), '1/1')
    names = [arg for arg in sys.argv[1:] if arg not in ('-v', part)]
    verbose = '-v' in sys.argv
    cases = {**CASES, **KEY_CASES, **CONSUMERS}
    chosen = [name for name in cases if not names or any(text in name for text in names)]
    number, parts = map(int, part.split('/'))
    chosen = {name: cases[name] for name in chosen[number - 1::parts]}
    workers = min(3, os.cpu_count() or 1, len(chosen) or 1)
    displays = [Display() for _ in range(workers)]
    failed = 0
    start = time.monotonic()
    with tempfile.TemporaryDirectory() as folder, concurrent.futures.ThreadPoolExecutor(workers) as pool:
        with open(folder + '/rest', 'w', encoding='utf-8') as file:
            file.write('one\ntwo words\n')
        with open(folder + '/a.desktop', 'w', encoding='utf-8') as file:
            file.write('[Desktop Entry]\nType=Application\nName=a\nExec=true %U\nIcon=yad\n')

        def work(name):
            display = displays.pop()  # keys need a display of their own
            try:
                args, data, action = chosen[name]
                old = run(display, OLD, args, data, action, folder)
                if old[0][0] == 'did not exit':  # yad does everything in its signal handler, and rarely hangs in there
                    print(f'note: the original yad did not react in case "{name}", trying it once more')
                    old = run(display, OLD, args, data, action, folder)
                return name, old, run(display, NEW, args, data, action, folder)
            finally:
                displays.append(display)
        try:
            for name, old, new in pool.map(work, chosen):
                (old, _), (new, error) = old, new
                same = (old[:2] == new[:2] and same_window(old[2], new[2], str(chosen[name][0]))) and 'Traceback' not in error and 'CRITICAL' not in error and 'Warning' not in error
                failed += not same
                if not same or verbose:
                    print(f'{"ok    " if same else "FAILED"} {name}: {chosen[name][0]}')
                    print(f'         yad     {old[0]} {old[1]!r} {old[2]}')
                    print(f'         yad-py  {new[0]} {new[1]!r} {new[2]}')
                if error and not same:
                    print('         stderr of yad-py: ' + error.strip().replace('\n', '\n           '))
        finally:
            for display in displays:
                display.close()
    print(f'{len(chosen) - failed} of {len(chosen)} cases give the same result ({time.monotonic() - start:.0f} s)')
    return failed > 0


if __name__ == '__main__':
    sys.exit(main())
