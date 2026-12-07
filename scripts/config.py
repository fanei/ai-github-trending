"""Configuration, constants, and keyword rules for AI GitHub Trending."""

from __future__ import annotations

from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Shanghai")

REPO_SLUG = "fanei/ai-github-trending"
PAGES_URL = "https://fanei.github.io/ai-github-trending/"

ROOT_DIR = Path(__file__).resolve().parent.parent
DAILY_DIR = ROOT_DIR / "daily"
WEEKLY_DIR = ROOT_DIR / "weekly"
STATE_FILE = ROOT_DIR / "state" / "seen-repos.json"
DOCS_DATA_FILE = ROOT_DIR / "docs" / "data.json"
README_FILE = ROOT_DIR / "README.md"

USER_AGENT = "Mozilla/5.0 (compatible; ai-github-trending-bot/1.0)"
HTTP_TIMEOUT = 20

# Category names matching docs/index.html & existing docs/data.json
CAT_DAILY_NEW = "今日新上榜"
CAT_DAILY_SPIKE = "星数异动"
CAT_DAILY_HN = "HN 热点"
CAT_DAILY_PAPERS = "论文开源"
CAT_VIDEO = "🎬 AI 视频生成 & 剪辑"

CAT_WEEKLY_EVERGREEN = "连续霸榜常青项目"
CAT_WEEKLY_RISING = "本周新晋与周榜高增长"
CAT_WEEKLY_HN_PAPERS = "HN 与论文开源动向"

# Strong AI/ML/Agent keywords (case-insensitive regex patterns)
AI_KEYWORDS = [
    r"\bai\b",
    r"\bllm\b",
    r"\bllms\b",
    r"\blmm\b",
    r"\bvlm\b",
    r"\brag\b",
    r"\bmcp\b",
    r"\bagent\b",
    r"\bagents\b",
    r"\bagentic\b",
    r"\bmodel\b",
    r"\bmodels\b",
    r"\bdiffusion\b",
    r"\btransformer\b",
    r"\binference\b",
    r"\bfine-?tun(e|ing)\b",
    r"\bquantiz(e|ation)\b",
    r"\bgguf\b",
    r"\bmlx\b",
    r"\bvllm\b",
    r"\bollama\b",
    r"\bllama\.?cpp\b",
    r"\bclaude\b",
    r"\bcodex\b",
    r"\bcursor\b",
    r"\bgemini\b",
    r"\bopenai\b",
    r"\banthropic\b",
    r"\bqwen\b",
    r"\bdeepseek\b",
    r"\bminimax\b",
    r"\bmistral\b",
    r"\bgemma\b",
    r"\bcomfyui\b",
    r"\blangchain\b",
    r"\blanggraph\b",
    r"\bprompt\b",
    r"\bprompts\b",
    r"\bskill\b",
    r"\bskills\b",
    r"\bcoding assistant\b",
    r"\bmachine learning\b",
    r"\bdeep learning\b",
    r"\bneural\b",
    r"\bembedding\b",
    r"\bvector\b",
    r"\bmultimodal\b",
    r"\btext-to-(image|video|speech|audio|3d)\b",
    r"\bimage-to-video\b",
    r"\bspeech\b",
    r"\btts\b",
    r"\basr\b",
    r"\bwhisper\b",
    r"\bvoice\b",
    r"\bvision\b",
    r"\bocr\b",
    r"\brobotic\b",
    r"\bembodied\b",
    r"\bgenerative\b",
    r"\bcopilot\b",
    r"\bopenclaw\b",
    r"\bopenui\b",
    r"\bpytorch\b",
    r"\bhugging ?face\b",
]

# Known non-AI repositories to filter out unless description explicitly mentions AI
NON_AI_BLOCKLIST = {
    "bitcoin/bitcoin",
    "torvalds/linux",
    "inventree/inventree",
    "satnaing/shadcn-admin",
    "arnasdon/wacrm",
    "priyanshu-byte-coder/devtrack",
    "m14r41/pentestingeverything",
    "facebook/react",
    "vercel/next.js",
    "tailwindlabs/tailwindcss",
    "rust-lang/rust",
    "golang/go",
    "microsoft/vscode",
}

# Video generation & AI video editing keywords
VIDEO_AI_KEYWORDS = [
    r"\btext-to-video\b",
    r"\bimage-to-video\b",
    r"\bt2v\b",
    r"\bi2v\b",
    r"\bti2v\b",
    r"\bvideo[- ]gen(eration)?\b",
    r"\bvideo[- ]edit(or|ing)?\b",
    r"\bai video\b",
    r"\bvideo agent\b",
    r"\bffmpeg\b",
    r"\bremotion\b",
    r"\bcomfyui\b",
    r"\bltx-?2\b",
    r"\bwan-?2\b",
    r"\bminimax-?h3\b",
    r"\bseedance\b",
    r"\bhunyuan[- ]?video\b",
    r"\bsora\b",
    r"\bveo\b",
    r"\bclip(ping)?\b",
    r"\bshort[- ]?drama\b",
    r"\bshort[- ]?film\b",
    r"\breels\b",
    r"\bshorts\b",
    r"\bstoryboard\b",
    r"\bsubtitle\b",
    r"\bdubbing\b",
    r"\blip[- ]?sync\b",
    r"\btalking[- ]?head\b",
    r"\bavatar\b",
    r"\bfilmmak(ing|er)\b",
    r"\bcamera[- ]control\b",
    r"\bsuper[- ]?resolution\b",
    r"\bimagesr\b",
    r"\bupscal(e|er|ing)\b",
    r"\bdavinci[- ]?resolve\b",
    r"\bmontage\b",
    r"\bhyperframes\b",
    r"\bautoclip\b",
    r"\beditkin\b",
    r"视频生成",
    r"视频剪辑",
    r"短剧",
    r"漫剧",
    r"分镜",
]

# GitHub Search queries for AI video generation & editing track
GITHUB_VIDEO_SEARCH_QUERIES = [
    "ai video editor OR video agent stars:>150",
    "text-to-video OR image-to-video OR video generation ai stars:>200",
    "ffmpeg mcp OR ffmpeg skill OR remotion ai video stars:>100",
]

# Hacker News AI filter keywords
HN_AI_KEYWORDS = [
    r"\bai\b",
    r"\bllm\b",
    r"\bllms\b",
    r"\bagent\b",
    r"\bagents\b",
    r"\bmodel\b",
    r"\bmodels\b",
    r"\bopenai\b",
    r"\banthropic\b",
    r"\bclaude\b",
    r"\bgemini\b",
    r"\bmistral\b",
    r"\bdeepseek\b",
    r"\bqwen\b",
    r"\bminimax\b",
    r"\bllama\b",
    r"\bgemma\b",
    r"\bhugging ?face\b",
    r"\bdiffusion\b",
    r"\bquantiz\w*\b",
    r"\binference\b",
    r"\btraining\b",
    r"\btransformer\b",
    r"\bmachine learning\b",
    r"\bneural\b",
    r"\bgpu\b",
    r"\bnvidia\b",
    r"\bcoding agent\b",
    r"\bmcp\b",
    r"\bvibe coding\b",
    r"\brobot(ics)?\b",
    r"\bopen[- ]weights?\b",
]
