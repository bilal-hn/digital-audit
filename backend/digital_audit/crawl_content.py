"""HTML observations and robots matching for the audit crawler."""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
import re
import unicodedata
from urllib.parse import quote, urlsplit

from .crawl_transport import USER_AGENT, normalize_escapes


def clean_text(value: str) -> str:
    compact = " ".join(value.split())
    return "".join(char for char in compact if unicodedata.category(char) not in {"Cc", "Cf"})


@dataclass(frozen=True)
class Resource:
    source: str | None
    kind: str
    element: str
    alt_present: bool = True


class PageContent(HTMLParser):
    ELEMENT_LIMIT = 300

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.titles: list[str] = []
        self.descriptions: list[str] = []
        self.headings: list[int] = []
        self.links: list[str] = []
        self.resources: list[Resource] = []
        self.base: str | None = None
        self.text_characters = 0
        self.script_count = 0
        self.limited = False
        self._ignored: str | None = None
        self._title_parts: list[str] | None = None
        self._images = 0

    def _append(self, values: list, value) -> None:
        if len(values) < self.ELEMENT_LIMIT:
            values.append(value)
        else:
            self.limited = True

    def handle_starttag(self, tag: str, values: list[tuple[str, str | None]]) -> None:
        if self._ignored is not None:
            return
        attrs = dict(values)
        if tag in {"script", "style", "template"}:
            self._ignored = tag
        if tag == "script":
            self.script_count += 1
            if attrs.get("src"):
                self._append(self.resources, Resource(attrs["src"], "script", "script"))
        if tag == "title" and len(self.titles) < 5:
            self._title_parts = []
        if tag == "meta" and (attrs.get("name") or "").lower() == "description":
            self._append(self.descriptions, clean_text(attrs.get("content") or ""))
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            self._append(self.headings, int(tag[1]))
        if tag in {"a", "area"} and attrs.get("href"):
            self._append(self.links, attrs["href"])
        if tag == "base" and self.base is None and attrs.get("href"):
            self.base = attrs["href"]
        if tag == "img":
            self._images += 1
            source = (attrs.get("src") or "").strip() or self._first_srcset_source(attrs.get("srcset"))
            self._append(self.resources, Resource(source, "image", f"img[{self._images}]", "alt" in attrs))
        if tag == "link" and attrs.get("href") and "stylesheet" in (attrs.get("rel") or "").lower().split():
            self._append(self.resources, Resource(attrs["href"], "stylesheet", "stylesheet"))

    @staticmethod
    def _first_srcset_source(srcset: str | None) -> str | None:
        if not srcset or not srcset.strip():
            return None
        return srcset.strip().split()[0].rstrip(",")

    def handle_endtag(self, tag: str) -> None:
        if tag == self._ignored:
            self._ignored = None
        if tag == "title" and self._title_parts is not None:
            self.titles.append(clean_text("".join(self._title_parts)))
            self._title_parts = None

    def handle_data(self, data: str) -> None:
        if self._ignored is not None:
            return
        if self._title_parts is not None:
            self._title_parts.append(data)
        else:
            self.text_characters += len(data.strip())


@dataclass
class RobotsGroup:
    agents: list[str] = field(default_factory=list)
    rules: list[tuple[str, bool]] = field(default_factory=list)
    intervals: list[float] = field(default_factory=list)
    directives_started: bool = False


@dataclass
class Robots:
    rules: list[tuple[str, bool]] = field(default_factory=list)
    sitemaps: list[str] = field(default_factory=list)
    interval: float = 1.0
    deny_all: bool = False
    invalid_lines: int = 0

    def allows(self, url: str) -> bool:
        if self.deny_all:
            return False
        parsed = urlsplit(url)
        path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        matches = ((len(pattern.replace("*", "").removesuffix("$")), allow) for pattern, allow in self.rules
                   if _matches(path, pattern))
        return max(matches, default=(0, True))[1]


def _matches(path: str, pattern: str) -> bool:
    anchored = pattern.endswith("$")
    chunks = pattern.removesuffix("$").split("*")
    if not path.startswith(chunks[0]):
        return False
    if len(chunks) == 1:
        return not anchored or path == chunks[0]
    position = len(chunks[0])
    end = len(path)
    if anchored:
        if not path.endswith(chunks[-1]):
            return False
        end -= len(chunks[-1])
        if end < position:
            return False
    for chunk in chunks[1:-1] if anchored else chunks[1:]:
        found = path.find(chunk, position, end)
        if found == -1:
            return False
        position = found + len(chunk)
    return True


def parse_robots(text: str) -> Robots:
    result = Robots()
    groups: list[RobotsGroup] = []
    group = RobotsGroup()
    for raw in text.splitlines():
        line = raw.partition("#")[0].strip()
        if not line:
            continue
        name, separator, value = line.partition(":")
        name, value = name.strip().lower(), value.strip()
        if not separator or len(value) > 2048:
            result.invalid_lines += 1
            continue
        if name == "sitemap":
            if value:
                result.sitemaps.append(value)
            else:
                result.invalid_lines += 1
            continue
        if name == "user-agent":
            if group.directives_started:
                groups.append(group)
                group = RobotsGroup()
            if re.fullmatch(r"[a-zA-Z_-]+|\*", value):
                group.agents.append(value.lower())
            else:
                result.invalid_lines += 1
            continue
        if name not in {"allow", "disallow", "crawl-delay", "request-rate"}:
            continue
        if not group.agents:
            result.invalid_lines += 1
            continue
        group.directives_started = True
        if name in {"allow", "disallow"}:
            if value.startswith("/"):
                pattern = quote(normalize_escapes(value), safe="/%?*:$@!&'()+,;=-._~")
                group.rules.append((pattern, name == "allow"))
            elif value:
                result.invalid_lines += 1
        elif name == "crawl-delay" and re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,5})?", value):
            group.intervals.append(float(value))
        elif name == "request-rate" and re.fullmatch(r"[1-9][0-9]{0,7}/[0-9]{1,8}", value):
            count, seconds = map(int, value.split("/"))
            group.intervals.append(seconds / count)
        else:
            result.invalid_lines += 1
    groups.append(group)
    agent = USER_AGENT.lower().split("/", 1)[0]
    matching = [(max((len(item) for item in item_group.agents if item != "*" and agent.startswith(item)), default=0), item_group)
                for item_group in groups]
    specificity = max((length for length, _ in matching), default=0)
    for length, item_group in matching:
        if (specificity and length == specificity) or (not specificity and "*" in item_group.agents):
            result.rules.extend(item_group.rules)
            result.interval = max(result.interval, *item_group.intervals) if item_group.intervals else result.interval
    return result


def image_dimensions(data: bytes) -> tuple[int, int] | None:
    """Read common image dimensions from a bounded body prefix."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24 and data[12:16] == b"IHDR":
        return (int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big"))
    if data.startswith((b"GIF87a", b"GIF89a")) and len(data) >= 10:
        return (int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little"))
    if data.startswith(b"RIFF") and len(data) >= 30 and data[8:16] == b"WEBPVP8X":
        return (int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1)
    if not data.startswith(b"\xff\xd8"):
        return None
    offset = 2
    while offset + 4 <= len(data) and data[offset] == 255:
        marker = data[offset + 1]
        if marker == 255:
            offset += 1
            continue
        if marker in {0xD9, 0xDA}:
            break
        segment_size = int.from_bytes(data[offset + 2:offset + 4], "big")
        if segment_size < 2:
            break
        if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
            if offset + 9 <= len(data) and segment_size >= 7:
                height = int.from_bytes(data[offset + 5:offset + 7], "big")
                width = int.from_bytes(data[offset + 7:offset + 9], "big")
                return width, height
            break
        offset += 2 + segment_size
    return None
