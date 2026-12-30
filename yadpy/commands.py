"""Inserting values into the commands of buttons and actions."""
import re

from .options import STRICT


def insert_all(command, pattern, get_words):
    """Replace each match of the pattern with get_words(match): words that are already quoted for the shell.

    yad inserts them as they are. That breaks as soon as a value contains a quote, because "%s" is usually inside a string
    that is quoted already: bash -c "handler %s". Here the inserted words are quoted once more, depending on the place.
    """
    if STRICT:
        return re.sub(pattern, get_words, command)
    out, quote, position = [], '', 0
    regex = re.compile(pattern)
    while position < len(command):
        match = regex.match(command, position)
        if match:
            words = get_words(match)
            if quote == '"':
                words = re.sub(r'([\\"$`])', r'\\\1', words)
            elif quote == "'":
                words = words.replace("'", "'\\''")
            out.append(words)
            position = match.end()
            continue
        char = command[position]
        if char == '\\' and quote != "'":
            out.append(command[position:position + 2])
            position += 2
            continue
        if quote:
            quote = '' if char == quote else quote
        elif char in '"\'':
            quote = char
        out.append(char)
        position += 1
    return ''.join(out)


def insert(command, words):
    return insert_all(command, '%s', lambda _: words)
