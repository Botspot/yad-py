"""Shows a dialog inside a pane of a window that belongs to another yad process (the host).

The client hands its arguments, environment, folder and stdin/stdout/stderr to the host, then waits. To the shell it looks
like any other yad: it blocks until the dialog is done, prints the result, returns the button number, and can be killed.

Message to the host: "YADPANE1 <length>\n", then fields that are separated by NUL bytes:
  pane name, pid, folder, number of arguments, arguments..., environment...
The three file descriptors travel along with the first byte (SCM_RIGHTS).
Host to client: "exit <code>\n" or "nopane\n". Client to host: "ok\n" or "cancel\n" for SIGUSR1 and SIGUSR2.
"""
import _socket  # the socket module takes longer to load than everything else here combined
import os
import signal
import sys
import time

from .options import warn


def socket_folder(create=False):
    base = os.environ.get('XDG_RUNTIME_DIR')
    folder = base + '/yad-py' if base else f'/tmp/yad-py-{os.getuid()}'
    if create:
        os.makedirs(folder, 0o700, exist_ok=True)
    try:
        info = os.lstat(folder)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError(f'{folder} must belong to you, and not be accessible by others')
    except FileNotFoundError:
        pass
    return folder


def socket_path(key, create=False):
    if not key or '/' in key or key[0] == '.':
        raise ValueError(f"'{key}' cannot be used as the name of a host window")
    return f'{socket_folder(create)}/{key}'


def connect(path, seconds):
    end = time.monotonic() + seconds
    while True:
        sock = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
        try:
            sock.connect(path)
            return sock
        except (FileNotFoundError, ConnectionRefusedError):
            sock.close()
        if time.monotonic() >= end:
            return None
        time.sleep(0.01)


def run(options, args):
    """Returns the exit code, or None if there is no host window to use."""
    if options.plug != -1:
        key, pane, wait = f'plug-{options.plug}', str(options.tabnum), float('inf')
    else:
        key, pane = options.host or os.environ.get('YAD_HOST'), options.close_pane or options.pane
        # "pid-..." is the name of a window that was already open when this process was started. Any other name was
        # chosen by a script, which may be opening the host window at this very moment.
        wait = 0 if not key or key.startswith('pid-') else 5
    if not key:
        return 1 if options.close_pane else None
    try:
        sock = connect(socket_path(key), wait)
    except (ValueError, OSError) as error:
        warn(str(error))
        sock = None
    if sock is None:
        return 1 if options.close_pane else None

    fields = [pane, str(os.getpid()), os.getcwd(), str(len(args)), *args, *(f'{k}={v}' for k, v in os.environ.items())]
    if options.close_pane:
        fields[0] = '\x01' + pane
    data = '\0'.join(fields).encode('utf-8', 'surrogateescape')
    data = b'YADPANE1 %d\n' % len(data) + data
    fds = b''.join(fd.to_bytes(4, sys.byteorder) for fd in (0, 1, 2))
    signal.signal(signal.SIGUSR1, lambda *_: sock.sendall(b'ok\n'))
    signal.signal(signal.SIGUSR2, lambda *_: sock.sendall(b'cancel\n'))
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    reply = b''
    try:
        sent = sock.sendmsg([data], [(_socket.SOL_SOCKET, _socket.SCM_RIGHTS, fds)])
        if sent < len(data):  # sending nothing would fail if the answer is here already, and the connection closed
            sock.sendall(data[sent:])
        while not reply.endswith(b'\n'):
            part = sock.recv(100)
            if not part:
                break
            reply += part
    except (BrokenPipeError, ConnectionResetError):
        pass
    words = reply.split()
    if words[:1] == [b'nopane']:
        if options.close_pane:
            return 1
        warn(f"the host window has no pane named '{pane}'")
        return None
    if words[:1] != [b'exit']:
        code = 252  # the host window is gone
    else:
        code = int(words[1])
    if code != 0 and options.auto_kill and options.dialog in ('progress', 'multi_progress') and not options.kill_parent:
        os.kill(os.getppid(), signal.SIGHUP)
    if options.kill_parent:
        os.kill(os.getppid(), options.kill_parent)
    return code
