import argparse
import os
import time
from dotenv import load_dotenv
from google import genai
from google.genai import types
from google.genai.errors import APIError

from prompts import SYSTEM_INSTRUCTION, build_generation_prompt
from schemas import ContentAssetPack
from render_assets import render_pack_to_disk
from cloud_storage import upload_pack_to_drive
from sheets_sync import (
    fetch_queued_seeds,
    push_generated_asset,
    fetch_approved_staging_rows,
    mark_staging_row_published,
)
from telegram_notifier import send_recording_prompt
from fallback_video import build_faceless_slide_reel
from social_publisher import dispatch_asset_everywhere

EXCLUDED_KEYWORDS = ("omni", "image", "audio", "tts", "exp")


def get_candidate_models(client: genai.Client) -> list[str]:
    configured = os.getenv("GEMINI_MODEL", "").strip()
    models = [
        m.name.replace("models/", "")
        for m in client.models.list()
        if "generateContent" in (m.supported_actions or [])
        and "flash" in m.name.lower()
        and not any(word in m.name.lower() for word in EXCLUDED_KEYWORDS)
    ]
    standard = sorted([m for m in models if "lite" not in m.lower()], reverse=True)
    lite = sorted([m for m in models if "lite" in m.lower()], reverse=True)
    ranked = standard + lite

    if configured:
        return [configured] + [m for m in ranked if m != configured]
    if not ranked:
        raise RuntimeError("No eligible text-generation Flash models found on this API key.")
    return ranked


def generate_content_pack(
    client: genai.Client, candidate_models: list[str], seed: dict
) -> tuple[ContentAssetPack, str]:
    prompt = build_generation_prompt(seed)
    last_err = None

    for model_name in candidate_models:
        for attempt in range(1, 4):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_INSTRUCTION,
                        response_mime_type="application/json",
                        response_schema=ContentAssetPack,
                        temperature=0.7,
                    ),
                )
                return response.parsed, model_name
            except APIError as e:
                if e.code in (429, 500, 502, 503, 504):
                    last_err = e
                    wait_sec = 4 * attempt
                    print(
                        f"[Retry/Fallback] {model_name} returned HTTP {e.code} "
                        f"(attempt {attempt}/3). Waiting {wait_sec}s..."
                    )
                    time.sleep(wait_sec)
                    continue
                raise
        print(f"[Model Fallback] Switching away from {model_name} after repeated transient errors...")

    raise RuntimeError(f"All candidate Gemini models were temporarily unavailable. Last error: {last_err}")


def process_approved_sheet_rows():
    approved_rows = fetch_approved_staging_rows()
    if not approved_rows:
        print("[Publish Gate] No rows marked 'Approved' in Staging_Review_Hub.")
        return

    print(f"[Publish Gate] Found {len(approved_rows)} 'Approved' asset(s) to dispatch...")
    for item in approved_rows:
        payload = {
            "asset_id": item["asset_id"],
            "seed_id": item["seed_id"],
            "target_week": item["target_week"],
            "pillar": item["pillar"],
            "hook_title": item["hook_title"],
            "linkedin_post": item["linkedin_post"],
            "instagram_caption": item["instagram_caption"],
            "x_thread": item["x_thread"],
            "pdf_path": item["pdf_ref"] if os.path.exists(item["pdf_ref"]) else "",
            "pdf_url": item["pdf_ref"] if item["pdf_ref"].startswith("http") else "",
            "slide_direct_urls": [],
        }
        dispatch_asset_everywhere(payload)
        mark_staging_row_published(item["row_idx"])
        print(f"[Publish Gate] Marked {item['asset_id']} as Published.")


def main():
    load_dotenv()
    parser = argparse.ArgumentParser(description="Run Cloud Thought Leadership Content Factory")
    parser.add_argument("--local", action="store_true", help="Use sample_seeds.json instead of Google Sheets")
    parser.add_argument("--fallback-video", action="store_true", help="Auto-build faceless TTS slide Reel via FFmpeg")
    parser.add_argument("--no-publish", action="store_true", help="Generate drafts only without publishing")
    parser.add_argument("--publish-approved-only", action="store_true", help="Only publish rows marked Approved in Sheet")
    args = parser.parse_args()

    if args.publish_approved_only:
        process_approved_sheet_rows()
        return

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY in environment / .env.")

    client = genai.Client(api_key=api_key)
    candidate_models = get_candidate_models(client)
    print(f"Candidate Gemini models ({len(candidate_models)} available)")

    author_name = os.getenv("AUTHOR_NAME", "Williams Adaji-Agbane")
    author_handle = os.getenv("AUTHOR_HANDLE", "@williamsadaji")
    publish_mode = os.getenv("PUBLISH_MODE", "approval_gated").strip().lower()

    seeds = fetch_queued_seeds(use_local=args.local)
    if seeds:
        print(f"Found {len(seeds)} queued seed(s). Starting generation...")
        for idx, seed in enumerate(seeds):
            print(f"\n--- Processing {seed.get('seed_id')}: {seed.get('pillar')} ---")
            pack, used_model = generate_content_pack(client, candidate_models, seed)
            print(f"[Generated] Built pack using {used_model}")
            paths = render_pack_to_disk(
                pack=pack,
                seed=seed,
                author_name=author_name,
                author_handle=author_handle,
            )
            print(f"[Rendered] Assets saved to {paths['folder']}")

            if args.fallback_video:
                build_faceless_slide_reel(pack, paths)

            drive_info = {} if args.local else upload_pack_to_drive(paths)

            if not args.no_publish and publish_mode == "immediate":
                payload = {
                    "seed_id": seed.get("seed_id"),
                    "target_week": seed.get("target_week"),
                    "pillar": seed.get("pillar"),
                    "hook_title": pack.hook_title,
                    "linkedin_post": pack.linkedin_post,
                    "instagram_caption": pack.instagram_caption,
                    "x_thread": pack.x_thread,
                    "pdf_path": paths["pdf_path"],
                    "pdf_url": drive_info.get("pdf_view_url", ""),
                    "slide_direct_urls": drive_info.get("slide_direct_urls", []),
                }
                dispatch_asset_everywhere(payload)
                push_generated_asset(seed, pack, paths, drive_info, approval_status="Published", use_local=args.local)
            else:
                push_generated_asset(seed, pack, paths, drive_info, approval_status="Needs Review", use_local=args.local)

            send_recording_prompt(pack, seed, paths, drive_info)

            if idx < len(seeds) - 1:
                time.sleep(5)
    else:
        print("No 'Queued' seeds found in Topic_Queue.")

    if not args.local and not args.no_publish and publish_mode == "approval_gated":
        process_approved_sheet_rows()


if __name__ == "__main__":
    main()
