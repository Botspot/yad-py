"""Decide what to run: a pane client (no GTK, starts instantly) or a window."""
import os
import signal
import sys

from . import VERSION, YAD_VERSION
from .options import STRICT, OptionError, parse, warn


def main(args):
    # Behave like a C program: die quietly from Ctrl+C or a closed pipe, and don't make child processes ignore SIGPIPE
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    for fd in range(3):  # a missing stdin/stdout would give its number to some other file
        try:
            os.fstat(fd)
        except OSError:
            os.open('/dev/null', os.O_RDWR)
    try:
        options = parse(args)
    except OptionError as error:
        print(f'Unable to parse command line: {error}', file=sys.stderr)
        sys.exit(255)

    if options.dialog == 'version':
        from .gtk import Gtk
        print(f'{YAD_VERSION} (GTK+ {Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()})'
              + ('' if STRICT else f' yad-py {VERSION}'))
        sys.exit(252 if STRICT else 0)

    if options.pane or options.close_pane or options.plug != -1:
        if options.dialog not in ('notification', 'print', 'about') or options.close_pane:
            from .client import run
            code = run(options, args)
            if code is not None:
                leave(code)
            if options.plug != -1:
                warn(f'there is no --notebook or --paned dialog with the key {options.plug}')
                leave(255)
            # no host window: fall back to a normal window, like the original yad would

    from .app import run
    leave(run(options))


def leave(code):
    """Exit without wasting time on freeing memory."""
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except OSError:
        pass
    os._exit(code & 255)
