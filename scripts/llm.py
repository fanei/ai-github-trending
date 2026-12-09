"""Optional LLM summarization (Gemini / OpenAI) with deterministic fallback."""

from __future__ import annotations

import json
import os
import re
import urllib.request
from typing import Any

from config import HTTP_TIMEOUT


def _has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text or ""))


def _call_gemini(prompt: str, api_key: str) -> str:
    model = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.3,
            "responseMimeType": "application/json",
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT * 2) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    candidates = data.get("candidates") or []
    parts = (candidates[0].get("content") or {}).get("parts") or []
    return "".join(str(p.get("text") or "") for p in parts)


def _call_openai(prompt: str, api_key: str) -> str:
    base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    url = f"{base_url}/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.3,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": "You are a concise Chinese technical editor for an AI open-source trending report. Always respond with valid JSON.",
            },
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT * 2) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    choices = data.get("choices") or []
    return str(((choices[0].get("message") or {}).get("content")) or "")


def call_llm_json(prompt: str) -> dict[str, Any] | None:
    """Invoke Gemini or OpenAI if API key is configured; return parsed JSON or None."""
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    openai_key = os.environ.get("OPENAI_API_KEY", "").strip()

    if not gemini_key and not openai_key:
        return None

    raw = ""
    if gemini_key:
        try:
            raw = _call_gemini(prompt, gemini_key)
        except Exception as exc:
            print(f"[warn] Gemini API failed, checking fallback: {exc}")
            raw = ""

    if not raw and openai_key:
        try:
            raw = _call_openai(prompt, openai_key)
        except Exception as exc:
            print(f"[warn] OpenAI API failed, using metadata fallback: {exc}")
            raw = ""

    if not raw:
        return None

    # Strip markdown code fences if present
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.S)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except Exception as exc:
        print(f"[warn] Failed to parse LLM JSON output: {exc}")
        return None


def summarize_daily_with_llm(items_for_llm: list[dict[str, Any]], stats: dict[str, Any]) -> dict[str, Any] | None:
    """Generate concise Chinese summaries and daily overview via LLM if available."""
    if not items_for_llm:
        return None

    prompt = (
        "请将以下今日 AI 开源热榜条目整理为简洁、专业、准确的中文总结，并返回 JSON：\n"
        "格式要求：\n"
        "{\n"
        '  "overview": "150字以内的今日增量总览（点出新晋代表项目、星数异动/里程碑、HN/论文与🎬视频赛道亮点）",\n'
        '  "subtitle": "一句话副标题（约60字，用于首页与README摘要）",\n'
        '  "summaries": {"条目id": "20-45字中文简介（保留关键技术名词与数字）"}\n'
        "}\n\n"
        f"今日统计：{json.dumps(stats, ensure_ascii=False)}\n"
        f"条目列表：{json.dumps(items_for_llm[:55], ensure_ascii=False)}"
    )
    return call_llm_json(prompt)


def summarize_weekly_with_llm(context: dict[str, Any]) -> dict[str, Any] | None:
    """Generate weekly trend themes, overview, and item summaries via LLM if available."""
    prompt = (
        "请基于以下本周 AI 开源热榜汇总数据，生成周报核心分析，并返回 JSON：\n"
        "格式要求：\n"
        "{\n"
        '  "overview": "180字以内的本周趋势概览",\n'
        '  "subtitle": "一句话周报副标题（约60字）",\n'
        '  "trends": [\n'
        '    {"title": "核心方向标题", "detail": "80字以内具体趋势与代表项目"}\n'
        "  ],\n"
        '  "summaries": {"条目id": "20-45字中文简介"}\n'
        "}\n\n"
        f"本周数据：{json.dumps(context, ensure_ascii=False)}"
    )
    return call_llm_json(prompt)


def fallback_summary(raw_desc: str, default_text: str) -> str:
    """Build a clean fallback summary from metadata when no LLM key is available."""
    desc = re.sub(r"\s+", " ", (raw_desc or "")).strip()
    if not desc:
        return default_text
    if len(desc) > 140:
        desc = desc[:137].rstrip() + "..."
    if _has_cjk(desc):
        return desc
    return desc
