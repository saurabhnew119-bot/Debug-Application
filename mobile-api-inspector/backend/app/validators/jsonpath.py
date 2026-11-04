"""Small JSONPath subset: $.a.b, a.b[0], $.items[*].id, $['odd key'], $[0].

Kept dependency-free on purpose: these forms cover response assertions without the ambiguity
of full JSONPath filter expressions.
"""
from __future__ import annotations

import re
from typing import Any

_TOKEN = re.compile(r"""\.?([A-Za-z_$][\w\-$]*)|\[(\d+|\*)\]|\[['"](.+?)['"]\]|\.\*""")

WILDCARD = object()


class JsonPathError(ValueError):
    pass


def parse(path: str) -> list[Any]:
    text = path.strip()
    if text in {"", "$"}:
        return []
    if text.startswith("$"):
        text = text[1:]
    tokens: list[Any] = []
    position = 0
    while position < len(text):
        match = _TOKEN.match(text, position)
        if not match or match.end() == position:
            raise JsonPathError(f"Unsupported JSON path syntax near '{text[position:]}' in '{path}'.")
        name, index, quoted = match.groups()
        if match.group(0) == ".*" or index == "*":
            tokens.append(WILDCARD)
        elif index is not None:
            tokens.append(int(index))
        else:
            tokens.append(quoted if quoted is not None else name)
        position = match.end()
    return tokens


def find(document: Any, path: str) -> list[Any]:
    """All values matched by path. An empty list means the path does not exist."""
    current = [document]
    for token in parse(path):
        following: list[Any] = []
        for value in current:
            if token is WILDCARD:
                if isinstance(value, list):
                    following.extend(value)
                elif isinstance(value, dict):
                    following.extend(value.values())
            elif isinstance(token, int):
                if isinstance(value, list) and -len(value) <= token < len(value):
                    following.append(value[token])
            elif isinstance(value, dict) and token in value:
                following.append(value[token])
        current = following
    return current
