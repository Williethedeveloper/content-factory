import os
from pathlib import Path
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/drive"]


def _get_drive_service():
    creds_path = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "service_account.json")
    if not Path(creds_path).exists():
        return None
    creds = Credentials.from_service_account_file(creds_path, scopes=SCOPES)
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _create_subfolder(service, name: str, parent_id: str | None) -> str:
    metadata = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
    if parent_id:
        metadata["parents"] = [parent_id]
    folder = service.files().create(body=metadata, fields="id").execute()
    return folder["id"]


def _upload_public_file(service, local_path: Path, parent_id: str, mime_type: str) -> dict:
    metadata = {"name": local_path.name, "parents": [parent_id]}
    media = MediaFileUpload(str(local_path), mimetype=mime_type, resumable=True)
    uploaded = (
        service.files()
        .create(body=metadata, media_body=media, fields="id, webViewLink")
        .execute()
    )
    file_id = uploaded["id"]
    service.permissions().create(
        fileId=file_id,
        body={"type": "anyone", "role": "reader"},
    ).execute()
    return {
        "id": file_id,
        "view_url": uploaded.get("webViewLink", f"https://drive.google.com/file/d/{file_id}/view"),
        "direct_url": f"https://drive.google.com/uc?export=download&id={file_id}",
    }


def upload_pack_to_drive(paths: dict) -> dict:
    """
    Uploads the rendered LinkedIn PDF and Instagram JPEG slides to Google Drive and returns
    public HTTPS direct download URLs (required by Instagram Graph API & remote review).
    """
    service = _get_drive_service()
    if service is None:
        print("[Drive] Skipped cloud upload (no service_account.json found).")
        return {"folder_url": "", "pdf_direct_url": "", "slide_direct_urls": []}

    root_parent = os.getenv("GOOGLE_DRIVE_FOLDER_ID", "").strip() or None
    pack_name = Path(paths["folder"]).name
    pack_folder_id = _create_subfolder(service, pack_name, root_parent)

    pdf_info = _upload_public_file(
        service,
        Path(paths["pdf_path"]),
        pack_folder_id,
        "application/pdf",
    )

    slide_urls = []
    for slide_path_str in sorted(paths.get("slide_files", [])):
        s_info = _upload_public_file(
            service,
            Path(slide_path_str),
            pack_folder_id,
            "image/jpeg",
        )
        slide_urls.append(s_info["direct_url"])

    folder_url = f"https://drive.google.com/drive/folders/{pack_folder_id}"
    print(f"[Drive] Uploaded PDF + {len(slide_urls)} slides to: {folder_url}")
    return {
        "folder_url": folder_url,
        "pdf_view_url": pdf_info["view_url"],
        "pdf_direct_url": pdf_info["direct_url"],
        "slide_direct_urls": slide_urls,
    }
