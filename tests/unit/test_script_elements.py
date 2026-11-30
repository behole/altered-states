"""The script-element grammar has to agree with the HTML tokenizer on what
opens and closes a script element, or the tests built on it prove less than
they claim. Each case is something the tokenizer does that a naive
``<script>(.*?)</script>`` gets wrong."""

from __future__ import annotations

import time

import pytest

from tests.script_elements import script_elements


@pytest.mark.parametrize(
    "opening_tag",
    [
        "<script>",
        "<SCRIPT>",
        "<ScRiPt>",
        '<script type="application/json" id="quiz-data">',
        '<script data-x="a>b">',  # a quoted value may contain ">"
        "<script src=x async>",  # unquoted value
        "<script/src=x>",  # the solidus is a parse error; the attribute still counts
        '<script\n  type="text/javascript">',
        "<script />",
    ],
)
def test_opening_tags_the_tokenizer_accepts(opening_tag: str) -> None:
    assert script_elements(f"{opening_tag}x > 1</script>") == [(opening_tag, "x > 1")]


@pytest.mark.parametrize(
    "end_tag",
    [
        "</script>",
        "</SCRIPT>",
        "</script >",  # whitespace after the name
        "</script\t\n bar>",  # whitespace, then an attribute: ignored on an end tag
        "</script/>",
        '</script foo="a>b">',
        "</script\n>",
    ],
)
def test_end_tags_the_tokenizer_accepts(end_tag: str) -> None:
    assert script_elements(f"<script>a\nb{end_tag}") == [("<script>", "a\nb")]


@pytest.mark.parametrize(
    "page",
    [
        "<scripty>a</scripty>",  # another element entirely
        "<script>a</scriptx>",  # not an end tag, so the element never closes
        "<script",  # truncated
        "< script>a</ script>",  # "</ script" is a bogus comment, not an end tag
        "<p>no script here</p>",
    ],
)
def test_what_is_not_a_script_element(page: str) -> None:
    assert script_elements(page) == []


def test_the_first_end_tag_wins_and_the_rest_are_separate_elements() -> None:
    page = '<script id="a">x > 1</script ><p>between</p><script>y</script foo>'
    assert script_elements(page) == [('<script id="a">', "x > 1"), ("<script>", "y")]


@pytest.mark.parametrize(
    "page",
    [
        "<script>unclosed",  # runs out in the body
        "<script a='b'",  # runs out inside the opening tag
        "<script a='b",  # runs out inside a quoted value
        "<script>x</script foo='unterminated",  # runs out inside the end tag
    ],
)
def test_input_that_runs_out(page: str) -> None:
    assert script_elements(page) == []


def test_a_stray_end_tag_and_a_malformed_one_are_not_elements() -> None:
    assert script_elements("<script a='b'>x</script></script>") == [("<script a='b'>", "x")]
    assert script_elements("<script>x</scriptx></script>") == [("<script>", "x</scriptx>")]


def test_a_script_tag_inside_a_body_is_text_not_a_nested_element() -> None:
    page = "<script>if (/<script/.test(s)) {}</script>"
    assert script_elements(page) == [("<script>", "if (/<script/.test(s)) {}")]


def _slowest(pages: list[str]) -> float:
    worst = 0.0
    for page in pages:
        started = time.perf_counter()
        script_elements(page)
        worst = max(worst, time.perf_counter() - started)
    return worst


def _never_closes(count: int) -> str:
    """A tag with ``count`` attributes and no ``>``."""
    return "<script" + " a='b'" * count


def _closes_with_the_wrong_name(count: int) -> str:
    return "<script" + ' a="x>y"' * count + ">x</scriptx>"


def _whitespace_only(count: int) -> str:
    return "<script" + " " * count


def _solidus_introduced(count: int) -> str:
    return "<script" + "/a=b" * count + ">x</script foo"


def test_tags_that_never_close_take_time_linear_in_their_size() -> None:
    """A tag that never closes, or closes wrongly, is the worst case for a
    backtracking pattern: the first version of this helper took four times
    longer for every two attributes, and hung for minutes on four thousand.
    Twenty times the input has to stay a fraction of a second."""
    shapes = (_never_closes, _closes_with_the_wrong_name, _whitespace_only, _solidus_introduced)

    assert _slowest([shape(2000) for shape in shapes]) < 0.05
    assert _slowest([shape(40000) for shape in shapes]) < 0.5
