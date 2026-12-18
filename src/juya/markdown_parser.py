"""Offline Juya templates; byte-exact spans, conservative boundaries, no semantic claims."""

import hashlib
import re
import uuid
from collections import Counter
from typing import Any

PARSER_VERSION = "juya-md-1.0.0"
CATEGORIES = {
    "要闻": "headlines",
    "精选": "headlines",
    "开发生态": "developer_ecosystem",
    "模型发布": "model_releases",
    "产品应用": "products",
    "技术与洞察": "research_insights",
    "行业动态": "industry",
    "前瞻与传闻": "rumors_outlook",
    "其他": "other",
}
HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*$")
NUMBER = re.compile(r"\s*`#(\d+)`\s*$")
URL = re.compile(r"https?://[^\s<>\[\]`\"'\u3000]+")


def stable_id(*parts: object) -> str:
    return uuid.uuid5(uuid.NAMESPACE_URL, "juya:" + ":".join(map(str, parts))).hex


def title_text(raw: str) -> str:
    """Comparison/display only; raw heading is always retained separately."""
    raw = NUMBER.sub("", raw)
    raw = re.sub(r"\s*\[↗\]\([^\s]+\)", "", raw)
    raw = re.sub(r"\[([^\]]+)\]\([^\s]+\)", r"\1", raw)
    return re.sub(r"[*_`]", "", raw).strip()


class Document:
    def __init__(self, body: bytes):
        self.body = body
        self.lines = body.decode("utf-8").splitlines(keepends=True)
        self.offsets = [0]
        self.headings: dict[int, tuple[int, str]] = {}
        self.code_lines: set[int] = set()
        fence = ""
        for i, line in enumerate(self.lines):
            self.offsets.append(self.offsets[-1] + len(line.encode("utf-8")))
            f = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
            if fence:
                self.code_lines.add(i)
                if f and f[1][0] == fence[0] and len(f[1]) >= len(fence):
                    fence = ""
                continue
            if f:
                fence = f[1]
                self.code_lines.add(i)
                continue
            h = HEADING.match(line.lstrip("\ufeff"))
            if h:
                self.headings[i] = (len(h[1]), h[2])
        self.unclosed_fence = bool(fence)

    def span(self, first: int, last: int) -> dict[str, Any]:
        start, end = self.offsets[first], self.offsets[last]
        raw = self.body[start:end]
        return {
            "start_byte": start,
            "end_byte": end,
            "start_line": first + 1,
            "end_line": last,
            "raw": raw.decode("utf-8"),
            "sha256": hashlib.sha256(raw).hexdigest(),
        }

    def links(self, first: int, last: int, *, role: str) -> list[dict[str, Any]]:
        links: list[dict[str, Any]] = []
        for i in range(first, last):
            if i in self.code_lines:
                continue
            line = self.lines[i]
            for match in URL.finditer(line):
                value = match[0]
                # Balance URL parentheses; remove Markdown destination terminator only.
                while value.endswith(")") and value.count(")") > value.count("("):
                    value = value[:-1]
                value = value.rstrip(".,;，。；")
                start = self.offsets[i] + len(line[: match.start()].encode("utf-8"))
                image = bool(re.search(r"!\[[^\]]*\]\($", line[: match.start()]))
                links.append(
                    {
                        "url": value,
                        "role": "asset" if image else role,
                        "start_byte": start,
                        "end_byte": start + len(value.encode("utf-8")),
                        "start_line": i + 1,
                    }
                )
        return links


def parse_markdown(body: bytes, version_id: int, issue_id: int, issue_date: str) -> dict[str, Any]:
    doc = Document(body)
    warnings: list[str] = []
    sections: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    blocks: list[dict[str, Any]] = []
    overviews: list[dict[str, Any]] = []
    if doc.unclosed_fence:
        warnings.append("unclosed_fence")
    title = next((h for _, (level, h) in doc.headings.items() if level == 1 and "早报" in h), "")
    if issue_date not in title:
        warnings.append("issue_title_date_missing_or_mismatch")
    numbered = [
        (i, level, h, int(m[1]))
        for i, (level, h) in doc.headings.items()
        if (m := NUMBER.search(h)) and level >= 2
    ]
    overview_start = next((i for i, (_, h) in doc.headings.items() if h == "概览"), None)
    first_item = numbered[0][0] if numbered else len(doc.lines)
    overview_end = first_item
    if overview_start is not None:
        overview_end = next(
            (
                i
                for i, (level, _) in doc.headings.items()
                if overview_start < i <= first_item and level <= doc.headings[overview_start][0]
            ),
            first_item,
        )
    levels = {x[1] for x in numbered}
    template = "legacy" if levels == {2} else "sectioned" if levels == {3} else "unknown"
    if template == "unknown":
        warnings.append("unknown_or_mixed_template")

    def section(name: str, line: int, origin: str) -> dict[str, Any]:
        result: dict[str, Any] = {
            "id": stable_id(version_id, "section", doc.offsets[line]),
            "raw_name": name,
            "category": CATEGORIES.get(name, "unknown"),
            "origin": origin,
            "heading": doc.span(line, line + 1),
            "warnings": [],
        }
        if result["category"] == "unknown":
            result["warnings"].append("unknown_section")
            warnings.append("unknown_section")
        sections.append(result)
        return result

    current_overview: dict[str, Any] | None = None
    if overview_start is not None:
        for i in range(overview_start + 1, overview_end):
            if i in doc.headings:
                current_overview = section(doc.headings[i][1], i, "overview")
            m = NUMBER.search(doc.lines[i])
            if i not in doc.code_lines and re.match(r"^\s*[-*+] ", doc.lines[i]) and m:
                overviews.append(
                    {
                        "number": int(m[1]),
                        "title": title_text(re.sub(r"^\s*[-*+] ", "", doc.lines[i])),
                        "section_id": current_overview["id"] if current_overview else None,
                        "span": doc.span(i, i + 1),
                        "matched_item_id": None,
                    }
                )
    overview_counts = Counter(o["number"] for o in overviews)
    body_counts = Counter(x[3] for x in numbered)
    if any(n > 1 for n in body_counts.values()):
        warnings.append("duplicate_body_number")
    if any(n > 1 for n in overview_counts.values()):
        warnings.append("duplicate_overview_number")

    # All top-level content is partitioned, so no original byte can disappear.
    boundaries = {0, len(doc.lines)}
    if overview_start is not None:
        boundaries.update((overview_start, overview_end))
    boundaries.update(i for i, _, _, _ in numbered)
    footers = {
        i for i, line in enumerate(doc.lines) if i not in doc.code_lines and line.startswith("**提示**")
    }
    boundaries.update(footers)
    body_headings = {i: h for i, h in doc.headings.items() if i >= overview_end}
    boundaries.update(
        i for i, (level, _) in body_headings.items() if level <= (3 if template == "sectioned" else 2)
    )
    positions = sorted(boundaries)
    numbered_by_line = {x[0]: x for x in numbered}
    active_section: dict[str, Any] | None = None
    for a, b in zip(positions, positions[1:], strict=False):
        if a == b:
            continue
        kind = "preamble"
        item_id = None
        if a in footers:
            kind = "footer"
        elif overview_start is not None and overview_start <= a < overview_end:
            kind = "overview"
        elif a in numbered_by_line:
            _, _, heading, number = numbered_by_line[a]
            item_id = stable_id(version_id, "news", doc.offsets[a])
            iw: list[str] = []
            matches = [o for o in overviews if o["number"] == number and o["title"] == title_text(heading)]
            overview = (
                matches[0]
                if len(matches) == 1 and overview_counts[number] == 1 and body_counts[number] == 1
                else None
            )
            if overview:
                overview["matched_item_id"] = item_id
            else:
                iw.append("overview_unmatched_or_ambiguous")
            if template == "legacy":
                active_section = next(
                    (s for s in sections if overview and s["id"] == overview["section_id"]), None
                )
            if active_section is None:
                iw.append("missing_section")
            elif active_section["category"] == "unknown":
                iw.append("unknown_item_category")
            elif overview:
                os = next((s for s in sections if s["id"] == overview["section_id"]), None)
                if os and os["raw_name"] != active_section["raw_name"]:
                    iw.append("section_conflict")
            summary_end = a + 1
            while summary_end < b and doc.lines[summary_end].lstrip().startswith(">"):
                summary_end += 1
            summary = doc.span(a + 1, summary_end) if summary_end > a + 1 else None
            links = doc.links(a, a + 1, role="primary")
            links += doc.links(a + 1, summary_end, role="summary")
            related = next(
                (
                    i
                    for i in range(summary_end, b)
                    if doc.lines[i].strip() in {"相关链接：", "相关链接:", "资料来源：", "来源："}
                ),
                b,
            )
            links += doc.links(summary_end, related, role="inline")
            links += doc.links(related, b, role="related")
            if not any(link["role"] != "asset" for link in links):
                iw.append("missing_source_url")
            if not "".join(doc.lines[summary_end:b]).strip().strip("-"):
                iw.append("empty_body")
            if body_counts[number] != 1:
                iw.append("duplicate_body_number")
            items.append(
                {
                    "id": item_id,
                    "issue_id": issue_id,
                    "version_id": version_id,
                    "issue_date": issue_date,
                    "number": number,
                    "section_id": active_section["id"] if active_section else None,
                    "raw_section": active_section["raw_name"] if active_section else "",
                    "category": active_section["category"] if active_section else "unknown",
                    "raw_title": heading,
                    "title": title_text(heading),
                    "heading": doc.span(a, a + 1),
                    "summary": summary,
                    "body": doc.span(summary_end, b),
                    "span": doc.span(a, b),
                    "links": links,
                    "warnings": iw,
                    "quality": "partial" if iw else "success",
                }
            )
            warnings.extend(iw)
            kind = "news"
        elif a in body_headings and a >= overview_end:
            level, name = body_headings[a]
            if template == "sectioned" and level == 2 and name not in {"附录", "资料来源", "参考资料"}:
                active_section = section(name, a, "body")
                kind = "section_description"
            elif name in {"附录", "资料来源", "参考资料"}:
                active_section = None
                kind = "appendix"
            elif level > 1:
                kind = "unresolved"
                warnings.append("unclassified_heading")
        blocks.append({"kind": kind, "item_id": item_id, "span": doc.span(a, b)})
    for o in overviews:
        if not o["matched_item_id"]:
            warnings.append("unmatched_overview")
    used = {i["section_id"] for i in items}
    for s in sections:
        # Overview headings in sectioned template are references, not duplicate logical sections.
        if s["origin"] == "body" and s["id"] not in used:
            code = "no_recognized_news_in_section"
            s["warnings"].append(code)
            warnings.append(code)
        if s["origin"] == "overview" and not any(o["section_id"] == s["id"] for o in overviews):
            s["warnings"].append("empty_section")
            warnings.append("empty_section")
    if not items:
        warnings.append("no_news_items")
    return {
        "title": title,
        "template": template,
        "issue_date": issue_date,
        "sections": sections,
        "items": items,
        "blocks": blocks,
        "overviews": overviews,
        "warnings": warnings,
        "status": "failed" if not items else "partial" if warnings else "success",
        "overview_duplicates_removed": sum(o["matched_item_id"] is not None for o in overviews),
    }


PARSERS = {PARSER_VERSION: parse_markdown}
