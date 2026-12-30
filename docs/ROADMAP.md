# Roadmap

Replacing yad comes first. These are ideas for afterwards.

- **Change a dialog while it is open**: set the text, buttons, fields or image from the shell, for example `yad --update=NAME --text='...'`, without closing and opening it again.
- **Layouts**: describe several dialogs with rows, columns and tabs in one command.
- **Events**: one stream of "this button was clicked" and "this row was selected" lines, so that a bash loop can handle a whole session with a single window.
- **More modes**: icon grid, tree, search box above lists, progress inside list rows.
- **Faster start**: loading GTK into Python takes most of the time before a window appears. A process that is started in advance could remove it for scripts that open many dialogs.
- **Options of newer yad versions**: yad-py currently follows 0.40.0, the version in Debian 12, built without `--html`, spell checking and syntax highlighting.
