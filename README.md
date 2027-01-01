# yad-py

A drop-in replacement for [yad](https://github.com/v1cont/yad), written in Python with GTK 3. Existing scripts work without changes, and new ones can put several dialogs into a single window.

- **Same options, output and exit codes** as yad 0.40.0, checked by running both side by side.
- **Panes**: a list on the left and details on the right, in one real Wayland window, from plain bash. See [docs/PANES.md](docs/PANES.md).
- **Icons and tooltips in forms**: every field label can be `LABEL!ICON!TOOLTIP`, and so can the items of drop-down lists (types `CBL` and `CBEL`).
- **Tray icons that show up**: `--notification` works in the panels of current desktops, including Raspberry Pi OS.
- **Fewer surprises**: `&` in text, links with `://` inside, needlessly tall windows, and [many more](docs/QUIRKS.md).
- **Quick with real data**: long lists are ready sooner than in yad.

## Why?
It's simple: I got tired of working around yad bugs, but never had the time to learn its codebase well enough to fix everything and add new features. As of late 2026, a $20/month Claude Code agent is enough to read YAD source code, build a spec, rewrite in python, and build hundreds of tests completely hands-off. Once the python program was up, I handed Claude my wishlist and in less than a day it has everything I wanted. We're living in the future.

## Install

One package works on all CPU architectures. It needs Debian 11, Ubuntu 22.04 or newer, or something based on them.

```bash
wget https://github.com/Botspot/yad-py/releases/latest/download/yad-py.deb
sudo apt install ./yad-py.deb
```

It does not replace the original yad. Run `yad-py`, or add this line to the beginning of a script to use it for all `yad` commands in there:

```bash
[ -d /usr/lib/yad-py/bin ] && PATH="/usr/lib/yad-py/bin:$PATH"
```

All options are explained in `man yad-py`. Without installing, use `man docs/yad-py.1`.

`./build-deb` creates the package.

## Try it without installing

It runs from its folder. Python 3 with PyGObject and GTK 3 is needed, which Raspberry Pi OS already has (`python3-gi`, `gir1.2-gtk-3.0`).

```bash
bin/yad --text='Rock & Roll' --button=OK:0
examples/dual-pane
```

To let a script use it instead of yad, without installing anything:

```bash
PATH="$PWD/bin:$PATH" ~/pi-apps/gui
```

## Two panes in one window

```bash
yad --list --column=App --select-action='bash -c "show_details %s"' --add-pane=details:right:400
```

Then, in the function `show_details`, add `--pane=details` to any yad command:

```bash
yad --pane=details --text-info --button=Install:0 --button=Uninstall:2
```

It opens inside the window, replaces what was there, and still returns its result to bash.

- `examples/dual-pane` shows the installed applications, and their details.
- `examples/form-icons` shows every place in a form that can have an icon or a tooltip, some of them animated.
- `examples/pi-apps-dual-pane` is a proof of concept of Pi-Apps as a single window. It uses your copy of Pi-Apps without modifying it, and only pretends to install apps unless `POC_REAL_ACTIONS=yes` is set.

## Speed

Milliseconds until the window is complete and reacts, on a busy Raspberry Pi 5 (`tests/startup.py`):

| Dialog                          |  yad | yad-py |
|---------------------------------|-----:|-------:|
| Form with 11 fields             |  160 |    266 |
| Pi-Apps list, 260 apps          |  533 |    352 |
| List with 3000 rows             | 1524 |    824 |
| Text with 200 links             | 1730 |    303 |

The numbers change a lot with the load of the computer, so compare the columns and not the exact values. Loading Python and GTK costs about 100 ms, so small dialogs open a little later than in yad.

## Differences

yad-py leaves out bugs that scripts had to work around. They are listed in [docs/QUIRKS.md](docs/QUIRKS.md). `YAD_STRICT=1` brings most of them back.

Not included, because Debian's yad does not have them either: `--html`, spell checking and syntax highlighting.

## Tests

```bash
tests/run            # everything
tests/compare.py     # yad and yad-py, side by side. Includes the dialogs of Pi-Apps, Pi Power Tools, BVM and Screensavers
tests/features.py    # panes, and the fixed quirks
tests/startup.py     # speed
```

They need `yad`, `xvfb`, `xdotool`, `x11-utils` and `dbus`, and run on an invisible screen. For Wayland, `tests/screen` starts an invisible one to click around on and take screenshots. It needs `sway`, `wayvnc` and `grim`.

## Credits

Written by [Botspot](https://github.com/Botspot), with the assistance of Claude Opus 5.6, an AI model by Anthropic. The original [yad](https://github.com/v1cont/yad) was written by Victor Ananjevsky.

## License

GPL-3.0, like yad.
