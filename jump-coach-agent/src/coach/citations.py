"""Citations in the coach's answers: `[chunk_id]` right after a claim. Checked against the passages the chat's tools
showed, and rendered as links. This checks where a citation comes from, not whether it supports the claim."""

from __future__ import annotations

import re

_ID = r"[\w-]{11}@\d+(?:#\d+)?"
CITE = re.compile(rf"`?\[\s*({_ID}(?:[\s,;]+{_ID})*)\s*\]`?")  # models sometimes add code marks


def cited_ids(text: str) -> list[str]:
    """Every cited chunk id, in order, once each."""
    return list(dict.fromkeys(i for m in CITE.finditer(text) for i in re.findall(_ID, m[1])))


def link(chunk: dict) -> str:
    """Markdown source link: channel – title @ timestamp."""
    title = chunk["title"].replace("[", "(").replace("]", ")")
    return f"[{chunk['channel']} – {title} @ {chunk['timestamp']}]({chunk['url_t']})"


def check_citations(text: str, shown) -> dict:
    cited = cited_ids(text)
    fabricated = [i for i in cited if i not in shown]
    reasons = [f"cites {len(fabricated)} passage(s) not shown in this chat: {', '.join(fabricated)}"] if fabricated else []
    if not text.strip():
        reasons.append("no answer")
    return dict(passed=not reasons, cited=cited, fabricated=fabricated, not_covered=not cited, reasons=reasons)


def render(text: str, shown: dict[str, dict], check: dict) -> str:
    """Developer view: the full source link at every citation."""
    body = CITE.sub(lambda m: " ".join(link(shown[i]) if i in shown else f"[⚠ unknown source {i}]"
                                       for i in re.findall(_ID, m[1])), text)
    if check["passed"]:
        return body
    return f"> ⚠ Citation check failed: {'; '.join(check['reasons'])}. Treat this answer with caution.\n\n{body}"


def render_compact(text: str, shown: dict[str, dict], check: dict) -> str:
    """Athlete view: numbered citations, and each source linked once at the end."""
    numbers = {i: n for n, i in enumerate((i for i in check["cited"] if i in shown), 1)}
    body = CITE.sub(lambda m: "".join(f"[{numbers[i]}]" if i in numbers else "[⚠]" for i in re.findall(_ID, m[1])), text)
    if numbers:
        body += "\n\n**Sources**\n" + "\n".join(f"{n}. {link(shown[i])}" for i, n in numbers.items())
    if check["passed"]:
        return body
    return f"> ⚠ Some of this answer isn't backed by a retrieved source. Treat it with caution.\n\n{body}"
