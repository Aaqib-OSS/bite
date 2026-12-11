"""Wraps the lines of Bite's terminal SVGs for the phone versions.

README shows each terminal clip 760 px wide on a computer, but only about 358 px wide on a phone, where 14 px text
in an 860-wide clip comes out under 6 px. The phone versions wrap every line at PHONE_COLS characters instead, so
the same 14 px text shows at about 12 px (CH 12-11: "no one should have to squint").
"""

PHONE_COLS = 44
PHONE_SHOWN = 358  # px: how wide README shows a picture on a phone


def wrap(parts, cols=PHONE_COLS, indent="  "):
    """parts: [(text, color, bold)]. Returns a list of lines, each a parts list, none longer than cols characters.
    Breaks at spaces where it can; a line that goes on starts with indent."""
    import re
    parts = [(re.sub(r" {3,}", "  ", text), c, b) for text, c, b in parts]  # column padding wastes a phone line
    chars = [(ch, c, b) for text, c, b in parts for ch in text]
    if len(chars) <= cols:
        return [parts]
    lines, line = [], []
    words, word = [], []
    for ch in chars:  # words keep the spaces in front of them, so a line's own indent stays put
        if ch[0] == " " and word and word[-1][0] != " ":
            words.append(word)
            word = []
        word.append(ch)
    if word:
        words.append(word)
    pad = [(ch, parts[0][1], False) for ch in indent]
    for w in words:
        if line and len(line) + len(w) > cols:
            lines.append(line)
            w = [x for x in w]
            while w and w[0][0] == " ":
                w.pop(0)
            line = list(pad)
        while len(line) + len(w) > cols:  # one word longer than a whole line: cut it
            room = cols - len(line)
            lines.append(line + w[:room])
            w, line = w[room:], list(pad)
        line += w
    if line:
        lines.append(line)
    out = []
    for ln in lines:
        grouped = []
        for ch, c, b in ln:
            if grouped and grouped[-1][1] == c and grouped[-1][2] == b:
                grouped[-1][0] += ch
            else:
                grouped.append([ch, c, b])
        out.append([tuple(g) for g in grouped])
    return out
