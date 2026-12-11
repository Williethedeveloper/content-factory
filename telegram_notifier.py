import os
import requests
from schemas import ContentAssetPack


def send_recording_prompt(pack: ContentAssetPack, seed: dict, paths: dict, drive_info: dict | None = None) -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("[Telegram] Skipped notification (TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID not set).")
        return False

    spoken_blocks = []
    for seg in pack.video_script_segments:
        spoken_blocks.append(f"<b>{seg.timestamp_hint}</b> {seg.visual_cue}\n{seg.spoken_line}")

    drive_line = ""
    if drive_info and drive_info.get("folder_url"):
        drive_line = f"☁️ <b>Cloud Assets:</b> {drive_info['folder_url']}\n"

    message = (
        f"🎬 <b>Content Factory Ready — {seed.get('target_week', '')}</b>\n"
        f"<b>Pillar:</b> {seed.get('pillar', '')}\n"
        f"<b>Hook:</b> {pack.hook_title}\n\n"
        f"{drive_line}"
        f"📄 <b>LinkedIn PDF:</b> <code>{paths['pdf_path']}</code>\n\n"
        f"📜 <b>TELEPROMPTER SCRIPT:</b>\n"
        + "\n\n".join(spoken_blocks)
    )

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    resp = requests.post(
        url,
        json={"chat_id": chat_id, "text": message[:4000], "parse_mode": "HTML"},
        timeout=15,
    )
    if resp.ok:
        print(f"[Telegram] Recording prompt sent for {seed.get('seed_id')}.")
        return True
    print(f"[Telegram] Failed: {resp.status_code} {resp.text}")
    return False
