import html
from html.parser import HTMLParser
from urllib.parse import urlparse

import nh3

ALLOWED_TAGS = {"p", "h1", "h2", "h3", "h4", "strong", "em", "a", "ul", "ol", "li", "img", "br"}
ALLOWED_ATTRIBUTES = {"a": {"href"}, "img": {"src", "alt"}}


def clean_text_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        parts = value.split(",")
    else:
        parts = list(value)
    result = []
    seen = []
    for part in parts:
        item = str(part).strip()
        if item == "":
            continue
        key = item.lower()
        if key in seen:
            continue
        seen.append(key)
        result.append(item)
    return result


def extract_doc_id(url):
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError("Google Docs URL must start with http:// or https://")
    parts = [part for part in parsed.path.split("/") if part]
    if "document" not in parts:
        raise ValueError("Enter a Google Docs URL")
    position = parts.index("document")
    if position + 2 >= len(parts) or parts[position + 1] != "d" or parts[position + 2] == "":
        raise ValueError("Enter a Google Docs URL")
    return parts[position + 2]


def split_placeholders(text):
    pieces = []
    rest = text
    while True:
        start = rest.lower().find("<img>")
        if start == -1:
            pieces.append(("text", rest))
            break
        end = rest.lower().find("</img>", start)
        if end == -1:
            pieces.append(("text", rest))
            break
        pieces.append(("text", rest[:start]))
        filename = rest[start + 5:end].strip()
        if filename == "" or "/" in filename or "[" in filename or "]" in filename:
            raise ValueError("Image placeholder filename is not valid")
        pieces.append(("img", filename))
        rest = rest[end + 6:]
    return pieces


def render_runs(elements):
    chunks = []
    for element in elements or []:
        run = element.get("textRun")
        if not run:
            continue
        raw = run.get("content", "").replace("\n", "")
        if raw == "":
            continue
        style = run.get("textStyle") or {}
        for kind, value in split_placeholders(raw):
            if kind == "img":
                chunks.append("[[image:" + value + "]]")
                continue
            safe = html.escape(value)
            link = (style.get("link") or {}).get("url") or ""
            if link.startswith("http://") or link.startswith("https://"):
                safe = '<a href="' + html.escape(link, quote=True) + '">' + safe + "</a>"
            if style.get("italic"):
                safe = "<em>" + safe + "</em>"
            if style.get("bold"):
                safe = "<strong>" + safe + "</strong>"
            chunks.append(safe)
    return "".join(chunks)


def list_kind(document, list_id):
    lists = document.get("lists") or {}
    info = lists.get(list_id) or {}
    levels = (info.get("listProperties") or {}).get("nestingLevels") or [{}]
    glyph = levels[0].get("glyphType") or ""
    if "DECIMAL" in glyph or "ALPHA" in glyph or "ROMAN" in glyph:
        return "ol"
    return "ul"


def docs_to_html(document):
    body = (document or {}).get("body") or {}
    blocks = body.get("content") or []
    html_parts = []
    index = 0
    while index < len(blocks):
        block = blocks[index]
        paragraph = block.get("paragraph")
        if not paragraph:
            index += 1
            continue
        bullet = paragraph.get("bullet")
        if bullet:
            kind = list_kind(document, bullet.get("listId"))
            items = []
            while index < len(blocks):
                current = blocks[index].get("paragraph")
                current_bullet = (current or {}).get("bullet")
                if not current_bullet or current_bullet.get("listId") != bullet.get("listId"):
                    break
                item_html = render_runs(current.get("elements"))
                if item_html:
                    items.append("<li>" + item_html + "</li>")
                index += 1
            if items:
                html_parts.append("<" + kind + ">" + "".join(items) + "</" + kind + ">")
            continue
        style = (paragraph.get("paragraphStyle") or {}).get("namedStyleType") or "NORMAL_TEXT"
        content = render_runs(paragraph.get("elements"))
        index += 1
        if content == "":
            continue
        if style == "HEADING_1":
            tag = "h1"
        elif style == "HEADING_2":
            tag = "h2"
        elif style == "HEADING_3":
            tag = "h3"
        elif style == "HEADING_4":
            tag = "h4"
        else:
            tag = "p"
        html_parts.append("<" + tag + ">" + content + "</" + tag + ">")
    return "".join(html_parts)


def sanitize_html(value):
    return nh3.clean(
        value or "",
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes={"http", "https", "mailto"},
    )


def find_image_tokens(value):
    names = []
    rest = value or ""
    marker = "[[image:"
    while True:
        start = rest.find(marker)
        if start == -1:
            break
        end = rest.find("]]", start)
        if end == -1:
            break
        name = rest[start + len(marker):end].strip()
        if name and name.lower() not in [item.lower() for item in names]:
            names.append(name)
        rest = rest[end + 2:]
    return names


class ArticleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.headings = []
        self.heading_count = 0
        self.subheading_count = 0
        self.paragraph_count = 0
        self.list_count = 0
        self.current = None
        self.buffer = []

    def handle_starttag(self, tag, attrs):
        if tag in ("h1", "h2", "h3", "h4", "p", "li"):
            self.current = tag
            self.buffer = []
        if tag in ("ul", "ol"):
            self.list_count += 1

    def handle_data(self, data):
        if self.current:
            self.buffer.append(data)

    def handle_endtag(self, tag):
        if tag != self.current:
            return
        text = "".join(self.buffer).strip()
        if tag == "h1":
            self.heading_count += 1
            self.headings.append(text)
        elif tag in ("h2", "h3", "h4"):
            self.subheading_count += 1
            self.headings.append(text)
        elif tag == "p":
            self.paragraph_count += 1
        if text:
            self.parts.append(text)
        self.current = None
        self.buffer = []


def readable_parts(value):
    parser = ArticleText()
    parser.feed(value or "")
    return parser


def count_phrase(text, phrase):
    haystack = text.lower()
    needle = phrase.strip().lower()
    if needle == "":
        return 0
    count = 0
    start = 0
    while True:
        found = haystack.find(needle, start)
        if found == -1:
            return count
        count += 1
        start = found + len(needle)


def word_count(text):
    words = [word for word in text.split() if word.strip()]
    return len(words)


def calculate_metrics(title, html_content, primary_keyword, secondary_keywords, min_word_count):
    parsed = readable_parts(html_content)
    full_text = " ".join(parsed.parts)
    total_words = word_count(full_text)
    paragraphs = [part for part in parsed.parts if part not in parsed.headings]
    introduction = paragraphs[0] if paragraphs else ""
    primary = primary_keyword.strip()
    primary_count = count_phrase(full_text, primary)
    density = 0
    if total_words:
        density = round(primary_count * 100 / total_words, 2)
    secondary = []
    for keyword in secondary_keywords:
        count = count_phrase(full_text, keyword)
        keyword_density = 0
        if total_words:
            keyword_density = round(count * 100 / total_words, 2)
        secondary.append({
            "keyword": keyword,
            "count": count,
            "density": keyword_density,
        })
    return {
        "word_count": total_words,
        "primary_keyword": primary,
        "primary_count": primary_count,
        "primary_density": density,
        "secondary": secondary,
        "placement": {
            "title": primary.lower() in title.lower(),
            "introduction": primary.lower() in introduction.lower(),
            "headings": any(primary.lower() in heading.lower() for heading in parsed.headings),
            "body": primary_count > 0,
        },
        "structure": {
            "headings": parsed.heading_count,
            "subheadings": parsed.subheading_count,
            "paragraphs": parsed.paragraph_count,
            "lists": parsed.list_count,
        },
        "introduction": introduction,
        "headings": parsed.headings,
        "min_word_count": min_word_count,
        "meets_minimum": total_words >= min_word_count,
        "image_placeholders": find_image_tokens(html_content),
    }
