"""Untrusted text keeps its origin through the Python constructs agent code uses."""

from __future__ import annotations

import pytest
from harness.graph_view import scan

PROGRAM = """
import collections
import functools
import anthropic


class Box:
    def __init__(self, item):
        self.item = item

    @property
    def content(self):
        return self.item

    @staticmethod
    def wrap(item):
        return Box(item)

    @classmethod
    def make(cls, item):
        return cls(item)


def gen(item):
    yield item


def logged(func):
    @functools.wraps(func)
    def inner(*args, **kwargs):
        return func(*args, **kwargs)

    return inner


@logged
def shout(item):
    return item.upper()


def first(*args, **kwargs):
    return args[0]


def named(**kwargs):
    return kwargs["k"]


def ask(text):
    return anthropic.Anthropic().messages.create(
        model="m", max_tokens=1, messages=[{"role": "user", "content": text}]
    )


def run():
    value = open("in.txt").read()
    text = ""
BODY
    ask(text)


run()
"""

FLOW = ("app.py:run:file", "app.py:ask:anthropic.messages.create")


def flows(body: str) -> set[tuple[str, str]]:
    lines = "\n".join(f"    {line}" for line in body.strip().splitlines())
    return scan({"app.py": PROGRAM.replace("BODY", lines)}).edges("flows-into")


@pytest.mark.parametrize(
    "body",
    [
        "items = []\nitems.append(value)\ntext = items[0]",
        "items = ['a']\nitems.extend([value])\ntext = items.pop()",
        "items = ['a']\nitems.insert(0, value)\ntext = items.copy()[0]",
        "table = {}\ntable['k'] = value\ntext = table.get('k')",
        "table = {}\ntable.update({'k': value})\ntext = table['k']",
        "table = {}\ntable.setdefault('k', value)\ntext = table.pop('k')",
        "table = dict(k=value)\ntext = list(table.values())[0]",
        "table = {'k': value}\ntext = [v for _, v in table.items()][0]",
        "table = {'k': value, **{'j': 1}}\ntext = table['k']",
        "table = collections.defaultdict(list)\ntable['k'].append(value)\ntext = table['k'][0]",
        "text = next(iter([value]))",
        "text = max([value, 'a'])",
        "text = sorted({value})[0]",
        "text = ' '.join(reversed([value]))",
        "for i, line in enumerate([value]):\n    text = line",
        "for a, b in zip([value], [1]):\n    text = a",
        "text = list(map(lambda s: s.upper(), [value]))[0]",
        "text = list(filter(None, (value,)))[0]",
        "queue = collections.deque()\nqueue.append(value)\ntext = queue.popleft()",
        "match value:\n    case str() as s:\n        text = s",
        "with open('x') as handle:\n    text = handle.read()",
        "try:\n    text = value.strip()\nexcept ValueError:\n    text = ''",
        "text = (lambda: value)()",
        "text = value if value else ''",
        "if (found := value):\n    text = found",
        "text, _ = value, 1",
        "[text, *_] = [value, 2]",
        "text = f'{value!r:>10}'",
        "text = '%s' % value",
        "text = '{}'.format(value)",
        "text = value[1:]",
        "text = Box(value).item",
        "text = Box(value).content",
        "text = Box.wrap(value).item",
        "text = Box.make(value).item",
        "text = next(gen(value))",
        "text = [x for x in gen(value)][0]",
        "text = first(value)",
        "text = named(k=value)",
        "text = named(**{'k': value})",
        "parts = [value]\ntext = first(*parts)",
        "text = functools.partial(first, value)()",
        "text += value",
        "box = Box('a')\nbox.item = value\ntext = box.item",
        "text = shout(value)",
        "items = ['a', value]\nitems.pop(0)\ntext = items[0]",
        "items = ['a', 'b']\nitems[1] = value\ntext = items[1]",
    ],
)
def test_text_keeps_its_origin(body: str) -> None:
    assert flows(body) == {FLOW}


def test_a_fixed_prompt_has_no_flow() -> None:
    assert flows("text = 'What is the date?'") == set()
