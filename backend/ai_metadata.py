"""
ClipForge AI Script & Metadata Generator.

Generates:
1. Spoken narration scripts for Mode B (Parkour/Facts/Motivation) and Mode C (Reddit/Stories).
2. YouTube Shorts metadata: high-CTR title, concise description, safe hashtags, tags, and attribution.
3. Supports Google Gemini API, OpenAI API, and an offline curated generator (zero API key needed).
"""

from __future__ import annotations

import json
import logging
import random
import re
from typing import Any, Dict, List, Optional

import requests

logger = logging.getLogger(__name__)

# Curated offline templates for instant, zero-cost generation
OFFLINE_FACTS_SCRIPTS = [
    (
        "Did you know that honey never spoils? Archaeologists have found 3,000-year-old jars of honey "
        "in ancient Egyptian tombs that are still completely edible! The secret is its low moisture and "
        "natural high acidity, making it impossible for bacteria to survive. Next time you open a jar, "
        "you might literally be tasting history!"
    ),
    (
        "Scientists discovered that octopuses actually have three hearts and blue blood! Two hearts pump blood "
        "to the gills, while the third circulates it to the rest of the body. Even crazier, two-thirds of an "
        "octopus's neurons reside in its arms, meaning each tentacle can touch, taste, and think independently!"
    ),
    (
        "Bananas are technically berries, but strawberries are not! Botanically, a berry must come from a single "
        "flower with one ovary and have seeds inside. That means avocados, watermelons, and bananas qualify as berries, "
        "while strawberries and raspberries are just aggregate fruits pretending to be berries!"
    ),
]

OFFLINE_MOTIVATIONAL_SCRIPTS = [
    (
        "The hardest part of any journey is the first step, but the second hardest part is continuing when nobody "
        "is clapping for you. Champions are not made under the spotlight. They are made at 5 AM in the dark, doing "
        "the repetitive work that nobody else wants to do. Keep going. Your future self is watching."
    ),
    (
        "If you want something you never had, you have to do something you have never done. Discomfort is the price "
        "of admission to a meaningful life. Don't wait for motivation to hit you; action creates momentum, and momentum "
        "creates motivation. Take the leap today."
    ),
]

OFFLINE_REDDIT_STORIES = [
    (
        "AITA for refusing to give up my first-class seat to a bride on her wedding day? I booked my flight three months "
        "in advance using my hard-earned airline miles. Halfway through boarding, a woman in a bridal veil approached me and "
        "demanded I swap with her middle seat in coach because it was her special day. When I politely declined, the entire row "
        "started glaring at me. But here is the twist: her groom whispered thank you to me as he walked past!"
    ),
    (
        "Today I realized my boss has been using my own automated spreadsheet to present our department metrics to the CEO. "
        "He took full credit for six months. So this morning, I quietly removed my macro and replaced it with a simple button that "
        "says 'Please ask developer for access'. The meeting started ten minutes ago, and my phone is blowing up!"
    ),
]


def estimate_target_word_count(duration_seconds: int) -> int:
    """Natural speaking rate is ~2.3 words per second (130-150 wpm)."""
    return max(20, int(duration_seconds * 2.3))


# ---------------------------------------------------------------------------
# Script Generation
# ---------------------------------------------------------------------------

def generate_script(
    mode: str,
    topic: str = "",
    target_duration: int = 30,
    provider: str = "offline",
    api_key: Optional[str] = None,
) -> str:
    """Generate a spoken script tailored to the requested mode and duration."""
    target_words = estimate_target_word_count(target_duration)

    # Try LLM if configured
    if api_key and provider == "gemini":
        try:
            return _generate_script_gemini(mode, topic, target_words, api_key)
        except Exception as e:
            logger.warning("Gemini script generation failed (%s). Falling back to offline engine.", e)

    elif api_key and provider == "openai":
        try:
            return _generate_script_openai(mode, topic, target_words, api_key)
        except Exception as e:
            logger.warning("OpenAI script generation failed (%s). Falling back to offline engine.", e)

    # Offline Fallback Generator
    return _generate_script_offline(mode, topic, target_words)


def _generate_script_gemini(mode: str, topic: str, target_words: int, api_key: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={api_key}"
    prompt = (
        f"You are a viral YouTube Shorts scriptwriter. Write an engaging, fast-paced narration script for a YouTube Short.\n"
        f"Mode: {mode}\n"
        f"Topic / Theme: {topic or 'Amazing Mind-Blowing Facts'}\n"
        f"Target word count: strictly around {target_words} words (approx {target_words // 2.3:.0f} seconds spoken).\n"
        f"Rules:\n"
        f"- Start immediately with an irresistible 3-second hook.\n"
        f"- No filler, no intro music cues, no brackets, no stage directions.\n"
        f"- Spoken text only, ready for text-to-speech.\n"
        f"- Keep sentences short and punchy for mobile audio."
    )
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    resp = requests.post(url, json=payload, timeout=20)
    if resp.status_code == 200:
        data = resp.json()
        candidates = data.get("candidates", [])
        if candidates:
            text = candidates[0]["content"]["parts"][0]["text"].strip()
            # Clean out any stage directions like [Music] or (Narrator:)
            return re.sub(r"\[.*?\]|\(.*?\)", "", text).strip()
    raise RuntimeError(f"Gemini API returned status {resp.status_code}: {resp.text}")


def _generate_script_openai(mode: str, topic: str, target_words: int, api_key: str) -> str:
    url = "https://api.openai.com/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    prompt = (
        f"Write a viral YouTube Short spoken narration script. "
        f"Mode: {mode}. Topic: {topic or 'Mindblowing Psychology'}. "
        f"Target words: ~{target_words} words. "
        f"Strictly plain spoken text only. No stage directions or brackets."
    )
    payload = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.8,
    }
    resp = requests.post(url, json=payload, headers=headers, timeout=20)
    if resp.status_code == 200:
        text = resp.json()["choices"][0]["message"]["content"].strip()
        return re.sub(r"\[.*?\]|\(.*?\)", "", text).strip()
    raise RuntimeError(f"OpenAI API returned status {resp.status_code}: {resp.text}")


def _generate_script_offline(mode: str, topic: str, target_words: int) -> str:
    """Returns curated viral scripts tailored to the requested mode."""
    if mode == "reddit":
        script = random.choice(OFFLINE_REDDIT_STORIES)
    elif "motivat" in topic.lower() or mode == "motivation":
        script = random.choice(OFFLINE_MOTIVATIONAL_SCRIPTS)
    else:
        script = random.choice(OFFLINE_FACTS_SCRIPTS)

    if topic and topic.strip():
        # Inject topic context if provided
        script = f"Here is something crazy about {topic.strip()}. {script}"

    # Trim or adapt to target words if needed
    words = script.split()
    if len(words) > target_words + 15:
        # Cut at sentence boundary
        trimmed = " ".join(words[: target_words + 5])
        last_period = max(trimmed.rfind("."), trimmed.rfind("!"), trimmed.rfind("?"))
        if last_period != -1:
            return trimmed[: last_period + 1]
    return script


# ---------------------------------------------------------------------------
# YouTube Metadata Generation (Title, Description, Hashtags)
# ---------------------------------------------------------------------------

def generate_metadata(
    content_text: str,
    mode: str,
    source_url: str = "",
    license_info: str = "",
    attribution: str = "",
    provider: str = "offline",
    api_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate YouTube title, description, tags, hashtags, and summary."""
    if api_key and provider == "gemini":
        try:
            return _generate_metadata_gemini(content_text, mode, source_url, license_info, attribution, api_key)
        except Exception as e:
            logger.warning("Gemini metadata generation failed (%s). Using offline generator.", e)

    return _generate_metadata_offline(content_text, mode, source_url, license_info, attribution)


def _generate_metadata_gemini(
    content_text: str,
    mode: str,
    source_url: str,
    license_info: str,
    attribution: str,
    api_key: str,
) -> Dict[str, Any]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={api_key}"
    prompt = (
        f"You are a YouTube Shorts metadata specialist. Based on this video script/transcript:\n"
        f"\"\"\"{content_text[:600]}\"\"\"\n\n"
        f"Generate optimized YouTube Shorts metadata in strict JSON format with keys:\n"
        f"- title: Catchy, engaging title under 55 characters (no clickbait spam, includes emotional hook)\n"
        f"- description: 2-3 sentence engaging summary\n"
        f"- hashtags: list of 4-6 relevant hashtags starting with # (e.g. ['#shorts', '#viral'])\n"
        f"- tags: comma-separated list of 8 search keywords\n"
        f"- summary: 1-sentence synopsis"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    resp = requests.post(url, json=payload, timeout=20)
    if resp.status_code == 200:
        data = resp.json()
        raw_json = data["candidates"][0]["content"]["parts"][0]["text"]
        result = json.loads(raw_json)

        # Append licensing and attribution to description
        desc_parts = [result.get("description", "")]
        if attribution:
            desc_parts.append(f"Footage / Source Attribution: {attribution}")
        if source_url:
            desc_parts.append(f"Original source: {source_url}")
        if license_info:
            desc_parts.append(f"License: {license_info}")
        desc_parts.append("\n" + " ".join(result.get("hashtags", ["#shorts", "#viral"])))

        result["description"] = "\n\n".join(desc_parts)
        return result
    raise RuntimeError(f"Gemini API metadata failed: {resp.status_code}")


def _generate_metadata_offline(
    content_text: str,
    mode: str,
    source_url: str,
    license_info: str,
    attribution: str,
) -> Dict[str, Any]:
    """Generates engaging, non-repetitive metadata using heuristics."""
    clean_words = [w for w in re.findall(r"\b\w+\b", content_text) if len(w) > 3]
    key_topic = clean_words[0].capitalize() if clean_words else "Moments"

    if mode == "reddit":
        titles = [
            f"You Won't Believe What Happened... 🤯",
            f"Was I Really Wrong For This? 🤔",
            f"The Craziest Revenge Story Ever 😱",
            f"This Took An Unexpected Turn! 😳",
        ]
        hashtags = ["#shorts", "#reddit", "#storytime", "#aita", "#viral"]
        tags = "reddit stories, askreddit, viral story, storytime, funny, drama"
    elif mode == "parkour":
        titles = [
            f"This Will Change How You Think 🧠",
            f"Crazy Facts You Never Knew! 🤯",
            f"Don't Ignore This Advice Today 🔥",
            f"Mind-Blowing Truth Revealed ⚡",
        ]
        hashtags = ["#shorts", "#facts", "#satisfying", "#parkour", "#mindblowing"]
        tags = "facts, mindblowing facts, satisfying, parkour gameplay, motivation"
    else:
        titles = [
            f"Unbelievable Stream Moment! 💥",
            f"The Best Highlight Of The Day 😂",
            f"Everyone Missed This Detail... 👀",
            f"Instant Karma On Stream! 🎯",
        ]
        hashtags = ["#shorts", "#streamer", "#clips", "#funny", "#gaming"]
        tags = "streamer clips, funny moments, gaming highlights, twitch, viral"

    title = random.choice(titles)
    summary = f"Watch this incredible {mode} short featuring {key_topic}."

    desc_lines = [
        summary,
        "Subscribe for daily vertical shorts!",
    ]
    if attribution:
        desc_lines.append(f"Credit / Attribution: {attribution}")
    if source_url:
        desc_lines.append(f"Source: {source_url}")
    if license_info:
        desc_lines.append(f"Usage License: {license_info}")
    desc_lines.append("\n" + " ".join(hashtags))

    return {
        "title": title,
        "description": "\n\n".join(desc_lines),
        "hashtags": hashtags,
        "tags": tags,
        "summary": summary,
    }
