from typing import List, Literal
from pydantic import BaseModel, Field


class CarouselSlide(BaseModel):
    slide_number: int = Field(description="1-based slide index from 1 to 8.")
    slide_type: Literal["cover", "insight", "cta"] = Field(
        description="Use 'cover' for slide 1, 'insight' for slides 2-7, and 'cta' for slide 8."
    )
    eyebrow: str = Field(
        description="Short uppercase kicker label (2-4 words, e.g., '01 // THE BOTTLENECK')."
    )
    headline: str = Field(
        description="Punchy slide headline (max 10 words). Crisp, scannable, zero fluff."
    )
    body: str = Field(
        description="Core slide explanation (25-45 words). Clear, concrete, peer-level insight."
    )
    key_takeaway: str = Field(
        description="One highlighted synthesis line or rule of thumb (max 14 words)."
    )


class VideoSegment(BaseModel):
    timestamp_hint: str = Field(description="Approximate time range, e.g., '0:00 - 0:12'.")
    visual_cue: str = Field(
        description="Specific visual instruction, e.g., '[FACE TO CAMERA]' or '[SHOW SLIDE 03 DIAGRAM]'."
    )
    spoken_line: str = Field(
        description="Natural, conversational teleprompter line meant to be read aloud smoothly."
    )


class ContentAssetPack(BaseModel):
    hook_title: str = Field(description="Primary scroll-stopping hook sentence.")
    slug: str = Field(description="Filesystem-safe kebab-case slug, max 40 chars.")
    linkedin_post: str = Field(
        description=(
            "Complete LinkedIn post (180-280 words). Strong 2-line opening hook, short readable "
            "paragraphs, concrete technical/lived insight, and a thoughtful discussion question at the end."
        )
    )
    carousel_slides: List[CarouselSlide] = Field(
        description="Exactly 8 cohesive slides (1 cover, 6 insight slides, 1 summary/CTA slide)."
    )
    instagram_caption: str = Field(
        description=(
            "Warm, expressive Instagram caption (120-200 words) that bridges the technical or systems "
            "lesson with human storytelling, plus 5-8 targeted hashtags at the bottom."
        )
    )
    x_thread: List[str] = Field(
        description="3 to 4 punchy tweets (each under 260 characters) distilling the core thesis."
    )
    video_script_segments: List[VideoSegment] = Field(
        description="4 to 6 segments totaling ~45-60 seconds (~115-135 spoken words total)."
    )
