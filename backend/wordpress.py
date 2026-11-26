import html
import uuid
from datetime import datetime
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests
from fastapi import APIRouter, HTTPException, Request
from psycopg.errors import UniqueViolation
from pydantic import BaseModel
from requests.auth import HTTPBasicAuth

from backend import google_service
from backend.auth import current_user, require_admin
from backend.config import settings
from backend.database import as_json, change_status, clean_rows, execute, fetch_all, fetch_one
from backend.email_service import notify
from backend.processor import find_image_tokens, sanitize_html
from cryptography.fernet import Fernet

router = APIRouter()


def cipher():
    if settings.encryption_key == "":
        raise ValueError("ENCRYPTION_KEY is not configured")
    return Fernet(settings.encryption_key.encode())


def encrypt_text(value):
    return cipher().encrypt(value.encode()).decode()


def decrypt_text(value):
    return cipher().decrypt(value.encode()).decode()


def normalize_site_url(url):
    value = url.strip()
    if value.endswith("/"):
        value = value[:-1]
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    local = host in ("localhost", "127.0.0.1")
    if parsed.scheme not in ("http", "https") or host == "":
        raise ValueError("Enter a valid website URL")
    if parsed.scheme != "https" and not local:
        raise ValueError("Website URL must use https")
    return value


def check_timezone(name):
    try:
        ZoneInfo(name)
    except ZoneInfoNotFoundError:
        raise ValueError("Timezone is not valid")
    return name


def public_site(row, include_username):
    data = {
        "id": str(row["id"]),
        "site_name": row["site_name"],
        "site_url": row["site_url"],
        "timezone": row["timezone"],
        "seo_guidelines": row["seo_guidelines"],
        "is_active": row["is_active"],
    }
    if include_username:
        data["username"] = row["username"]
    return data


def get_site(site_id):
    return fetch_one("SELECT * FROM wordpress_sites WHERE id = %s", (site_id,))


class SiteIn(BaseModel):
    site_name: str
    site_url: str
    username: str
    application_password: str
    timezone: str
    seo_guidelines: str = ""
    is_active: bool = True


class SiteUpdate(BaseModel):
    site_name: str
    site_url: str
    username: str
    application_password: str = ""
    timezone: str
    seo_guidelines: str = ""
    is_active: bool = True


def save_site(body, existing=None):
    site_name = body.site_name.strip()
    username = body.username.strip()
    if site_name == "" or username == "":
        raise ValueError("Site name and username are required")
    site_url = normalize_site_url(body.site_url)
    timezone = check_timezone(body.timezone.strip())
    password = body.application_password.strip()
    if existing is None and password == "":
        raise ValueError("Application password is required")
    if password:
        stored_password = encrypt_text(password)
    else:
        stored_password = existing["encrypted_application_password"]
    return site_name, site_url, username, stored_password, timezone


@router.post("/sites")
def create_site(body: SiteIn, request: Request):
    require_admin(request)
    try:
        site_name, site_url, username, password, timezone = save_site(body)
        site_id = uuid.uuid4()
        execute(
            """
            INSERT INTO wordpress_sites
            (id, site_name, site_url, username, encrypted_application_password, timezone, seo_guidelines, is_active)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (site_id, site_name, site_url, username, password, timezone, body.seo_guidelines.strip(), body.is_active),
        )
    except UniqueViolation:
        raise HTTPException(status_code=400, detail="That website URL is already registered")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return public_site(get_site(site_id), True)


@router.get("/sites")
def list_sites(request: Request):
    user = current_user(request)
    if user["role"] == "admin":
        rows = fetch_all("SELECT * FROM wordpress_sites ORDER BY site_name")
        return [public_site(row, True) for row in rows]
    rows = fetch_all("SELECT * FROM wordpress_sites WHERE is_active = TRUE ORDER BY site_name")
    return [public_site(row, False) for row in rows]


@router.get("/sites/{site_id}")
def read_site(site_id: str, request: Request):
    user = current_user(request)
    row = get_site(site_id)
    if row is None or (user["role"] != "admin" and not row["is_active"]):
        raise HTTPException(status_code=404, detail="Website not found")
    return public_site(row, user["role"] == "admin")


@router.put("/sites/{site_id}")
def update_site(site_id: str, body: SiteUpdate, request: Request):
    require_admin(request)
    existing = get_site(site_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Website not found")
    try:
        site_name, site_url, username, password, timezone = save_site(body, existing)
        execute(
            """
            UPDATE wordpress_sites
            SET site_name = %s, site_url = %s, username = %s,
                encrypted_application_password = %s, timezone = %s,
                seo_guidelines = %s, is_active = %s
            WHERE id = %s
            """,
            (site_name, site_url, username, password, timezone, body.seo_guidelines.strip(), body.is_active, site_id),
        )
    except UniqueViolation:
        raise HTTPException(status_code=400, detail="That website URL is already registered")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return public_site(get_site(site_id), True)


def wp_request(method, url, site, **kwargs):
    auth = HTTPBasicAuth(site["username"], decrypt_text(site["encrypted_application_password"]))
    try:
        response = requests.request(method, url, auth=auth, timeout=30, **kwargs)
    except requests.RequestException as exc:
        raise ValueError("WordPress request failed: " + str(exc))
    if response.status_code >= 400:
        raise ValueError("WordPress returned " + str(response.status_code))
    return response


@router.post("/sites/{site_id}/test-connection")
def test_connection(site_id: str, request: Request):
    require_admin(request)
    site = get_site(site_id)
    if site is None:
        raise HTTPException(status_code=404, detail="Website not found")
    try:
        response = wp_request("GET", site["site_url"] + "/wp-json/wp/v2/users/me", site)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    data = response.json()
    return {"ok": True, "name": data.get("name", "")}


def slugify(title):
    output = []
    for char in title.lower():
        if char.isalnum():
            output.append(char)
        elif char in " -_":
            output.append("-")
    slug = "".join(output)
    while "--" in slug:
        slug = slug.replace("--", "-")
    slug = slug.strip("-")
    return slug or "article"


def match_asset(assets, filename):
    for asset in assets:
        if asset["filename"].lower() == filename.lower():
            return asset
    return None


def upload_media(site, filename, content):
    response = wp_request(
        "POST",
        site["site_url"] + "/wp-json/wp/v2/media",
        site,
        files={"file": (filename, content)},
        data={"title": filename},
    )
    data = response.json()
    return str(data["id"]), data.get("source_url") or ""


def term_id(site, kind, name):
    base = site["site_url"] + "/wp-json/wp/v2/" + kind
    response = wp_request("GET", base, site, params={"search": name, "per_page": 100})
    for item in response.json():
        if item.get("name", "").strip().lower() == name.strip().lower():
            return item["id"]
    created = wp_request("POST", base, site, json={"name": name.strip()})
    return created.json()["id"]


def replace_image_tokens(html_content, assets):
    result = html_content
    for name in find_image_tokens(html_content):
        asset = match_asset(assets, name)
        if asset is None or not asset.get("wordpress_media_url"):
            raise ValueError("Image is not uploaded to WordPress: " + name)
        token = "[[image:" + name + "]]"
        tag = '<img src="' + html.escape(asset["wordpress_media_url"], quote=True) + '" alt="' + html.escape(name, quote=True) + '">'
        result = result.replace(token, tag)
    return sanitize_html(result)


def find_existing_post(site, slug):
    response = wp_request(
        "GET",
        site["site_url"] + "/wp-json/wp/v2/posts",
        site,
        params={"slug": slug, "status": "any"},
    )
    posts = response.json()
    if posts:
        return posts[0]
    return None


def add_log(article, revision, site, status, response, error):
    log_id = uuid.uuid4()
    execute(
        """
        INSERT INTO publishing_logs
        (id, article_id, revision_id, wordpress_site_id, wordpress_post_id, publishing_status, api_response, error_message)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            log_id,
            article["id"],
            revision["id"],
            site["id"],
            article.get("wordpress_post_id"),
            status,
            as_json(response) if response is not None else None,
            error,
        ),
    )
    return log_id


def publishing_result(article):
    return {
        "already_published": True,
        "wordpress_post_id": article["wordpress_post_id"],
        "wordpress_post_url": article["wordpress_post_url"],
        "status": article["overall_status"],
    }


def publish_article(article, revision, site, user):
    if article["wordpress_post_id"]:
        return publishing_result(article)
    if article["overall_status"] not in ("approved", "failed"):
        raise ValueError("Only an approved article can be published")
    if article["overall_status"] == "failed" and article["failure_reason"] != "publishing":
        raise ValueError("Fix the failed processing step before publishing")
    evaluation = fetch_one(
        """
        SELECT overall_score FROM evaluation_results
        WHERE revision_id = %s AND error_message IS NULL
        ORDER BY created_at DESC LIMIT 1
        """,
        (revision["id"],),
    )
    if evaluation is None or evaluation["overall_score"] < 80:
        raise ValueError("The latest revision is not approved")
    slug = article["post_slug"] or slugify(article["article_title"])
    execute("UPDATE articles SET post_slug = %s, updated_at = NOW() WHERE id = %s", (slug, article["id"]))
    existing = find_existing_post(site, slug)
    if existing:
        found_status = "scheduled" if existing.get("status") == "future" else "published"
        execute(
            """
            UPDATE articles
            SET wordpress_post_id = %s, wordpress_post_url = %s, overall_status = %s,
                failure_reason = NULL, updated_at = NOW()
            WHERE id = %s
            """,
            (str(existing["id"]), existing.get("link"), found_status, article["id"]),
        )
        article = fetch_one("SELECT * FROM articles WHERE id = %s", (article["id"],))
        return publishing_result(article)
    change_status(article["id"], "publishing", None)
    try:
        assets = fetch_all("SELECT * FROM article_assets WHERE article_id = %s", (article["id"],))
        needed = find_image_tokens(revision["processed_html"] or "")
        for asset in assets:
            used = asset["filename"].lower() in [name.lower() for name in needed] or asset["is_featured"]
            if not used:
                continue
            if asset["wordpress_media_id"]:
                continue
            if not asset["google_drive_file_id"]:
                raise ValueError("Image is missing from Google Drive: " + asset["filename"])
            content = google_service.download_bytes(asset["google_drive_file_id"])
            media_id, media_url = upload_media(site, asset["filename"], content)
            execute(
                """
                UPDATE article_assets
                SET wordpress_media_id = %s, wordpress_media_url = %s, upload_status = 'wordpress'
                WHERE id = %s
                """,
                (media_id, media_url, asset["id"]),
            )
        assets = fetch_all("SELECT * FROM article_assets WHERE article_id = %s", (article["id"],))
        content_html = replace_image_tokens(revision["processed_html"] or "", assets)
        if find_image_tokens(content_html):
            raise ValueError("An image placeholder could not be replaced")
        category_ids = [term_id(site, "categories", name) for name in article["categories"] or []]
        tag_ids = [term_id(site, "tags", name) for name in article["tags"] or []]
        featured = None
        for asset in assets:
            if asset["is_featured"] and asset["wordpress_media_id"]:
                featured = int(asset["wordpress_media_id"])
        payload = {
            "title": article["article_title"],
            "content": content_html,
            "status": "publish",
            "slug": slug,
            "categories": category_ids,
            "tags": tag_ids,
        }
        final_status = "published"
        if featured:
            payload["featured_media"] = featured
        if article["publishing_type"] == "scheduled":
            if article["scheduled_at"] is None:
                raise ValueError("Scheduled date is missing")
            local = article["scheduled_at"].astimezone(ZoneInfo(site["timezone"]))
            if local <= datetime.now(ZoneInfo(site["timezone"])):
                raise ValueError("Scheduled time must be in the future")
            payload["status"] = "future"
            payload["date"] = local.strftime("%Y-%m-%dT%H:%M:%S")
            payload["date_gmt"] = local.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%S")
            final_status = "scheduled"
        response = wp_request("POST", site["site_url"] + "/wp-json/wp/v2/posts", site, json=payload)
        data = response.json()
        post_id = str(data["id"])
        post_url = data.get("link") or ""
        execute(
            """
            UPDATE articles
            SET wordpress_post_id = %s, wordpress_post_url = %s, updated_at = NOW()
            WHERE id = %s
            """,
            (post_id, post_url, article["id"]),
        )
        change_status(article["id"], final_status, None)
        article = fetch_one("SELECT * FROM articles WHERE id = %s", (article["id"],))
        writer = fetch_one("SELECT * FROM users WHERE id = %s", (article["writer_id"],))
        add_log(article, revision, site, final_status, {"id": post_id, "link": post_url}, None)
        notify(final_status, writer, article, {"url": post_url})
        return {
            "already_published": False,
            "wordpress_post_id": post_id,
            "wordpress_post_url": post_url,
            "status": final_status,
        }
    except Exception as exc:
        message = str(exc)
        current = fetch_one("SELECT overall_status FROM articles WHERE id = %s", (article["id"],))
        if current and current["overall_status"] == "publishing":
            change_status(article["id"], "failed", "publishing")
        article = fetch_one("SELECT * FROM articles WHERE id = %s", (article["id"],))
        writer = fetch_one("SELECT * FROM users WHERE id = %s", (article["writer_id"],))
        add_log(article, revision, site, "failed", None, message)
        notify("publishing_failed", writer, article, {"error": message})
        raise ValueError(message)


@router.post("/articles/{article_id}/publish")
def publish_route(article_id: str, request: Request):
    from backend.articles import owned_article, current_revision

    user = current_user(request)
    article = owned_article(article_id, user)
    site = get_site(article["wordpress_site_id"])
    revision = current_revision(article)
    try:
        result = publish_article(article, revision, site, user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return result


@router.get("/articles/{article_id}/publishing-history")
def publishing_history(article_id: str, request: Request):
    from backend.articles import owned_article

    user = current_user(request)
    owned_article(article_id, user)
    rows = fetch_all(
        "SELECT * FROM publishing_logs WHERE article_id = %s ORDER BY created_at",
        (article_id,),
    )
    return clean_rows(rows)
