import os
from pathlib import Path
import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials as UserCredentials
from google.oauth2.service_account import Credentials as ServiceAccountCredentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/drive"]


def _get_drive_service():
    client_id = os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip()
    client_secret = os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
    refresh_token = os.getenv("GOOGLE_OAUTH_REFRESH_TOKEN", "").strip()

    if client_id and client_secret and refresh_token:
        creds = UserCredentials(
            token=None,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=client_id,
            client_secret=client_secret,
            scopes=SCOPES,
        )
        creds.refresh(Request())
        return build("drive", "v3", credentials=creds, cache_discovery=False), True

    creds_path = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "service_account.json")
    if Path(creds_path).exists():
        creds = ServiceAccountCredentials.from_service_account_file(creds_path, scopes=SCOPES)
        return build("drive", "v3", credentials=creds, cache_discovery=False), False

    return None, False


def _upload_to_imgbb(local_path: Path, api_key: str) -> str:
    with local_path.open("rb") as f:
        resp = requests.post(
            "https://api.imgbb.com/1/upload",
            params={"key": api_key},
            files={"image": f},
            timeout=30,
        )
    resp.raise_for_status()
    return resp.json()["data"]["url"]


def _upload_to_drive_folder(paths: dict) -> dict:
    service, is_user_oauth = _get_drive_service()
    if service is None:
        return {}

    root_parent = os.getenv("GOOGLE_DRIVE_FOLDER_ID", "").strip()
    if not is_user_oauth and not root_parent:
        return {}

    pack_name = Path(paths["folder"]).name
    folder_meta = {
        "name": pack_name,
        "mimeType": "application/vnd.google-apps.folder",
    }
    if root_parent:
        folder_meta["parents"] = [root_parent]

    folder = service.files().create(
        body=folder_meta,
        fields="id",
        supportsAllDrives=True,
    ).execute()
    pack_folder_id = folder["id"]

    def _put(local_path: Path, mime_type: str) -> dict:
        media = MediaFileUpload(str(local_path), mimetype=mime_type, resumable=True)
        up = service.files().create(
            body={"name": local_path.name, "parents": [pack_folder_id]},
            media_body=media,
            fields="id, webViewLink",
            supportsAllDrives=True,
        ).execute()
        fid = up["id"]
        service.permissions().create(
            fileId=fid,
            body={"type": "anyone", "role": "reader"},
            supportsAllDrives=True,
        ).execute()
        return {
            "view_url": up.get("webViewLink", f"https://drive.google.com/file/d/{fid}/view"),
            "direct_url": f"https://drive.google.com/uc?export=download&id={fid}",
        }

    pdf_info = _put(Path(paths["pdf_path"]), "application/pdf")
    slide_urls = [
        _put(Path(s), "image/jpeg")["direct_url"]
        for s in sorted(paths.get("slide_files", []))
    ]
    return {
        "folder_url": f"https://drive.google.com/drive/folders/{pack_folder_id}",
        "pdf_view_url": pdf_info["view_url"],
        "pdf_direct_url": pdf_info["direct_url"],
        "slide_direct_urls": slide_urls,
    }


def upload_pack_to_drive(paths: dict) -> dict:
    result = {"folder_url": "", "pdf_view_url": "", "pdf_direct_url": "", "slide_direct_urls": []}

    imgbb_key = os.getenv("IMGBB_API_KEY", "").strip()
    if imgbb_key:
        try:
            slide_urls = [
                _upload_to_imgbb(Path(s), imgbb_key)
                for s in sorted(paths.get("slide_files", []))
            ]
            result["slide_direct_urls"] = slide_urls
            print(f"[ImgBB] Uploaded {len(slide_urls)} public slide JPEGs for Instagram.")
        except Exception as e:
            print(f"[ImgBB] Upload warning: {e}")

    try:
        drive_res = _upload_to_drive_folder(paths)
        if drive_res:
            result.update({k: v for k, v in drive_res.items() if v})
            print(f"[Drive] Uploaded pack to Drive folder: {result['folder_url']}")
    except HttpError as e:
        print(f"[Drive] Skipped binary upload (personal service accounts have 0 Drive quota): {e.reason}")
    except Exception as e:
        print(f"[Drive] Skipped upload: {e}")

    return result
