# Quirks of yad that were left behind

This is a running list of things that yad 0.40.0 does and yad-py deliberately does not. If you find another one, add it here together with a test in `tests/features.py`.

To get most of the old behavior back, for example to find out if one of these changes affects your script, set `YAD_STRICT=1`. `tests/compare.py` uses that to compare both programs. Quirks marked with † are gone in strict mode too, because no script can depend on them.

## Text and markup

- **`&` and `<` make text disappear.** `--text='Rock & Roll'` gave an empty label and a warning, because `&` is special in markup. The same happened to tooltips, field labels and list cells. yad-py only treats something as markup if it is valid, and shows everything else literally: `<b>R&D</b> for <me@example.com>` just works. Text that is escaped correctly (`&amp;`) looks the same as before.
- **Tooltips of buttons only appear above the text and icon** †, and not on the rest of the button. This is most noticeable on wide `BTN` and `FBTN` fields. Now the whole button shows them.
- **Links in `--text-info --show-uri` stop too early.** yad's pattern does not know the characters `: ? = ~ + , @ ( )` and others, so `https://web.archive.org/web/2024/https://example.com/` was cut off at the second `://`. yad-py takes everything up to the next space or quote, then leaves out punctuation that belongs to the sentence around the link.
- **Minimum height** †. yad calculates the height of a window as if its text was wrapped at the *narrowest possible* width. Three sentences in a 500 pixel wide window made it 310 pixels tall instead of 139, mostly empty, and it could not be made smaller. Workarounds like extra buttons, a very wide 1 pixel tall image, or `--text-info` instead of `--text` are not necessary anymore.
- **`--fixed` ignores `--width`** † if the text is long: the window became as wide as the screen.
- `--entry-text` and form values lose a lone backslash at the end.

## Lists

- **Slow lists** †. yad updates the window after every line of input. 3000 rows took 1.5 seconds, and yad-py needs about half of that. Rows are added in batches, and icons that are not visible yet are loaded afterwards.
- **Updating a list makes it flicker and scroll.** Scripts change a list by clearing it with a form feed (`\f`) and writing all of it again. yad shows the empty list, then adds the rows one by one, and jumps to the end with `--tail`. yad-py keeps the old list until the new content has arrived, and then only changes the cells that are different. The scroll position stays, unless the new content has little in common with the old. A list that is cleared without new content becomes empty after 0.3 seconds.
- `--tail` jumps to the end with each new row, even if you have scrolled up to read something. Now it only follows while you are at the end.
- **Empty cells vanish from `%s`.** In `--select-action='cmd %s'`, an empty cell was dropped, so all values after it moved one position forward. Now it is passed as `''`.
- **Values can break out of quotes.** With `--select-action='bash -c "f %s"'`, a value that contains `"`, `$` or a backtick broke the command, or was *executed*. yad-py looks at the quotes around `%s` and escapes the value for that place.
- `(null)` is printed for cells that were never set. Now they are empty.
- `--ellipsize=end` and `middle` always act like `start`.
- `--limit` together with `--add-on-top` removes the newest row instead of the oldest.
- Escape closes the dialog while a cell is being edited, instead of only canceling the edit.
- The dialog loses the first lines of its input if they arrive too early †, which is why some scripts begin with `sleep 0.5`.

## Forms

- **`@command` buttons freeze the window** † until the command is done, and so do `@` actions of lists and icons of entries. After a few seconds, the desktop says that the window is not responding and offers to kill it. This happens on Wayland, and also on X11 or XWayland if the window manager checks for it, as KDE does. BVM is affected while a virtual machine starts. Clicks during that time are not lost either: yad runs them all afterwards, also those on other buttons. In yad-py, the form is greyed out while the command runs, and clicks on it are discarded. yad-py keeps reacting while the command runs.
- **`%` in commands disappears.** `date +%s` in a button became `date +`. Only `%` followed by the number of an existing field is replaced now. `%%` is still a plain `%`.
- **There is no way to write `:` or `!` in a label.** `--field='Note: be careful'` loses half of its label, because everything after the last colon is taken for a type, and `!` separates the parts of button labels and the items of lists. In yad-py, a backslash makes them normal characters: `--field='Note\: be careful\!'`. This works in all labels, in the commands of `--button`, and in the items of `CB`, `CBE` and `CE` fields. An unknown field type prints a warning.
- **Only buttons can have an icon and a tooltip.** Now the label of every field can be `LABEL!ICON!TOOLTIP`. So a label with a `!` in it, which yad shows as it is, needs a backslash: `--field='Done\!:CHK'`.
- **The items of drop-down lists can not have icons.** The new types `CBL` and `CBEL` have one `LABEL!ICON!TOOLTIP` per line.
- Labels (`LBL`) can not be changed by the output of an `@` button. Now they can.
- Numbers (`NUM`) without a range silently stop at 65525.
- `(null)` is printed for a `CB` without selection. Now it is empty.
- Enter does nothing in number (`NUM`) and editable combo (`CBE`) fields. Now it accepts the dialog, as it does in text fields.

## Other dialogs

- **Animated pictures only move in `--picture`** †, and only GIF files. `--image` and the icons of buttons and tabs show the first frame. Now they are played there too, and in form fields, `--list` and `--icons`, and APNG files work everywhere that GIF files do. `--picture` also ignored `--size=fit` for them.
- **The right click menu of `--picture` does not open** †, at least with GTK 3.24, because yad does not ask GTK for mouse clicks in that place.
- **Enter does nothing in the location entry of `--file`** (Ctrl+L), no matter what was typed there, because GTK leaves it to the default button and yad has none. Now it opens the folder. Enter on a file, or on the folder that is already open with `--directory`, accepts the dialog.
- **`--text-info` gets slower with every line** † if `--show-uri` is used, because all of the text is searched again each time. 200 lines with links took about 2 seconds, and 400 lines took 10. yad-py needs 0.3 seconds for both.
- `--text-info --tail` jumps back to the end when you have scrolled up to read something. Now it only follows while you are at the end.
- `--notebook` and `--paned` need X11 †, leave shared memory behind when they are killed, and wait forever if one tab is missing. yad-py passes the dialogs through a socket, so they also work on Wayland.
- **`--notification` shows nothing on current desktops** †, like Raspberry Pi OS. It only knows the old X11 tray, while panels now expect icons to be announced on D-Bus (StatusNotifierItem). yad-py does that, including the menu, and uses the X11 tray only if there is no other. The icon also comes back when the panel is restarted.
- `--color --mode=rgb` prints values up to 257 instead of 255, and the alpha part of hexadecimal colors has no leading zeros.
- `--color` always has an opacity slider, even without `--alpha`, though its value is not printed.
- `--dnd --tooltip` leaves an area of only a few pixels to drop things on.
- `--entry --editable` with a list of choices ignores `--entry-text`.
- `--timeout` closes the dialog one second too late.
- `--icons --read-dir=/usr/share/applications` crashes †.

## For the shell

- **The terminal is changed** †. yad makes its standard input non-blocking and never undoes it. This also affects the shell that started it, where `read` can then fail with "Resource temporarily unavailable".
- `--version` exits with code 252. Now it is 0.
- `--kill-parent=ALRM` sends `SIGPIPE` †.
- `--orient=vert` is ignored by `--paned` † and `--hscroll-policy` sets the vertical policy †, because each writes to the wrong variable.
