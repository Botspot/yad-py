#!/usr/bin/python3
"""Measure how long it takes until a dialog is usable, for the original yad and yad-py.

Usage: tests/startup.py [runs] [part of a name]...

  window   the first frame is on the screen
  usable   the window is complete, and reacts: the program has handled all of its input and has nothing left to do

Runs on a private X server. The smallest of several runs is shown, because other programs can only make it slower.
"""
import glob
import os
import subprocess
import sys
import time

from compare import NEW, OLD, Display


def cpu_time(pid):
    with open(f'/proc/{pid}/stat', encoding='ascii', errors='replace') as file:
        fields = file.read().rpartition(')')[2].split()
    return int(fields[11]) + int(fields[12])


def measure(display, program, args, data):
    """Returns the seconds until there is a window, until the program is idle, and its CPU time."""
    start = time.monotonic()
    process = subprocess.Popen([program, *args], env=display.env, stdin=subprocess.PIPE if data else subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    watcher = display.watcher
    if data:
        process.stdin.write(data)
        process.stdin.flush()
    shown = None
    while shown is None:
        line = watcher.stdout.readline()
        if line.startswith('MapNotify'):
            shown = time.monotonic() - start
    # idle: no CPU time was used for a while. The clock ticks of /proc are 10 ms long
    last, since = cpu_time(process.pid), time.monotonic()
    while time.monotonic() - since < 0.4:  # on a busy computer, a program may have to wait for its turn for a while
        time.sleep(0.004)
        now = cpu_time(process.pid)
        if now != last:
            last, since = now, time.monotonic()
    process.kill()
    process.communicate()
    return shown, max(since - start, shown), last / os.sysconf('SC_CLK_TCK')


def main():
    names = [arg for arg in sys.argv[1:] if not arg.isdigit()]
    runs = next((int(arg) for arg in sys.argv[1:] if arg.isdigit()), 8)
    icons = sorted(glob.glob('/home/*/pi-apps/apps/*/icon-24.png'))[:260] or sorted(glob.glob('/usr/share/icons/hicolor/24x24/apps/*.png'))[:260]
    apps = ''.join(f'{icon}\nApp number {number}\napp{number}\nWhat app number {number} is good for\n#00AA00\n'
                   for number, icon in enumerate(icons)).encode()
    columns = ['--column=:IMG', '--column=Name', '--column=Sysname:HD', '--column=tip:HD', '--column=@fore@:HD']
    cases = {
        'message': (['--text=Hello'], None),
        'form': (['--form', *(f'--field=Field {number}' for number in range(10)), '--field=x:CB', '', '', 'a!b'], None),
        f'app list ({len(icons)} icons)': (['--list', '--no-headers', '--tooltip-column=4', *columns, '--width=300', '--height=600'], apps),
        'list of 3000 rows': (['--list', '--column=a', '--column=b', '--width=300', '--height=600'],
                              ''.join(f'row {number}\n{number}\n' for number in range(3000)).encode()),
        # more lines would take yad minutes, because it looks for links in the whole text again after each line
        'text of 200 lines': (['--text-info', '--show-uri', '--width=600', '--height=600'],
                              b'Some line of a log file with a link to https://example.com/ in it\n' * 200),
    }
    cases = {name: case for name, case in cases.items() if not names or any(text in name for text in names)}
    display = Display()
    display.watcher = subprocess.Popen(['stdbuf', '-oL', 'xev', '-root', '-event', 'substructure'], env=display.env,
                                       stdout=subprocess.PIPE, text=True)
    print(f'{"milliseconds until:":32}{"window":>8}{"usable":>8}{"CPU":>8}')
    try:
        for name, (args, data) in cases.items():
            results = {OLD: [], NEW: []}
            end = time.monotonic() + 7  # about 40 seconds for everything
            for number in range(runs):
                for program, times in results.items():  # taking turns, so that both get the same noise
                    if number < 2 or time.monotonic() < end:
                        times.append(measure(display, program, args, data))
            for program, times in results.items():
                best = [round(min(column) * 1000) for column in zip(*times)]
                print(f'{name:24}{"yad" if program == OLD else "yad-py":8}{best[0]:8}{best[1]:8}{best[2]:8}', flush=True)
    finally:
        display.watcher.kill()
        display.close()


if __name__ == '__main__':
    main()
