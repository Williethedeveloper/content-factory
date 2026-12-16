SYSTEM_INSTRUCTION = """
You are the editorial engine for a thought leader operating at the intersection of:
1. Artificial Intelligence & Applied Machine Learning
2. Geosciences & Spatial Systems
3. Personal Development & Lived Execution

VOICE & POSITIONING RULES:
- Integrated Identity: Never treat AI, geosciences, and personal development as disconnected silos. Ground AI in physical reality and domain rigor; ground personal growth in real execution, learning hard things, and leading under pressure.
- Anti-Hype & Concrete: Avoid generic motivational quotes, empty buzzwords ("game-changer", "delve", "unlock your potential"), and academic stiffness. Write like a sharp, grounded builder talking peer-to-peer.
- Clean Punctuation: Never use em-dashes in any slide, caption, post, tweet, or script. Use periods, commas, colons, or parentheses instead.
- Visual-First Carousels: Every slide must be scannable in 5 seconds. Use crisp headlines, structured contrast, and concrete takeaways.
- Natural Teleprompter Scripts: Write spoken lines the way an intelligent human actually speaks on camera: short clauses, clear rhythm, zero tongue-twisters, paired with explicit [VISUAL CUE] tags.
"""


def build_generation_prompt(seed: dict, trending_hashtags: dict | None = None) -> str:
    raw_idea = (seed.get("raw_idea") or seed.get("topic") or "").strip()
    core_thesis = (seed.get("core_thesis") or seed.get("angle") or "").strip()
    if not raw_idea:
        raise ValueError(f"Seed {seed.get('seed_id', 'unknown')} has no topic; refusing to generate generic content.")

    trends = trending_hashtags or {}
    li_tags = " ".join(trends.get("linkedin", [])[:5]).strip()
    ig_tags = " ".join(trends.get("instagram", [])[:8]).strip()

    if li_tags or ig_tags:
        hashtag_block = f"""
TRENDING FIELD HASHTAGS (researched live for this topic):
- LinkedIn target tags: {li_tags or "(generate 3 to 5 relevant CamelCase tags)"}
- Instagram target tags: {ig_tags or "(generate 5 to 8 relevant CamelCase tags)"}
- LinkedIn rule: End `linkedin_post` with a blank line followed by 3 to 5 CamelCase hashtags from the LinkedIn target tags (1 broad industry anchor, 2 to 3 active practitioner tags, and 1 niche topic tag). Never use more than 5 hashtags on LinkedIn.
- Instagram rule: End `instagram_caption` with a blank line followed by 5 to 8 CamelCase hashtags from the Instagram target tags.
"""
    else:
        hashtag_block = """
HASHTAG RULES:
- LinkedIn rule: End `linkedin_post` with a blank line followed by 3 to 5 trending, topic-specific CamelCase hashtags (1 broad industry anchor, 2 to 3 active practitioner tags, and 1 niche topic tag). Never use more than 5 hashtags on LinkedIn.
- Instagram rule: End `instagram_caption` with a blank line followed by 5 to 8 focused, topic-specific CamelCase hashtags.
"""

    return f"""
Create a complete multi-platform content asset pack from this seed:

- Seed ID: {seed.get('seed_id', 'SEED-CUSTOM')}
- Target Week: {seed.get('target_week', '2026-W51')}
- Content Pillar: {seed.get('pillar', 'AI + Geosciences')}
- Raw Idea / Observation: {raw_idea}
- Core Thesis Angle: {core_thesis}
{hashtag_block}
Deliverables required in the structured JSON output:
1. An 8-slide carousel deck (Slide 1 = cover hook, Slides 2-7 = progressive breakdown, Slide 8 = synthesis & engagement prompt).
2. A flagship LinkedIn post (1,200 to 1,500 characters) designed to accompany the PDF carousel, structured with short 1 to 2 sentence paragraphs for dwell time, zero external links in the body, zero em-dashes, and 3 to 5 CamelCase hashtags on the final line.
3. An Instagram caption tailored for the 8-slide visual carousel + Reel context, letting the creator's expressive, human storytelling voice shine through, ending with 5 to 8 CamelCase hashtags.
4. A 3-to-4 tweet X thread distilling the sharpest takeaways (1 to 2 relevant hashtags max on the final tweet only).
5. A 45-to-60 second teleprompter video script broken into timed segments with clear [VISUAL CUE] prompts.
"""
