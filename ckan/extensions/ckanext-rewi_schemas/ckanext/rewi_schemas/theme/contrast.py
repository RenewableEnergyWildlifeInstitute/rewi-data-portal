"""WCAG 2.x contrast arithmetic over the REWI design tokens.

The accessibility fixes in architecture.md section 11 are numeric claims
(orange text 5.26:1 on white, white on orange 3.16:1 only for large text,
navy 11.5:1). This module lets the tests recompute them from the shipped
``tokens.css``, so a well-meant colour tweak that breaks AA fails CI instead
of reaching users.
"""
import os
import re

#: The canonical token file; ``public/rewi/tokens.css`` is a byte copy.
TOKENS_CSS = os.path.join(os.path.dirname(__file__),
                          'assets', 'css', 'tokens.css')

_ROOT_BLOCK = re.compile(r':root\s*\{(?P<body>.*?)\}', re.DOTALL)
_DECLARATION = re.compile(r'(--[a-z0-9-]+)\s*:\s*([^;]+);', re.IGNORECASE)
_COMMENT = re.compile(r'/\*.*?\*/', re.DOTALL)
_HEX = re.compile(r'^#(?:[0-9a-f]{3}|[0-9a-f]{6})$', re.IGNORECASE)


def parse_tokens(css_text):
    """Return ``{'--name': 'value'}`` for every declaration in ``:root``.

    Only the first ``:root`` block is read: that is the token table. Later
    ``:root`` blocks (e.g. the Typekit font swap) are overrides, not tokens.
    """
    text = _COMMENT.sub('', css_text)
    match = _ROOT_BLOCK.search(text)
    if not match:
        return {}
    return {name: value.strip()
            for name, value in _DECLARATION.findall(match.group('body'))}


def load_tokens(path=TOKENS_CSS):
    with open(path, encoding='utf-8') as css_file:
        return parse_tokens(css_file.read())


def hex_to_rgb(value):
    """``#abc`` or ``#aabbcc`` -> (r, g, b) in 0..255."""
    value = value.strip()
    if not _HEX.match(value):
        raise ValueError(f'Not a hex colour: {value!r}')
    digits = value[1:]
    if len(digits) == 3:
        digits = ''.join(ch * 2 for ch in digits)
    return tuple(int(digits[i:i + 2], 16) for i in (0, 2, 4))


def _channel(c8):
    c = c8 / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(value):
    """WCAG relative luminance of a hex colour."""
    r, g, b = (_channel(c) for c in hex_to_rgb(value))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(foreground, background):
    """WCAG contrast ratio between two hex colours, 1.0 .. 21.0."""
    lighter, darker = sorted((relative_luminance(foreground),
                              relative_luminance(background)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)
