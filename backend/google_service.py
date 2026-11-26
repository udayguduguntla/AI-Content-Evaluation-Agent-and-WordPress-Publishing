import io

from backend.config import settings


def service_account_credentials():
    if settings.google_service_account_file == "":
        raise ValueError("Google service account file is not configured")
    from google.oauth2 import service_account

    return service_account.Credentials.from_service_account_file(
        settings.google_service_account_file,
        scopes=[
            "https://www.googleapis.com/auth/documents.readonly",
            "https://www.googleapis.com/auth/drive",
        ],
    )


def docs_client():
    from googleapiclient.discovery import build

    return build("docs", "v1", credentials=service_account_credentials(), cache_discovery=False)


def drive_client():
    from googleapiclient.discovery import build

    return build("drive", "v3", credentials=service_account_credentials(), cache_discovery=False)


def google_error(exc):
    status = getattr(getattr(exc, "resp", None), "status", None)
    if status == 404:
        return "The Google Doc was not found"
    if status == 403:
        return "The service account cannot open this Google Doc. Share the document with it."
    return "Google request failed"


def get_document(document_id):
    try:
        return docs_client().documents().get(documentId=document_id).execute()
    except Exception as exc:
        raise ValueError(google_error(exc))


def create_folder(name, parent_id):
    if parent_id == "":
        raise ValueError("Google Drive folder is not configured")
    try:
        created = drive_client().files().create(
            body={
                "name": name,
                "mimeType": "application/vnd.google-apps.folder",
                "parents": [parent_id],
            },
            fields="id",
        ).execute()
    except Exception as exc:
        raise ValueError(google_error(exc))
    return created["id"]


def upload_bytes(name, data, mime, parent_id):
    from googleapiclient.http import MediaIoBaseUpload

    if parent_id == "":
        raise ValueError("Google Drive folder is not configured")
    media = MediaIoBaseUpload(io.BytesIO(data), mimetype=mime, resumable=False)
    try:
        created = drive_client().files().create(
            body={"name": name, "parents": [parent_id]},
            media_body=media,
            fields="id",
        ).execute()
    except Exception as exc:
        raise ValueError(google_error(exc))
    return created["id"]


def download_bytes(file_id):
    from googleapiclient.http import MediaIoBaseDownload

    try:
        request = drive_client().files().get_media(fileId=file_id)
        buffer = io.BytesIO()
        downloader = MediaIoBaseDownload(buffer, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
    except Exception as exc:
        raise ValueError(google_error(exc))
    return buffer.getvalue()
