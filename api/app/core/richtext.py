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


# ---- text that didn't come from the editor (CSV import, Claude/ChatGPT tools) ----

_TAG = re.compile(r"</?(" + "|".join(sorted(TAGS - {"span"})) + r")\b[^>]*>", re.I)
_BULLET = re.compile(r"^\s*[-*•]\s+")
_NUMBER = re.compile(r"^\s*\d+[.)]\s+")


def looks_like_html(text: str) -> bool:
    return bool(_TAG.search(text or ""))


def _inline(text: str) -> str:
    import html as html_lib

    s = html_lib.escape(text)
    s = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![*\w])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![*\w])", r"<em>\1</em>", s)
    return s


def text_to_html(text: str) -> str:
    """Plain text (with light markdown: lists, **bold**, *italic*, `code`) as editor HTML."""
    text = (text or "").strip()
    if not text:
        return ""
    out = []
    for block in (b for b in re.split(r"\n\s*\n", text) if b.strip()):
        lines = [ln for ln in block.splitlines() if ln.strip()]
        for kind, rx in (("ul", _BULLET), ("ol", _NUMBER)):
            if len(lines) > 1 and all(rx.match(ln) for ln in lines):
                out.append(f"<{kind}>" + "".join(f"<li><p>{_inline(rx.sub('', ln).strip())}</p></li>" for ln in lines) + f"</{kind}>")
                break
        else:
            out.append("<p>" + "<br>".join(_inline(ln.strip()) for ln in lines) + "</p>")
    return "".join(out)


def to_rich(text: str | None) -> str:
    """HTML stays HTML (cleaned); anything else is treated as text and formatted."""
    if not text or not text.strip():
        return ""
    return clean_html(text) if looks_like_html(text) else clean_html(text_to_html(text))


def repair_escaped(value: str | None) -> str | None:
    """Undo an old import bug: HTML stored as escaped text, e.g. <p>&lt;p&gt;Step&lt;/p&gt;</p>."""
    import html as html_lib

    if not value or "&lt;" not in value:
        return value
    parts = re.findall(r"<p>(.*?)</p>", value, re.S)
    if not parts or "".join(f"<p>{p}</p>" for p in parts) != value:
        return value
    text = "\n\n".join(html_lib.unescape(p.replace("<br>", "\n")) for p in parts)
    return clean_html(text) if looks_like_html(text) else value
