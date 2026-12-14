"""An evaluator for the part of Bitwig's panel-expression language MODAL's panel uses, so a
build can check its expressions against Python before Bitwig ever sees them.

The subset, as published devices use it (Multiband FX-4, FILAR, Stutter): decimal numbers,
parameter identifiers, parentheses, + - * /, < > <= >= == !=, && ||, a ? b : c, and the
postfix .floor .log2 .exp2. It is our own reading of those examples, not Bitwig's grammar:
an expression it accepts may still fail in Bitwig, which the live test shows.
"""

from __future__ import annotations

import math
import re

TOKEN = re.compile(r'\s*(\d+\.\d+|\d+|[A-Z_][A-Z0-9_]*|\.(?:floor|log2|exp2)|&&|\|\||[<>=!]=|[-+*/()<>?:])')
POSTFIX = {'.floor': math.floor, '.log2': math.log2, '.exp2': lambda v: 2.0 ** v}
BINARY = [  # loosest first
    {'||': lambda a, b: float(bool(a) or bool(b))},
    {'&&': lambda a, b: float(bool(a) and bool(b))},
    {'==': lambda a, b: float(a == b), '!=': lambda a, b: float(a != b)},
    {'<': lambda a, b: float(a < b), '>': lambda a, b: float(a > b),
     '<=': lambda a, b: float(a <= b), '>=': lambda a, b: float(a >= b)},
    {'+': lambda a, b: a + b, '-': lambda a, b: a - b},
    {'*': lambda a, b: a * b, '/': lambda a, b: a / b},
]


def tokens(text: str) -> list[str]:
    out, pos = [], 0
    text = text.rstrip()
    while pos < len(text):
        m = TOKEN.match(text, pos)
        if not m:
            raise ValueError(f'cannot read {text[pos:pos + 20]!r}')
        out.append(m.group(1))
        pos = m.end()
    return out


def evaluate(text: str, values: dict[str, float]) -> float:
    toks = tokens(text)
    at = 0

    def peek():
        return toks[at] if at < len(toks) else None

    def take(expected=None):
        nonlocal at
        tok = peek()
        if tok is None or (expected and tok != expected):
            raise ValueError(f'expected {expected or "more"} at token {at} in {text[:60]!r}')
        at += 1
        return tok

    def ternary():
        cond = binary(0)
        if peek() == '?':
            take('?')
            yes = ternary()
            take(':')
            no = ternary()
            return yes if cond else no
        return cond

    def binary(level):
        if level == len(BINARY):
            return postfix()
        left = binary(level + 1)
        while peek() in BINARY[level]:
            op = take()
            left = BINARY[level][op](left, binary(level + 1))
        return left

    def postfix():
        tok = take()
        if tok == '(':
            v = ternary()
            take(')')
        elif tok[0].isdigit():
            v = float(tok)
        elif tok in values:
            v = float(values[tok])
        else:
            raise ValueError(f'unknown name {tok!r}')
        while peek() in POSTFIX:
            v = POSTFIX[take()](v)
        return v

    v = ternary()
    if peek() is not None:
        raise ValueError(f'left over from token {at} in {text[:60]!r}')
    return v
