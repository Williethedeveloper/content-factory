import json
import os
from datetime import datetime, timezone
from pathlib import Path
import gspread
from google.oauth2.service_account import Credentials
from schemas import ContentAssetPack

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def _get_client():
    creds_path = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "service_account.json")
    sheet_id = os.getenv("GOOGLE_SHEET_ID", "").strip()
    if not sheet_id or not Path(creds_path).exists():
        return None, None
    creds = Credentials.from_service_account_file(creds_path, scopes=SCOPES)
    gc = gspread.authorize(creds)
    return gc, gc.open_by_key(sheet_id)


def fetch_queued_seeds(use_local: bool = False) -> list[dict]:
    if use_local:
        return json.loads(Path("sample_seeds.json").read_text(encoding="utf-8"))

    _, sh = _get_client()
    if sh is None:
        print("[Sheets] No service_account.json or GOOGLE_SHEET_ID found; falling back to sample_seeds.json.")
        return json.loads(Path("sample_seeds.json").read_text(encoding="utf-8"))

    ws = sh.worksheet("Topic_Queue")
    records = ws.get_all_records()
    queued = []
    for idx, row in enumerate(records, start=2):
        if str(row.get("Status", "")).strip().lower() == "queued":
            queued.append({
                "row_idx": idx,
                "seed_id": row.get("Seed_ID", f"SEED-{idx}"),
                "target_week": row.get("Target_Week", "2026-W51"),
                "pillar": row.get("Pillar", "AI + Geosciences"),
                "raw_idea": row.get("Raw_Idea_or_Link", ""),
                "core_thesis": row.get("Core_Thesis_Angle", ""),
            })
    return queued


def push_generated_asset(
    seed: dict,
    pack: ContentAssetPack,
    paths: dict,
    drive_info: dict,
    approval_status: str = "Needs Review",
    use_local: bool = False,
) -> int | None:
    if use_local:
        return None
    _, sh = _get_client()
    if sh is None:
        return None

    cloud_folder = drive_info.get("folder_url") or paths["folder"]
    if "row_idx" in seed:
        q_ws = sh.worksheet("Topic_Queue")
        q_ws.update_cell(seed["row_idx"], 6, "Generated")
        q_ws.update_cell(seed["row_idx"], 8, cloud_folder)

    s_ws = sh.worksheet("Staging_Review_Hub")
    existing = s_ws.get_all_values()
    new_row_idx = len(existing) + 1
    asset_num = max(1, len(existing) - 4)
    asset_id = f"ASSET-{asset_num:03d}"

    x_joined = "\n---\n".join(pack.x_thread)
    pdf_ref = drive_info.get("pdf_view_url") or paths["pdf_path"]
    # Store JSON metadata in Script column footer or keep clean path + drive links
    script_ref = f"{paths['script_path']} | Drive: {cloud_folder}"

    s_ws.append_row([
        asset_id,
        seed.get("seed_id", ""),
        seed.get("target_week", ""),
        seed.get("pillar", ""),
        pack.hook_title,
        pack.linkedin_post,
        pdf_ref,
        pack.instagram_caption,
        x_joined,
        script_ref,
        approval_status,
        "",
    ])
    print(f"[Sheets] Synced {asset_id} to Staging_Review_Hub (row {new_row_idx}, status={approval_status}).")
    return new_row_idx


def fetch_approved_staging_rows() -> list[dict]:
    """
    Reads Staging_Review_Hub rows (starting at row 6) where Approval_Status == 'Approved'.
    """
    _, sh = _get_client()
    if sh is None:
        return []
    s_ws = sh.worksheet("Staging_Review_Hub")
    rows = s_ws.get_all_values()
    approved = []
    for row_idx in range(6, len(rows) + 1):
        row = rows[row_idx - 1]
        if len(row) >= 11 and row[10].strip().lower() == "approved":
            x_raw = row[8] if len(row) > 8 else ""
            tweets = [t.strip() for t in x_raw.split("---") if t.strip()]
            approved.append({
                "row_idx": row_idx,
                "asset_id": row[0],
                "seed_id": row[1],
                "target_week": row[2],
                "pillar": row[3],
                "hook_title": row[4],
                "linkedin_post": row[5],
                "pdf_ref": row[6],
                "instagram_caption": row[7],
                "x_thread": tweets,
                "script_ref": row[9],
            })
    return approved


def mark_staging_row_published(row_idx: int):
    _, sh = _get_client()
    if sh is None:
        return
    s_ws = sh.worksheet("Staging_Review_Hub")
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    s_ws.update_cell(row_idx, 11, "Published")
    s_ws.update_cell(row_idx, 12, today)
