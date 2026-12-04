"""Server-side cleaning of rich text (TipTap HTML) before it is stored.

Only formatting tags survive. Images may only point at our own attachment route, so a
pasted <img src="https://tracker.example/..."> can't leak who opened a test case.
"""

import re

import nh3

TAGS = {
    "p", "br", "strong", "b", "em", "i", "u", "s", "code", "pre", "blockquote",
    "ul", "ol", "li", "h1", "h2", "h3", "h4", "hr", "a", "img",
    "table", "thead", "tbody", "tr", "th", "td", "span",
}
ATTRIBUTES = {
    "a": {"href"},
    "img": {"src", "alt"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan"},
    "ol": {"start"},
    "span": {"data-type", "data-id", "data-label"},  # @mentions only
}
_UUID = re.compile(r"^[0-9a-fA-F-]{36}$")
MENTION = re.compile(r'<span[^>]*data-type="mention"[^>]*data-id="([0-9a-fA-F-]{36})"|<span[^>]*data-id="([0-9a-fA-F-]{36})"[^>]*data-type="mention"')
_IMG_SRC = re.compile(r"^/api/v1/attachments/[0-9a-fA-F-]{36}/raw$")
_EMPTY = re.compile(r"^(\s|<p>\s*</p>|<br\s*/?>)*$")


def _filter(element: str, attribute: str, value: str) -> str | None:
    if element == "img" and attribute == "src":
        return value if _IMG_SRC.match(value) else None
    if element == "span":
        if attribute == "data-type":
            return value if value == "mention" else None
        if attribute == "data-id":
            return value if _UUID.match(value) else None
    return value


def mentioned_ids(html: str) -> set[str]:
    """User ids of @mentions in cleaned HTML."""
    return {a or b for a, b in MENTION.findall(html or "")}


def clean_html(html: str | None) -> str:
    if not html:
        return ""
    cleaned = nh3.clean(
        html,
        tags=TAGS,
        attributes=ATTRIBUTES,
        url_schemes={"http", "https", "mailto"},
        link_rel="noopener noreferrer nofollow",
        attribute_filter=_filter,
    ).strip()
    # An editor that was focused and left empty sends "<p></p>": store it as empty.
    return "" if _EMPTY.match(cleaned) else cleaned


def html_to_text(html: str) -> str:
    """Plain text for previews and search snippets."""
    text = re.sub(r"<br\s*/?>|</p>|</li>|</h\d>", "\n", html or "")
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def html_to_plain(html: str) -> str:
    """Plain text with entities decoded, for files people open elsewhere (CSV export)."""
    import html as html_lib

    text = re.sub(r"<li[^>]*>", "- ", html or "")
    return html_lib.unescape(html_to_text(text))
