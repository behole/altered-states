"""Find ``<script>`` elements in a page the way the HTML tokenizer would.

Two tests parse the site's HTML to check what ends up inside its script
elements. Something stricter than the tokenizer — case-sensitive, or unaware
that an end tag may carry whitespace and attributes — would miss the very
forms a breakout takes. So this follows the tokenizer's tag states instead of
the shape the templates happen to write:

- ``<script`` only opens a script element when followed by whitespace, ``/``
  or ``>``; ``<scripty>`` is some other element.
- After the name come attributes, each introduced by whitespace or a
  solidus. A quoted attribute value may contain ``>`` without ending the tag;
  an unquoted one ends at whitespace or ``>``.
- An end tag is ``</script`` with the same interior: attributes there are
  ignored, so ``</script >``, ``</script/>`` and ``</script\\t\\n bar>`` all
  close the element. ``</scriptx>`` does not; it is script data.
- The first end tag wins, nothing is case-sensitive, and input that runs out
  inside a tag means that tag never ends.

It is a scanner rather than a pattern on purpose. A pattern for this grammar
nests quantifiers, and on a tag that never closes it backtracks through every
way of carving up the separators: the first attempt here grew four times
slower for every two attributes, and hung for minutes on four thousand. A
scanner only ever moves forward, so no input can make it do that.
"""

from __future__ import annotations

import re

# The HTML tokenizer's whitespace: tab, line feed, form feed, carriage return, space.
_WHITESPACE = "\t\n\f\r "
# What ends an attribute name. "=" begins its value; the rest begin the next thing.
_NAME_END = _WHITESPACE + "/>="
# "<script" or "</script", only when the tokenizer would read it as that tag:
# the name must be followed by whitespace, a solidus or ">".
_TAG_NAME = re.compile(r"(</?script)(?=[\t\n\f\r />])", re.IGNORECASE)


def _skip_whitespace(html: str, i: int) -> int:
    while i < len(html) and html[i] in _WHITESPACE:
        i += 1
    return i


def _value_end(html: str, i: int) -> int | None:
    """Index just past an attribute value that starts at ``i``.

    A quoted value may contain ``>``; an unquoted one ends at whitespace or
    ``>``. ``None`` when the input runs out inside a quoted value.
    """
    if i >= len(html):
        return None
    if html[i] in "\"'":
        closing = html.find(html[i], i + 1)
        return None if closing < 0 else closing + 1
    end = i
    while end < len(html) and html[end] not in _WHITESPACE and html[end] != ">":
        end += 1
    return end


def _attribute_end(html: str, i: int) -> int | None:
    """Index just past the attribute whose name starts at ``i``."""
    end = i
    while end < len(html) and html[end] not in _NAME_END:
        end += 1
    end = _skip_whitespace(html, end)
    if end < len(html) and html[end] == "=":
        return _value_end(html, _skip_whitespace(html, end + 1))
    return end


def _tag_end(html: str, i: int) -> int | None:
    """Index just past the ``>`` of the tag whose name ends at ``i``.

    ``None`` if the input runs out first: such a tag never ends. Parse errors
    are handled the way the tokenizer recovers from them, by moving on.
    """
    while True:
        i = _skip_whitespace(html, i)
        if i >= len(html):
            return None
        if html[i] == ">":
            return i + 1
        if html[i] == "/":  # a self-closing mark, or a stray solidus: either way, skipped
            i += 1
            continue
        after_attribute = _attribute_end(html, i)
        if after_attribute is None:
            return None
        i = after_attribute


def script_elements(html: str) -> list[tuple[str, str]]:
    """Every ``(opening tag, body)`` script element in ``html``, in order."""
    elements: list[tuple[str, str]] = []
    position = 0
    while (opening := _TAG_NAME.search(html, position)) is not None:
        after_opening = _tag_end(html, opening.end())
        if after_opening is None:  # input ran out inside the tag: nothing follows it
            break
        if opening.group(1).startswith("</"):  # a stray end tag is not an element
            position = after_opening
            continue
        # Everything up to a real end tag is the body, verbatim. A "<script"
        # in there is text, not a nested element.
        body_start = cursor = after_opening
        closing = _TAG_NAME.search(html, cursor)
        while closing is not None and not closing.group(1).startswith("</"):
            cursor = closing.end()
            closing = _TAG_NAME.search(html, cursor)
        if closing is None:
            break  # never closed
        after_closing = _tag_end(html, closing.end())
        if after_closing is None:
            break
        elements.append((html[opening.start() : after_opening], html[body_start : closing.start()]))
        position = after_closing
    return elements
