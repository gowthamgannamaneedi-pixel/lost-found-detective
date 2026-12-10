"""Static accessibility checks on the page markup and theme (WCAG 2.1 AA).

These run without a browser: they parse ``static/index.html`` and the colour
variables in ``static/styles.css`` and fail the build if a change breaks a
label, an ARIA reference, the tab pattern or text contrast.
"""

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
CSS = (STATIC / "styles.css").read_text(encoding="utf-8")

AA_NORMAL_TEXT = 4.5
AA_NON_TEXT = 3.0
FORM_CONTROLS = {"input", "select", "textarea"}
UNLABELLED_INPUT_TYPES = {"hidden", "submit", "button"}
ID_REFERENCE_ATTRS = ("for", "aria-controls", "aria-labelledby", "aria-describedby")


@dataclass
class Element:
    tag: str
    attrs: dict[str, str]
    inside_label: bool
    text: str = ""


@dataclass
class PageParser(HTMLParser):
    """Collect every element with its attributes, label nesting and text."""

    elements: list[Element] = field(default_factory=list)
    _label_depth: int = 0
    _open_buttons: list[Element] = field(default_factory=list)

    def __post_init__(self) -> None:
        super().__init__()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        element = Element(tag, {k: v or "" for k, v in attrs}, self._label_depth > 0)
        self.elements.append(element)
        if tag == "label":
            self._label_depth += 1
        if tag == "button":
            self._open_buttons.append(element)

    def handle_endtag(self, tag: str) -> None:
        if tag == "label":
            self._label_depth -= 1
        if tag == "button" and self._open_buttons:
            self._open_buttons.pop()

    def handle_data(self, data: str) -> None:
        for button in self._open_buttons:
            button.text += data


@pytest.fixture(scope="module")
def page() -> list[Element]:
    parser = PageParser()
    parser.feed(HTML)
    return parser.elements


def by_tag(page: list[Element], tag: str) -> list[Element]:
    return [e for e in page if e.tag == tag]


def test_document_language_and_title(page):
    html = by_tag(page, "html")[0]
    assert html.attrs.get("lang") == "en"
    assert re.search(r"<title>[^<]+</title>", HTML)


def test_zoom_is_never_disabled(page):
    viewport = next(e for e in by_tag(page, "meta") if e.attrs.get("name") == "viewport")
    assert "user-scalable=no" not in viewport.attrs["content"]
    assert "maximum-scale" not in viewport.attrs["content"]


def test_single_h1_and_skip_link_to_main(page):
    assert len(by_tag(page, "h1")) == 1
    skip = next(e for e in by_tag(page, "a") if "skip-link" in e.attrs.get("class", ""))
    target = skip.attrs["href"].removeprefix("#")
    assert any(e.attrs.get("id") == target and e.tag == "main" for e in page)


def test_ids_are_unique(page):
    ids = [e.attrs["id"] for e in page if "id" in e.attrs]
    assert len(ids) == len(set(ids))


def test_every_aria_and_label_reference_points_to_a_real_id(page):
    ids = {e.attrs["id"] for e in page if "id" in e.attrs}
    for element in page:
        for attr in ID_REFERENCE_ATTRS:
            for ref in element.attrs.get(attr, "").split():
                assert ref in ids, f'<{element.tag} {attr}="{ref}"> points to a missing id'


def test_every_form_control_has_a_label(page):
    labelled = {e.attrs["for"] for e in by_tag(page, "label") if "for" in e.attrs}
    for control in (e for e in page if e.tag in FORM_CONTROLS):
        if control.attrs.get("type") in UNLABELLED_INPUT_TYPES:
            continue
        named = (
            control.attrs.get("id") in labelled
            or control.inside_label
            or "aria-label" in control.attrs
            or "aria-labelledby" in control.attrs
        )
        assert named, f"<{control.tag} name={control.attrs.get('name')!r}> has no label"


def test_images_have_alt_text(page):
    for image in by_tag(page, "img"):
        assert "alt" in image.attrs, f"<img id={image.attrs.get('id')!r}> needs alt"


def test_buttons_have_names_and_types(page):
    for button in by_tag(page, "button"):
        assert button.text.strip() or button.attrs.get("aria-label")
        assert button.attrs.get("type") in {"button", "submit"} or button.attrs.get("role") == "tab"


def test_tabs_follow_the_aria_tabs_pattern(page):
    tabs = [e for e in page if e.attrs.get("role") == "tab"]
    panels = {e.attrs["id"]: e for e in page if e.attrs.get("role") == "tabpanel"}
    assert sum(t.attrs["aria-selected"] == "true" for t in tabs) == 1
    for tab in tabs:
        panel = panels[tab.attrs["aria-controls"]]
        assert panel.attrs["aria-labelledby"] == tab.attrs["id"]
        roving = "-1" if tab.attrs["aria-selected"] == "false" else None
        assert tab.attrs.get("tabindex") == roving


def test_status_messages_reach_screen_readers(page):
    status = next(e for e in page if e.attrs.get("id") == "status")
    assert status.attrs["role"] == "status"
    errors = next(e for e in page if e.attrs.get("id") == "form-errors")
    assert errors.attrs["role"] == "alert"


def test_motion_and_focus_preferences_are_respected():
    assert "@media (prefers-reduced-motion: reduce)" in CSS
    assert re.search(r":focus-visible\s*\{[^}]*outline:\s*3px", CSS)


# --- Colour contrast -------------------------------------------------------


def theme(block_start: str) -> dict[str, str]:
    """Hex colour variables from the first ``:root`` block after ``block_start``."""
    start = CSS.index(block_start)
    body = CSS[CSS.index(":root", start) :]
    body = body[: body.index("}")]
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", body))


def luminance(hex_colour: str) -> float:
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


DARK = theme("/* ===== Theme")
LIGHT = {**DARK, **theme("@media (prefers-color-scheme: light)")}
TEXT_PAIRS = [("text", "bg"), ("muted", "bg"), ("text", "bg-2"), ("muted", "bg-2"), ("error", "bg")]


@pytest.mark.parametrize(("name", "colours"), [("dark", DARK), ("light", LIGHT)])
@pytest.mark.parametrize(("fg", "bg"), TEXT_PAIRS)
def test_text_contrast_meets_wcag_aa(name, colours, fg, bg):
    ratio = contrast(colours[fg], colours[bg])
    assert ratio >= AA_NORMAL_TEXT, f"{name} theme: --{fg} on --{bg} is {ratio:.2f}:1"


@pytest.mark.parametrize(("name", "colours"), [("dark", DARK), ("light", LIGHT)])
def test_focus_ring_is_visible(name, colours):
    ratio = contrast(colours["focus"], colours["bg"])
    assert ratio >= AA_NON_TEXT, f"{name} theme: focus ring is {ratio:.2f}:1"
