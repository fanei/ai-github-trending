"""Classification, filtering, and milestone helpers."""

from __future__ import annotations

import re

from config import AI_KEYWORDS, HN_AI_KEYWORDS, NON_AI_BLOCKLIST, VIDEO_AI_KEYWORDS

_AI_PATTERNS = [re.compile(p, re.IGNORECASE) for p in AI_KEYWORDS]
_VIDEO_PATTERNS = [re.compile(p, re.IGNORECASE) for p in VIDEO_AI_KEYWORDS]
_HN_PATTERNS = [re.compile(p, re.IGNORECASE) for p in HN_AI_KEYWORDS]

# Major star milestones to celebrate in reports
MAJOR_MILESTONES = [
    100,
    500,
    1000,
    2000,
    5000,
    10000,
    15000,
    20000,
    25000,
    30000,
    35000,
    40000,
    50000,
    60000,
    70000,
    75000,
    80000,
    90000,
    100000,
    120000,
    150000,
    160000,
    180000,
    200000,
    250000,
    300000,
    350000,
    400000,
    500000,
]


def _format_milestone_cn(n: int) -> str:
    if n >= 10000:
        wan = n / 10000
        if wan.is_integer():
            return f"{int(wan)} 万星"
        return f"{wan:.1f} 万星"
    if n >= 1000:
        k = n / 1000
        if k.is_integer():
            return f"{int(k)},000 星"
        return f"{n:,} 星"
    return f"{n} 星"


def detect_milestone(prev_stars: int | None, curr_stars: int | None) -> str:
    """Return a Chinese milestone badge if a repo just crossed or nears a milestone."""
    if not curr_stars or curr_stars <= 0:
        return ""
    if prev_stars is not None and prev_stars > 0:
        for m in reversed(MAJOR_MILESTONES):
            if prev_stars < m <= curr_stars:
                return f"正式突破 {_format_milestone_cn(m)}里程碑"
    for m in reversed(MAJOR_MILESTONES):
        if 0 < (m - curr_stars) <= min(100, max(10, int(m * 0.002))):
            return f"距 {_format_milestone_cn(m)}仅差 {m - curr_stars} 星"
    return ""


def is_ai_repo(name: str, description: str = "", topics: list[str] | None = None) -> bool:
    """Return True if a GitHub repository appears AI/LLM/Agent/ML related."""
    slug = (name or "").strip().lower()
    if slug in NON_AI_BLOCKLIST:
        return False
    text = " ".join([name or "", description or "", " ".join(topics or [])])
    return any(p.search(text) for p in _AI_PATTERNS)


def is_video_ai_repo(
    name: str,
    description: str = "",
    topics: list[str] | None = None,
) -> bool:
    """Return True if a repository or HF Space belongs to the AI Video Gen & Editing track."""
    text = " ".join([name or "", description or "", " ".join(topics or [])])
    return any(p.search(text) for p in _VIDEO_PATTERNS)


def is_hn_ai_story(title: str, url: str = "") -> bool:
    """Return True if a Hacker News story is AI/LLM/ML/GPU relevant."""
    text = f"{title or ''} {url or ''}"
    return any(p.search(text) for p in _HN_PATTERNS)


def format_wan_or_int(n: int | None) -> str:
    """Format large download/star counts concisely in Chinese style."""
    if n is None:
        return "0"
    if n >= 10000:
        return f"{n / 10000:.2f} 万" if n < 100000 else f"{n / 10000:.1f} 万"
    return f"{n:,}"
