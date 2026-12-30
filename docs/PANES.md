# Panes

A pane is a place in a yad window where other yad dialogs can open. The result is one window with several parts, but the script still consists of separate `yad` commands that each print a result and return an exit code.

```bash
#!/bin/bash
details() {
  echo "All about $1" | yad --pane=details --text-info --wrap --button=Install:0 --button=Remove:2
  echo "$1: button $?" 1>&2
}
export -f details

printf '%s\n' Apple Banana Cherry | yad --list --column=Fruit --width=300 --height=400 \
  --select-action='bash -c "details %s"' \
  --add-pane=details:right:400 --pane-text='Click something on the left'
```

There are no coordinates to calculate, no process IDs to remember and nothing to kill. The name `details` only has to be unique within its own window: if the script runs twice at the same time, each dialog opens in the window where something was clicked. As the script never sets a window position, it does not need XWayland.

## The window: `--add-pane=NAME[:SIDE[:SIZE]]`

- `NAME` is what other dialogs use to find the pane.
- `SIDE` is `right` (default), `left`, `top` or `bottom`.
- `SIZE` is its width or height in pixels. It is added to `--width` or `--height`, so the size of the main dialog stays what it was. The border between them can be dragged.

This works with every type of dialog, and can be used several times.

| Option             | Effect                                                  |
|--------------------|---------------------------------------------------------|
| `--pane-text=TEXT` | Shown in the last added pane while it is empty          |
| `--pane-hide`      | Hide panes while they are empty                         |
| `--host=KEY`       | Give the window a name, for dialogs from other scripts  |

## The dialogs inside: `--pane=NAME`

Any yad command becomes a part of the window if `--pane=NAME` is added. It behaves like a dialog of its own:

- It reads standard input, prints to standard output, and returns the number of the button.
- If another dialog opens in the same pane, the old one is replaced, and exits with code 252. It does not print anything.
- When moving through a list quickly, the `--select-action` of several rows runs at the same time. If the command of an older row is slow, its dialog does not replace that of a newer row: it exits with code 252 right away. So a script should do nothing after code 252.
- If the window closes, all dialogs in it exit with code 252.
- It can be ended with a signal: `kill -USR1` for OK, `kill -USR2` for Cancel, or a plain `kill`.
- `--entry`, `--form`, `--scale` and `--file` take the keyboard when they open, so that you can type right away. Add `--no-focus` to prevent that. All others leave it where it is, so you can keep browsing a list with the arrow keys.
- Without a window to go to, it opens as a normal window. A script can therefore use the same function in both ways.

`yad --close-pane=NAME` empties a pane from the outside. It returns 1 if there was no window or pane like that.

## How a dialog finds its window

Commands that are started *by* the window, like buttons and `--select-action`, get the variable `YAD_HOST`, and need nothing else.

For commands that are started *beside* the window, choose a name first. This is the only name that has to be different for each running copy of a script, which is why the example has `$$` in it. The order does not matter, because a dialog waits up to 5 seconds for a window with a chosen name:

```bash
export YAD_HOST="myapp-$$"
yad --list --column=Item --add-pane=options:right:400 one two &
yad --form --pane=options --field=Name --button=Save:0
```

## Changing the main dialog

Lists can read from a pipe that stays open. A line that begins with a form feed (`\f`) clears the list, as it does in yad:

```bash
pipe="$(mktemp -u)"
mkfifo "$pipe"
exec {list}<>"$pipe"
printf '%s\n' first second > "$pipe"
yad --list --column=Item --button="Reload:bash -c \"printf '\\f\\nnew\\n' > '$pipe'\"" <&$list
rm "$pipe"
```

`examples/pi-apps-dual-pane` uses this to switch between categories without closing the window.

## Limits

- Options for the window itself, like `--title`, `--geometry` and `--on-top`, have no effect for a dialog in a pane.
- `--notification`, `--print`, `--about` and dialogs that contain other dialogs always get a window of their own.
- Images are not scaled, so a pane is at least as wide as the `--image` in it.
- `--borders` only surrounds the content and not the buttons, so that they line up with those of the main dialog.
- `--close-pane` empties a pane, but does not close the window. To do that from a button, in a pane or not, send a signal to the process that has started the command: `--button="Quit:bash -c 'kill -USR2 \$PPID'"`
