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
    cleaned_topic = topic.strip() if topic else ""
    # If the user pasted a complete custom script (e.g. 15+ words), use it directly!
    if len(cleaned_topic.split()) >= 15 and ("." in cleaned_topic or "!" in cleaned_topic or "?" in cleaned_topic):
        logger.info("User provided custom script text (%d words). Using directly.", len(cleaned_topic.split()))
        return cleaned_topic

    target_words = estimate_target_word_count(target_duration)

    # Try LLM if configured
    if api_key and provider == "gemini":
        try:
            return _generate_script_gemini(mode, cleaned_topic, target_words, api_key)
        except Exception as e:
            logger.warning("Gemini script generation failed (%s). Falling back to offline engine.", e)

    elif api_key and provider == "openai":
        try:
            return _generate_script_openai(mode, cleaned_topic, target_words, api_key)
        except Exception as e:
            logger.warning("OpenAI script generation failed (%s). Falling back to offline engine.", e)

    # Offline Fallback Generator
    return _generate_script_offline(mode, cleaned_topic, target_words)


def _generate_script_gemini(mode: str, topic: str, target_words: int, api_key: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={api_key}"
    if mode == "reddit":
        instruction = (
            "You are a master storyteller for viral YouTube Shorts. Write a compelling, first-person Reddit story narration "
            "(drama, dilemma, crazy confession, or relatable situation)."
        )
    else:
        instruction = (
            "You are a viral YouTube Shorts scriptwriter. Write an engaging, fast-paced spoken narration that will play "
            "over satisfying background video.\n"
            "CRITICAL: Do NOT talk about parkour, jumps, obstacles, stunts, Minecraft, or video games unless the topic specifically asks for them! "
            "The footage is only background eye-candy. The entire narration must focus 100% on the user's requested theme/topic."
        )

    prompt = (
        f"{instruction}\n"
        f"Topic / Theme: {topic or 'Amazing Mind-Blowing Facts'}\n"
        f"Target word count: strictly around {target_words} words (approx {target_words // 2.3:.0f} seconds spoken).\n"
        f"Rules:\n"
        f"- Start immediately with an irresistible 3-second hook.\n"
        f"- No filler, no intro music cues, no brackets, no stage directions, no narrator labels.\n"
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
            return re.sub(r"\[.*?\]|\(.*?\)", "", text).strip()
    raise RuntimeError(f"Gemini API returned status {resp.status_code}: {resp.text}")


def _generate_script_openai(mode: str, topic: str, target_words: int, api_key: str) -> str:
    url = "https://api.openai.com/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    if mode == "reddit":
        system_instruction = (
            "You are a master storyteller for viral YouTube Shorts. Write a compelling, first-person narration of a "
            "Reddit dilemma, confession, or crazy experience. Spoken text only. No brackets or stage directions."
        )
    else:
        system_instruction = (
            "You are a viral YouTube Shorts scriptwriter. Write an engaging, fast-paced spoken narration that will play "
            "over satisfying background visuals.\n"
            "CRITICAL: Do NOT talk about parkour, jumps, obstacles, stunts, Minecraft, or video games unless the topic explicitly asks for them! "
            "The footage is purely background visual. The entire narration must focus 100% on the user's requested theme/topic.\n"
            "Write plain spoken text only. No brackets, no stage directions, no labels."
        )

    user_prompt = (
        f"Topic / Theme: '{topic or 'Mind-Blowing Facts'}'\n"
        f"Target length: strictly around {target_words} spoken words.\n"
        f"Start immediately with a killer 3-second hook that stops people from scrolling, followed by punchy, entertaining delivery."
    )

    payload = {
        "model": "gpt-4o-mini",
        "messages": [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.85,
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

def _trim_to_boundary(text: str, max_len: int) -> str:
    """Trim a title string cleanly to max_len at word or sentence boundary."""
    cleaned = text.strip()
    if len(cleaned) <= max_len:
        return cleaned
    cutoff = max(10, max_len - 3)
    trimmed = cleaned[:cutoff]
    last_space = trimmed.rfind(" ")
    if last_space > 15:
        trimmed = trimmed[:last_space].rstrip(".,!?:;-")
    return f"{trimmed}..."


def extract_context_hashtags(
    content_text: str = "",
    mode: str = "",
    count: int = 4,
) -> List[str]:
    """
    Derive 3-4 relevant, high-velocity YouTube Shorts hashtags based on content keywords and mode.
    Always includes #Shorts as the primary hashtag.
    """
    text_lower = (content_text or "").lower()

    # Priority hashtags mapped to detected keywords
    matched: List[str] = ["#Shorts"]

    # Game-specific detection
    if "gta" in text_lower or "grand theft auto" in text_lower:
        matched.append("#GTA6")
        matched.append("#Gaming")
    elif "minecraft" in text_lower:
        matched.append("#Minecraft")
        matched.append("#Gaming")
    elif "roblox" in text_lower:
        matched.append("#Roblox")
        matched.append("#Gaming")
    elif "fortnite" in text_lower:
        matched.append("#Fortnite")
        matched.append("#Gaming")
    elif "cod" in text_lower or "warzone" in text_lower or "call of duty" in text_lower:
        matched.append("#CallOfDuty")
        matched.append("#Gaming")
    elif "parkour" in text_lower:
        matched.append("#Parkour")
        matched.append("#Gaming")
    elif any(k in text_lower for k in ["game", "gameplay", "gaming", "play", "clutch"]):
        matched.append("#Gaming")

    # Story & Reddit detection
    if mode == "reddit" or any(k in text_lower for k in ["reddit", "aita", "tifu", "askreddit"]):
        matched.append("#StoryTime")
        matched.append("#Reddit")
    elif "story" in text_lower or "confession" in text_lower:
        matched.append("#StoryTime")

    # Facts & Knowledge
    if any(k in text_lower for k in ["fact", "facts", "did you know", "science", "history", "ancient"]):
        matched.append("#Facts")
        matched.append("#MindBlowing")

    # Funny / Comedy
    if any(k in text_lower for k in ["funny", "laugh", "hilarious", "comedy", "lol", "lmao", "haha", "meme"]):
        matched.append("#Funny")
        matched.append("#Comedy")

    # Streamer / Clips
    if mode == "streamer" or any(k in text_lower for k in ["stream", "twitch", "clip", "highlight"]):
        matched.append("#Clips")
        matched.append("#Streamer")

    # Motivation
    if any(k in text_lower for k in ["motivation", "mindset", "gym", "discipline", "champion"]):
        matched.append("#Motivation")

    # Story Maker mode (parkour / reddit) MUST always include #Roblox
    if mode in ("parkour", "reddit", "story") or "story" in (mode or "").lower():
        matched.append("#Roblox")

    # Mode-based fallbacks
    if mode == "reddit":
        matched.extend(["#Roblox", "#StoryTime", "#Reddit", "#Viral"])
    elif mode == "parkour":
        matched.extend(["#Roblox", "#Gaming", "#Parkour", "#Viral"])
    elif mode == "streamer":
        matched.extend(["#Gaming", "#Clips", "#Viral"])

    # High-velocity universal viral discovery tags
    matched.extend(["#Viral", "#FYP", "#Trending"])

    # Deduplicate while preserving order & clean casing
    seen = set()
    result = []
    for tag in matched:
        clean_tag = tag.strip()
        if not clean_tag.startswith("#"):
            clean_tag = f"#{clean_tag}"
        tag_lower = clean_tag.lower()
        if tag_lower not in seen:
            seen.add(tag_lower)
            result.append(clean_tag)
        if len(result) >= count:
            break

    return result[:count]


def format_shorts_title(
    raw_title: str,
    content_text: str = "",
    mode: str = "",
    extra_hashtags: Optional[List[str]] = None,
    target_count: int = 4,
) -> str:
    """
    Format a YouTube Shorts title to ensure it includes around 3-4 relevant hashtags
    while strictly staying within YouTube's 100-character limit.
    """
    title_str = (raw_title or "").strip()

    # 1. Extract existing hashtags in raw_title
    existing_tags = re.findall(r"#[A-Za-z0-9_]+", title_str)

    # Clean base title by removing existing hashtags and trailing dividers
    clean_base = re.sub(r"#[A-Za-z0-9_]+", "", title_str).strip()
    clean_base = re.sub(r"\s+", " ", clean_base).strip(" -|:")
    if not clean_base:
        clean_base = "Viral Short"

    canonical_map = {
        "#shorts": "#Shorts",
        "#roblox": "#Roblox",
        "#gta": "#GTA",
        "#gta6": "#GTA6",
        "#gaming": "#Gaming",
        "#storytime": "#StoryTime",
        "#reddit": "#Reddit",
        "#parkour": "#Parkour",
        "#viral": "#Viral",
        "#fyp": "#FYP",
        "#trending": "#Trending",
        "#mindblowing": "#MindBlowing",
        "#facts": "#Facts",
        "#funny": "#Funny",
        "#comedy": "#Comedy",
        "#clips": "#Clips",
        "#streamer": "#Streamer",
        "#relatable": "#Relatable",
        "#motivation": "#Motivation",
    }

    tags_pool: List[str] = ["#Shorts"]
    is_story_maker = mode in ("parkour", "reddit", "story") or "story" in (mode or "").lower()
    if is_story_maker:
        tags_pool.append("#Roblox")

    for t in existing_tags:
        tags_pool.append(canonical_map.get(t.lower(), t))
    if extra_hashtags:
        for t in extra_hashtags:
            tags_pool.append(canonical_map.get(t.lower(), t))

    # Add contextual tags based on clean_base and content_text
    context_tags = extract_context_hashtags(
        content_text=f"{clean_base} {content_text}",
        mode=mode,
        count=6,
    )
    tags_pool.extend(context_tags)
    tags_pool.extend(["#Viral", "#FYP", "#Trending"])

    # Deduplicate while preserving order & casing
    seen_tags = set()
    unique_tags: List[str] = []
    for t in tags_pool:
        t_clean = t.strip()
        if not t_clean.startswith("#"):
            t_clean = f"#{t_clean}"
        t_clean = canonical_map.get(t_clean.lower(), t_clean)
        t_low = t_clean.lower()
        if t_low not in seen_tags:
            seen_tags.add(t_low)
            unique_tags.append(t_clean)

    # Aim for 3-4 hashtags (try 4 first, fall back to 3 if character budget is tight)
    target_tags_4 = unique_tags[:4] if len(unique_tags) >= 4 else unique_tags[:3]
    tags_str_4 = " ".join(target_tags_4)

    if len(clean_base) + 1 + len(tags_str_4) <= 100:
        return f"{clean_base} {tags_str_4}"

    max_base_len_4 = 100 - len(tags_str_4) - 1
    if max_base_len_4 >= 25:
        trimmed = _trim_to_boundary(clean_base, max_base_len_4)
        return f"{trimmed} {tags_str_4}"

    # If base title would be too short with 4 hashtags (<25 chars), fit with 3 hashtags
    target_tags_3 = unique_tags[:3]
    tags_str_3 = " ".join(target_tags_3)
    max_base_len_3 = 100 - len(tags_str_3) - 1
    trimmed = _trim_to_boundary(clean_base, max_base_len_3)
    return f"{trimmed} {tags_str_3}"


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
    elif api_key and provider == "openai":
        try:
            return _generate_metadata_openai(content_text, mode, source_url, license_info, attribution, api_key)
        except Exception as e:
            logger.warning("OpenAI metadata generation failed (%s). Using offline generator.", e)

    return _generate_metadata_offline(content_text, mode, source_url, license_info, attribution)


def _generate_metadata_openai(
    content_text: str,
    mode: str,
    source_url: str,
    license_info: str,
    attribution: str,
    api_key: str,
) -> Dict[str, Any]:
    url = "https://api.openai.com/v1/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    prompt = (
        f"You are a YouTube Shorts metadata specialist. Based on this video content/transcript:\n"
        f"\"\"\"{content_text[:600]}\"\"\"\n\n"
        f"Generate optimized YouTube Shorts metadata in strict JSON format with keys:\n"
        f"- title: Catchy, engaging title under 55 characters (relevant to content, includes emotional hook)\n"
        f"- description: Short, punchy 1-2 sentence hook under 120 characters describing the video (no long walls of text or filler)\n"
        f"- hashtags: list of 4-6 relevant hashtags starting with # (e.g. ['#Shorts', '#Gaming', '#Viral'])\n"
        f"- tags: comma-separated list of 8 search keywords\n"
        f"- summary: 1-sentence synopsis"
    )
    payload = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "temperature": 0.7,
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=20)
    if resp.status_code == 200:
        data = resp.json()
        raw_json = data["choices"][0]["message"]["content"]
        result = json.loads(raw_json)

        raw_title = result.get("title", "").strip()
        hashtags_list = result.get("hashtags", ["#Shorts", "#Viral", "#FYP"])
        if mode in ("parkour", "reddit", "story") or "story" in (mode or "").lower():
            if "#roblox" not in [h.lower() for h in hashtags_list]:
                hashtags_list.insert(1, "#Roblox")
        result["title"] = format_shorts_title(raw_title, content_text=content_text, mode=mode, extra_hashtags=hashtags_list)

        main_desc = result.get("description", "").strip()
        main_desc = re.sub(r"#[A-Za-z0-9_]+", "", main_desc).strip()
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", main_desc) if s.strip()]
        if sentences:
            hook = sentences[0]
            if len(sentences) > 1 and len(hook) + len(sentences[1]) < 110:
                hook = f"{hook} {sentences[1]}"
        else:
            hook = main_desc[:110]

        desc_hashtags = " ".join(hashtags_list[:5])
        result["description"] = f"{hook}\n\n{desc_hashtags}".strip()
        result["summary"] = hook
        return result
    raise RuntimeError(f"OpenAI API metadata failed: {resp.status_code}")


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
        f"- description: Short, punchy 1-2 sentence hook under 120 characters describing the video (no long walls of text or filler)\n"
        f"- hashtags: list of 4-6 relevant hashtags starting with # (e.g. ['#Shorts', '#Gaming', '#Viral'])\n"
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

        raw_title = result.get("title", "").strip()
        hashtags_list = result.get("hashtags", ["#Shorts", "#Viral", "#FYP"])
        if mode in ("parkour", "reddit", "story") or "story" in (mode or "").lower():
            if "#roblox" not in [h.lower() for h in hashtags_list]:
                hashtags_list.insert(1, "#Roblox")
        result["title"] = format_shorts_title(raw_title, content_text=content_text, mode=mode, extra_hashtags=hashtags_list)

        main_desc = result.get("description", "").strip()
        main_desc = re.sub(r"#[A-Za-z0-9_]+", "", main_desc).strip()
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", main_desc) if s.strip()]
        if sentences:
            hook = sentences[0]
            if len(sentences) > 1 and len(hook) + len(sentences[1]) < 110:
                hook = f"{hook} {sentences[1]}"
        else:
            hook = main_desc[:110]

        desc_hashtags = " ".join(hashtags_list[:5])
        result["description"] = f"{hook}\n\n{desc_hashtags}".strip()
        result["summary"] = hook
        return result
    raise RuntimeError(f"Gemini API metadata failed: {resp.status_code}")


def _generate_metadata_offline(
    content_text: str,
    mode: str,
    source_url: str,
    license_info: str,
    attribution: str,
) -> Dict[str, Any]:
    """Generates engaging, accurate metadata derived directly from the content with 3-4 hashtags in title and a short description."""
    trimmed = content_text.strip()
    clean_words = [w for w in re.findall(r"\b\w+\b", trimmed) if len(w) > 3]

    # Check if content_text is already a user-provided or candidate-selected title
    if 5 <= len(trimmed) <= 65 and "\n" not in trimmed and not trimmed.startswith("High-energy"):
        title_candidate = trimmed
    elif clean_words:
        # Extract a punchy hook from the opening sentence
        sentences = re.split(r"[.!?]+", trimmed)
        first_sentence = sentences[0].strip() if sentences else ""
        if 8 <= len(first_sentence) <= 50:
            title_candidate = f"{first_sentence.title()} 😱"
        else:
            first_few = clean_words[:5]
            title_candidate = f"{' '.join(first_few).title()}! 🔥"
    else:
        if mode == "reddit":
            title_candidate = "You Won't Believe What Happened... 🤯"
        elif mode == "parkour":
            title_candidate = "Crazy Facts You Never Knew! 🤯"
        else:
            title_candidate = "Insane Viral Stream Highlight! 🔥"

    if mode == "reddit":
        hashtags = ["#Shorts", "#Roblox", "#StoryTime", "#Reddit", "#Viral"]
        tags = "roblox, reddit stories, askreddit, viral story, storytime, funny, drama"
    elif mode == "parkour":
        if "parkour" in trimmed.lower() or "gameplay" in trimmed.lower():
            hashtags = ["#Shorts", "#Roblox", "#Gaming", "#Parkour", "#Viral"]
            tags = "roblox, parkour gameplay, satisfying, viral gaming, shorts"
        elif "gta" in trimmed.lower():
            hashtags = ["#Shorts", "#Roblox", "#GTA6", "#Gaming", "#Viral"]
            tags = "roblox, gta6, gaming, gta clips, shorts, viral"
        else:
            hashtags = ["#Shorts", "#Roblox", "#MindBlowing", "#Facts", "#Viral"]
            tags = "roblox, viral shorts, interesting, story, relatable, entertaining"
    else:
        hashtags = ["#Shorts", "#Gaming", "#Clips", "#Streamer", "#Viral"]
        tags = "streamer clips, funny moments, gaming highlights, twitch, viral"

    # Title formatting with around 3-4 hashtags within 100 chars
    title = format_shorts_title(title_candidate, content_text=trimmed, mode=mode, extra_hashtags=hashtags)

    # Short description: punchy 1-2 sentence hook under 120 characters + clean hashtags
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", trimmed) if s.strip()]
    if sentences:
        hook = sentences[0]
        if len(sentences) > 1 and len(hook) + len(sentences[1]) < 100:
            hook = f"{hook} {sentences[1]}"
    else:
        hook = trimmed[:90]

    if len(hook) > 120:
        words = hook.split()
        shortened = ""
        for w in words:
            if len(shortened) + len(w) + 1 <= 110:
                shortened = f"{shortened} {w}".strip()
            else:
                break
        hook = f"{shortened}..."

    desc_hashtags = " ".join(hashtags[:5])
    short_desc = f"{hook}\n\n{desc_hashtags}".strip()

    return {
        "title": title,
        "description": short_desc,
        "hashtags": hashtags,
        "tags": tags,
        "summary": hook,
    }
