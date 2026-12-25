"""Independent Saturday comic dispatcher. Does not read/write daily queues."""
import argparse
import datetime as dt
import os
import re
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

SHEET_NAME = "Comic_Queue"
HEADERS = (
    "Episode_ID", "Saturday_Date", "Pillar", "Title", "Story_Setup",
    "Punchline", "Takeaway", "Approval_Status", "Asset_Pack_Drive_ID",
    "Slide_Count", "LinkedIn_Caption", "Instagram_Caption", "LinkedIn_Status",
    "Instagram_Status", "LinkedIn_Post_ID", "Instagram_Post_ID", "Last_Error",
    "Asset_Reference",
)
PLATFORMS = ("LinkedIn", "Instagram")
STATUSES = {"Pending", "Publishing", "Published", "Needs review"}
APPROVALS = {"Concept", "Draft", "Artwork ready", "Approved", "Hold"}
MAX_ZIP = 50 * 1024 * 1024
MAX_EXPANDED = 100 * 1024 * 1024


@dataclass(frozen=True)
class Episode:
    row: int
    fields: dict

    @property
    def id(self):
        return self.fields["Episode_ID"]

    @property
    def date(self):
        return dt.date.fromisoformat(self.fields["Saturday_Date"])


def parse_queue(values):
    if not values or values[0] != list(HEADERS):
        raise ValueError("Comic_Queue header differs from documented schema; no publication.")
    episodes = []
    seen_ids, seen_dates = set(), set()
    for idx, row in enumerate(values[1:], start=2):
        if not any(str(val).strip() for val in row):
            continue
        if len(row) > len(HEADERS):
            raise ValueError(f"Unexpected columns at row {idx}")
        fields = dict(zip(HEADERS, [str(v).strip() for v in row] + [""] * (len(HEADERS) - len(row))))
        item = Episode(idx, fields)
        if not re.fullmatch(r"CGD-\d{3,}", item.id) or item.id in seen_ids:
            raise ValueError(f"Invalid or duplicate Episode_ID at row {idx}")
        if (item.date.weekday() != 5 or item.date in seen_dates
                or fields["Saturday_Date"] != item.date.isoformat()):
            raise ValueError(f"Invalid or duplicate Saturday date at row {idx}")
        if fields["Approval_Status"] not in APPROVALS:
            raise ValueError(f"Invalid approval status at row {idx}")
        for platform in PLATFORMS:
            state, post_id = fields[platform + "_Status"], fields[platform + "_Post_ID"]
            if state not in STATUSES:
                raise ValueError(f"Invalid {platform} status at row {idx}")
            if state == "Published" and not post_id:
                raise ValueError(f"Published {platform} row lacks post ID at row {idx}")
            if state == "Pending" and post_id:
                raise ValueError(f"Pending {platform} row has post ID at row {idx}; review required")
        seen_ids.add(item.id)
        seen_dates.add(item.date)
        episodes.append(item)
    return episodes


def select_today(episodes, today):
    """Exact local Saturday only. Never backfill, rotate, or recycle."""
    if today.weekday() != 5:
        return None
    return next((item for item in episodes if item.date == today), None)


def select_preview(episodes, today):
    """Preview the next ready episode in advance, without mutation or publication."""
    ready = [item for item in episodes if item.date >= today
             and item.fields["Approval_Status"] in {"Artwork ready", "Approved"}]
    return min(ready, key=lambda item: item.date, default=None)


def pending_platforms(episode):
    if episode.fields["Approval_Status"] != "Approved":
        return []
    return [p for p in PLATFORMS if episode.fields[p + "_Status"] == "Pending"]


def validate_manifest(episode):
    f = episode.fields
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,}", f["Asset_Pack_Drive_ID"]):
        raise ValueError("A verified Drive publishing ZIP ID is required")
    count = f["Slide_Count"]
    if not count.isascii() or not count.isdecimal() or not 4 <= int(count) <= 7:
        raise ValueError("Slide_Count must be 4-7")
    if not f["Title"].strip() or not all(f[p + "_Caption"].strip() for p in PLATFORMS):
        raise ValueError("Title and both platform captions must be completed")
    return int(count)


def unpack_assets(zip_path, folder, count):
    """Read only the exact expected files; never extract arbitrary paths."""
    if Path(zip_path).stat().st_size > MAX_ZIP:
        raise ValueError("Publishing ZIP exceeds size limit")
    folder = Path(folder)
    expected = ["carousel.pdf"] + [f"slide_{i:02d}.jpg" for i in range(1, count + 1)]
    with zipfile.ZipFile(zip_path) as archive:
        entries = archive.infolist()
        if sorted(i.filename for i in entries) != sorted(expected):
            raise ValueError("ZIP must contain only carousel.pdf and sequential slide_01.jpg ...")
        if sum(i.file_size for i in entries) > MAX_EXPANDED:
            raise ValueError("Expanded artwork exceeds size limit")
        for name in expected:
            payload = archive.read(name)
            if name.endswith(".pdf") and not payload.startswith(b"%PDF-"):
                raise ValueError("Invalid PDF header")
            if name.endswith(".jpg") and not payload.startswith(b"\xff\xd8\xff"):
                raise ValueError("Invalid JPEG header")
            (folder / name).write_bytes(payload)
    return folder / expected[0], [folder / name for name in expected[1:]]


def _get_comic_drive_service():
    """Use the existing Sheets service account with read-only Drive scope.

    Never refresh personal OAuth here: comics only read private, preapproved
    publishing packs, and the daily factory's credential path is independent.
    """
    from google.oauth2.service_account import Credentials
    from googleapiclient.discovery import build
    creds_path = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not creds_path or not Path(creds_path).is_file():
        raise RuntimeError("Comic Drive service account credentials unavailable")
    creds = Credentials.from_service_account_file(
        creds_path, scopes=["https://www.googleapis.com/auth/drive.readonly"]
    )
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def download_pack(file_id, destination):
    from googleapiclient.http import MediaIoBaseDownload
    service = _get_comic_drive_service()
    meta = service.files().get(
        fileId=file_id, fields="mimeType,size,trashed", supportsAllDrives=True
    ).execute()
    if (meta.get("trashed") or meta.get("mimeType") not in
            {"application/zip", "application/x-zip-compressed"}
            or not 0 < int(meta.get("size", 0)) <= MAX_ZIP):
        raise ValueError("Drive file is not a valid, bounded ZIP")
    request = service.files().get_media(fileId=file_id, supportsAllDrives=True)
    with open(destination, "wb") as stream:
        downloader = MediaIoBaseDownload(stream, request, chunksize=1024 * 1024)
        done = False
        while not done:
            _, done = downloader.next_chunk()
            if stream.tell() > MAX_ZIP:
                raise ValueError("Download exceeded ZIP size limit")


def open_queue():
    from sheets_sync import _open_spreadsheet
    return _open_spreadsheet().worksheet(SHEET_NAME)


def current_episode(ws, episode):
    found = [item for item in parse_queue(ws.get_all_values()) if item.id == episode.id]
    if len(found) != 1:
        raise ValueError("Episode was removed or duplicated")
    current = found[0]
    # Detect changes to approval, asset identity, date, captions or title since planning.
    for key in ("Saturday_Date", "Approval_Status", "Asset_Pack_Drive_ID",
                "Slide_Count", "Title", "LinkedIn_Caption", "Instagram_Caption"):
        if current.fields[key] != episode.fields[key]:
            raise ValueError("Episode changed after planning; review required")
    if current.date != dt.datetime.now(ZoneInfo("Africa/Lagos")).date():
        raise ValueError("Not the scheduled Saturday anymore")
    return current


def col_name(key):
    n = HEADERS.index(key) + 1
    return chr(ord("A") + n - 1)


def update_fields(ws, item, fields):
    ws.batch_update(
        [{"range": f"{col_name(k)}{item.row}", "values": [[v]]} for k, v in fields.items()],
        value_input_option="RAW",
    )


def dispatch_platform(platform, item, pdf, slides):
    # Only the two comic destinations. Never invoke dispatch_asset_everywhere (X/webhook).
    from social_publisher import publish_to_linkedin, publish_to_instagram_carousel
    if platform == "LinkedIn":
        return publish_to_linkedin(
            commentary=item.fields["LinkedIn_Caption"], pdf_path=str(pdf),
            title=item.fields["Title"], trending_hashtags=["#ChroniclesOfAGISDev", "#GIS"],
            fallback_caption=item.fields["Instagram_Caption"],
        )
    from cloud_storage import _upload_to_imgbb
    key = os.environ.get("IMGBB_API_KEY", "").strip()
    # Upload approved artwork ONLY when actually publishing, never during preview.
    urls = [_upload_to_imgbb(path, key) for path in slides]
    return publish_to_instagram_carousel(item.fields["Instagram_Caption"], urls)


def configured(platform):
    keys = (
        ("LINKEDIN_ACCESS_TOKEN", "LINKEDIN_PERSON_URN")
        if platform == "LinkedIn" else
        ("INSTAGRAM_ACCESS_TOKEN", "INSTAGRAM_USER_ID", "IMGBB_API_KEY")
    )
    return all(os.environ.get(k, "").strip() for k in keys)


def publish_one_platform(ws, episode, platform, pdf, slides, *,
                         reread=current_episode, dispatch=dispatch_platform):
    current = reread(ws, episode)
    status_key, id_key = platform + "_Status", platform + "_Post_ID"
    if platform not in pending_platforms(current):
        return False
    # Persist claim before any outbound publish attempt. A crash leaves Publishing,
    # which will not be automatically retried. GitHub workflow concurrency serializes jobs.
    update_fields(ws, current, {status_key: "Publishing"})
    try:
        result = dispatch(platform, current, pdf, slides)
        result_id = result.get("post_id" if platform == "LinkedIn" else "media_id", "")
        if result.get("status") != "published" or not result_id:
            # Never store raw API response bodies, which may contain sensitive information.
            raise RuntimeError("Platform did not return a confirmed publication ID")
    except Exception:
        update_fields(ws, current, {
            status_key: "Needs review",
            "Last_Error": f"{platform}: publication not confirmed; inspect platform before resetting.",
        })
        return False
    # If this write fails, the Publishing claim remains. Never re-post automatically.
    update_fields(ws, current, {status_key: "Published", id_key: str(result_id)})
    return True


def run(args):
    ws = open_queue()
    episodes = parse_queue(ws.get_all_values())
    today = dt.datetime.now(ZoneInfo("Africa/Lagos")).date()
    item = select_today(episodes, today)
    print(f"Comic queue validated: {len(episodes)} episodes; local date {today}.")
    enabled = os.getenv("COMIC_PUBLISH_ENABLED", "").strip().lower() == "true"
    live = args.publish and enabled
    if item is None and args.verify_assets and not live:
        item = select_preview(episodes, today)
        if item is not None:
            print("Private preview of next ready episode, not a publish run.")
    if item is None:
        print("No comic scheduled today (or ready for private preview). Nothing published.")
        return
    print(f"Selected comic: {item.id}; date={item.date}; approval={item.fields['Approval_Status']}")
    pending = pending_platforms(item)
    if not live and not args.verify_assets:
        print("Dry run; no sheet mutations, asset hosting or publishing.")
        return
    if item.fields["Approval_Status"] not in {"Approved", "Artwork ready"}:
        print("Artwork not ready/approved. No publication.")
        return
    count = validate_manifest(item)
    with tempfile.TemporaryDirectory(prefix="comic-") as tmp:
        folder = Path(tmp)
        archive = folder / "pack.zip"
        download_pack(item.fields["Asset_Pack_Drive_ID"], archive)
        pdf, slides = unpack_assets(archive, folder, count)
        print(f"Verified {count} JPEGs and PDF asset pack.")
        if not live or not pending or item.date != today or today.weekday() != 5:
            print("No approved pending platforms; publication disabled or not required.")
            return
        all_ok = True
        for platform in pending:
            if not configured(platform):
                print(f"{platform}: required credentials missing. Left Pending.")
                all_ok = False
                continue
            ok = publish_one_platform(ws, item, platform, pdf, slides)
            print(f"{platform}: {'confirmed' if ok else 'not confirmed; inspect queue'}")
            all_ok = all_ok and ok
        if not all_ok:
            raise RuntimeError("One or more comic destinations need attention")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true", help="Requires explicit COMIC_PUBLISH_ENABLED=true and Approved row")
    parser.add_argument("--verify-assets", action="store_true", help="Download and validate today's artwork privately, without publishing")
    run(parser.parse_args())
