import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile

from backend import google_service
from backend.auth import current_user
from backend.config import settings
from backend.database import (
    as_json,
    change_status,
    clean_row,
    clean_rows,
    execute,
    fetch_all,
    fetch_one,
    transaction,
)
from backend.email_service import notify
from backend.evaluator import evaluate_article, get_evaluation, list_evaluations
from backend.processor import (
    calculate_metrics,
    clean_text_list,
    docs_to_html,
    extract_doc_id,
    find_image_tokens,
    sanitize_html,
)

router = APIRouter()


def owned_article(article_id, user):
    article = fetch_one("SELECT * FROM articles WHERE id = %s", (article_id,))
    if article is None:
        raise HTTPException(status_code=404, detail="Article not found")
    if user["role"] != "admin" and str(article["writer_id"]) != str(user["id"]):
        raise HTTPException(status_code=404, detail="Article not found")
    return article


def current_revision(article):
    revision = fetch_one(
        """
        SELECT * FROM article_revisions
        WHERE article_id = %s AND revision_number = %s
        """,
        (article["id"], article["current_revision"]),
    )
    if revision is None:
        raise HTTPException(status_code=404, detail="Revision not found")
    return revision


def writer_of(article):
    return fetch_one("SELECT * FROM users WHERE id = %s", (article["writer_id"],))


def active_site(site_id):
    site = fetch_one("SELECT * FROM wordpress_sites WHERE id = %s", (site_id,))
    if site is None or not site["is_active"]:
        raise ValueError("Choose an active WordPress website")
    return site


def image_mime(filename):
    lower = filename.lower()
    if lower.endswith(".png"):
        return "image/png"
    if lower.endswith(".jpg") or lower.endswith(".jpeg"):
        return "image/jpeg"
    if lower.endswith(".gif"):
        return "image/gif"
    if lower.endswith(".webp"):
        return "image/webp"
    raise ValueError("Use a png, jpg, gif, or webp image")


def read_images(images, featured_filename):
    prepared = []
    seen = []
    for upload in images or []:
        filename = (upload.filename or "").strip()
        if filename == "":
            continue
        if filename.lower() in seen:
            raise ValueError("Each image needs a different filename")
        data = upload.file.read()
        if not data:
            raise ValueError(filename + " is empty")
        limit = settings.max_upload_mb * 1024 * 1024
        if len(data) > limit:
            raise ValueError(filename + " is larger than " + str(settings.max_upload_mb) + " MB")
        mime = image_mime(filename)
        seen.append(filename.lower())
        prepared.append({
            "filename": filename,
            "data": data,
            "mime": mime,
            "is_featured": featured_filename.strip().lower() == filename.lower(),
        })
    if featured_filename.strip() and not any(item["is_featured"] for item in prepared):
        raise ValueError("Choose a featured image from the uploaded files")
    return prepared


def parse_schedule(date_text, time_text, timezone_name):
    if date_text.strip() == "" or time_text.strip() == "":
        raise ValueError("Scheduled date and time are required")
    day_parts = date_text.strip().split("-")
    time_parts = time_text.strip().split(":")
    if len(day_parts) != 3 or len(time_parts) < 2:
        raise ValueError("Use a valid scheduled date and time")
    try:
        local = datetime(
            int(day_parts[0]),
            int(day_parts[1]),
            int(day_parts[2]),
            int(time_parts[0]),
            int(time_parts[1]),
            tzinfo=ZoneInfo(timezone_name),
        )
    except ValueError:
        raise ValueError("Use a valid scheduled date and time")
    if local <= datetime.now(ZoneInfo(timezone_name)):
        raise ValueError("Scheduled time must be in the future")
    return local


def find_saved_asset(article_id, filename):
    return fetch_one(
        """
        SELECT * FROM article_assets
        WHERE article_id = %s AND lower(filename) = lower(%s)
        """,
        (article_id, filename),
    )


def save_asset(article_id, filename, drive_id, featured, status, error):
    existing = find_saved_asset(article_id, filename)
    if existing:
        execute(
            """
            UPDATE article_assets
            SET google_drive_file_id = %s, is_featured = %s, upload_status = %s, error_message = %s
            WHERE id = %s
            """,
            (drive_id, featured, status, error, existing["id"]),
        )
        return
    execute(
        """
        INSERT INTO article_assets
        (id, article_id, filename, google_drive_file_id, is_featured, upload_status, error_message)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (uuid.uuid4(), article_id, filename, drive_id, featured, status, error),
    )


def store_images(article, prepared):
    warnings = []
    if not prepared:
        return warnings
    folder_id = article["drive_folder_id"]
    folder_error = None
    if not folder_id:
        try:
            folder_id = google_service.create_folder(str(article["id"]), settings.google_drive_folder_id)
            execute(
                "UPDATE articles SET drive_folder_id = %s, updated_at = NOW() WHERE id = %s",
                (folder_id, article["id"]),
            )
        except ValueError as exc:
            folder_error = str(exc)
    for item in prepared:
        if folder_error:
            save_asset(article["id"], item["filename"], None, item["is_featured"], "failed", folder_error)
            warnings.append(item["filename"] + ": " + folder_error)
            continue
        try:
            drive_id = google_service.upload_bytes(item["filename"], item["data"], item["mime"], folder_id)
            save_asset(article["id"], item["filename"], drive_id, item["is_featured"], "uploaded", None)
        except ValueError as exc:
            save_asset(article["id"], item["filename"], None, item["is_featured"], "failed", str(exc))
            warnings.append(item["filename"] + ": " + str(exc))
    return warnings


def article_detail(article):
    assets = fetch_all(
        "SELECT * FROM article_assets WHERE article_id = %s ORDER BY created_at",
        (article["id"],),
    )
    revisions = fetch_all(
        "SELECT * FROM article_revisions WHERE article_id = %s ORDER BY revision_number",
        (article["id"],),
    )
    evaluations = list_evaluations(article["id"])
    logs = fetch_all(
        "SELECT * FROM publishing_logs WHERE article_id = %s ORDER BY created_at",
        (article["id"],),
    )
    site = fetch_one("SELECT site_name FROM wordpress_sites WHERE id = %s", (article["wordpress_site_id"],))
    data = clean_row(article)
    data.pop("failure_reason", None)
    data["failure_reason"] = article["failure_reason"]
    data["site_name"] = site["site_name"] if site else ""
    data["assets"] = clean_rows(assets)
    data["revisions"] = clean_rows(revisions)
    data["evaluations"] = clean_rows(evaluations)
    data["publishing_logs"] = clean_rows(logs)
    return data


def list_row(row):
    return {
        "id": str(row["id"]),
        "article_title": row["article_title"],
        "overall_status": row["overall_status"],
        "site_name": row["site_name"],
        "writer_name": row["writer_name"],
        "latest_score": row["latest_score"],
        "created_at": row["created_at"].isoformat(),
        "wordpress_post_url": row["wordpress_post_url"],
    }


@router.post("/articles")
def create_article(
    request: Request,
    article_title: str = Form(...),
    google_docs_url: str = Form(...),
    wordpress_site_id: str = Form(...),
    primary_keyword: str = Form(...),
    secondary_keywords: str = Form(""),
    min_word_count: int = Form(...),
    seo_instructions: str = Form(""),
    categories: str = Form(""),
    tags: str = Form(""),
    publishing_type: str = Form(...),
    scheduled_date: str = Form(""),
    scheduled_time: str = Form(""),
    featured_filename: str = Form(""),
    images: list[UploadFile] = File(default=[]),
):
    user = current_user(request)
    title = article_title.strip()
    keyword = primary_keyword.strip()
    if title == "" or keyword == "":
        raise HTTPException(status_code=400, detail="Title and primary keyword are required")
    if min_word_count < 1:
        raise HTTPException(status_code=400, detail="Minimum word count must be at least 1")
    if publishing_type not in ("immediate", "scheduled"):
        raise HTTPException(status_code=400, detail="Choose immediate or scheduled publishing")
    try:
        extract_doc_id(google_docs_url)
        site = active_site(wordpress_site_id)
        scheduled_at = None
        if publishing_type == "scheduled":
            scheduled_at = parse_schedule(scheduled_date, scheduled_time, site["timezone"])
        prepared = read_images(images, featured_filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    article_id = uuid.uuid4()
    revision_id = uuid.uuid4()
    requirements = {"min_word_count": min_word_count, "instructions": seo_instructions.strip()}
    with transaction() as conn:
        conn.execute(
            """
            INSERT INTO articles (
                id, writer_id, wordpress_site_id, article_title, google_docs_url,
                primary_keyword, secondary_keywords, seo_requirements, categories, tags,
                publishing_type, scheduled_at, current_revision, overall_status
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1, 'submitted')
            """,
            (
                article_id,
                user["id"],
                site["id"],
                title,
                google_docs_url.strip(),
                keyword,
                as_json(clean_text_list(secondary_keywords)),
                as_json(requirements),
                as_json(clean_text_list(categories)),
                as_json(clean_text_list(tags)),
                publishing_type,
                scheduled_at,
            ),
        )
        conn.execute(
            """
            INSERT INTO article_revisions (id, article_id, revision_number)
            VALUES (%s, %s, 1)
            """,
            (revision_id, article_id),
        )
    article = fetch_one("SELECT * FROM articles WHERE id = %s", (article_id,))
    warnings = store_images(article, prepared)
    notify("submission", user, article)
    detail = article_detail(article)
    detail["warnings"] = warnings
    return detail


@router.get("/articles")
def list_articles(request: Request):
    user = current_user(request)
    query = """
        SELECT a.*, s.site_name, u.full_name AS writer_name,
        (
            SELECT e.overall_score FROM evaluation_results e
            WHERE e.article_id = a.id AND e.error_message IS NULL
            ORDER BY e.created_at DESC LIMIT 1
        ) AS latest_score
        FROM articles a
        JOIN wordpress_sites s ON s.id = a.wordpress_site_id
        JOIN users u ON u.id = a.writer_id
    """
    if user["role"] == "admin":
        rows = fetch_all(query + " ORDER BY a.created_at DESC")
    else:
        rows = fetch_all(query + " WHERE a.writer_id = %s ORDER BY a.created_at DESC", (user["id"],))
    return [list_row(row) for row in rows]


@router.get("/articles/{article_id}")
def read_article(article_id: str, request: Request):
    user = current_user(request)
    return article_detail(owned_article(article_id, user))


@router.get("/articles/{article_id}/status")
def article_status(article_id: str, request: Request):
    user = current_user(request)
    article = owned_article(article_id, user)
    return {
        "id": str(article["id"]),
        "overall_status": article["overall_status"],
        "failure_reason": article["failure_reason"],
        "wordpress_post_id": article["wordpress_post_id"],
        "wordpress_post_url": article["wordpress_post_url"],
    }


@router.post("/articles/{article_id}/assets")
def add_assets(
    article_id: str,
    request: Request,
    featured_filename: str = Form(""),
    images: list[UploadFile] = File(default=[]),
):
    user = current_user(request)
    article = owned_article(article_id, user)
    if article["overall_status"] in ("publishing", "published", "scheduled"):
        raise HTTPException(status_code=400, detail="Images cannot be added after publishing starts")
    try:
        prepared = read_images(images, featured_filename)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not prepared:
        raise HTTPException(status_code=400, detail="Choose at least one image")
    for item in prepared:
        existing = find_saved_asset(article["id"], item["filename"])
        if existing and existing["upload_status"] != "failed":
            raise HTTPException(status_code=400, detail=item["filename"] + " is already uploaded")
    if any(item["is_featured"] for item in prepared):
        execute("UPDATE article_assets SET is_featured = FALSE WHERE article_id = %s", (article["id"],))
    warnings = store_images(article, prepared)
    detail = article_detail(fetch_one("SELECT * FROM articles WHERE id = %s", (article["id"],)))
    detail["warnings"] = warnings
    return detail


def match_asset(assets, filename):
    for asset in assets:
        if asset["filename"].lower() == filename.lower() and asset["google_drive_file_id"]:
            return asset
    return None


def process_article(article):
    if article["overall_status"] not in ("submitted", "revision_required", "failed"):
        raise ValueError("This article cannot be processed now")
    if article["overall_status"] == "failed" and article["failure_reason"] == "publishing":
        raise ValueError("Publishing failed. Retry publishing instead of processing.")
    change_status(article["id"], "processing", None)
    try:
        document_id = extract_doc_id(article["google_docs_url"])
        document = google_service.get_document(document_id)
        html_content = sanitize_html(docs_to_html(document))
        if html_content.strip() == "":
            raise ValueError("The document is empty")
        requirements = article["seo_requirements"] or {}
        metrics = calculate_metrics(
            article["article_title"],
            html_content,
            article["primary_keyword"],
            article["secondary_keywords"] or [],
            int(requirements.get("min_word_count") or 0),
        )
        assets = fetch_all("SELECT * FROM article_assets WHERE article_id = %s", (article["id"],))
        missing = []
        for name in find_image_tokens(html_content):
            if match_asset(assets, name) is None:
                missing.append(name)
        metrics["missing_images"] = missing
        revision = current_revision(fetch_one("SELECT * FROM articles WHERE id = %s", (article["id"],)))
        execute(
            """
            UPDATE article_revisions
            SET processed_html = %s, word_count = %s, metrics = %s
            WHERE id = %s
            """,
            (html_content, metrics["word_count"], as_json(metrics), revision["id"]),
        )
        if missing:
            change_status(article["id"], "failed", "processing")
            raise ValueError("Missing images: " + ", ".join(missing))
    except ValueError as exc:
        current = fetch_one("SELECT overall_status FROM articles WHERE id = %s", (article["id"],))
        if current and current["overall_status"] == "processing":
            change_status(article["id"], "failed", "processing")
        raise
    return fetch_one("SELECT * FROM articles WHERE id = %s", (article["id"],))


@router.post("/articles/{article_id}/process")
def process_route(article_id: str, request: Request):
    user = current_user(request)
    article = owned_article(article_id, user)
    try:
        updated = process_article(article)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return article_detail(updated)


@router.post("/articles/{article_id}/resubmit")
def resubmit(article_id: str, request: Request):
    user = current_user(request)
    article = owned_article(article_id, user)
    if article["overall_status"] == "failed" and article["failure_reason"] == "publishing":
        raise HTTPException(status_code=400, detail="Publishing failed. Retry publishing.")
    if article["overall_status"] not in ("revision_required", "failed"):
        raise HTTPException(status_code=400, detail="This article cannot be resubmitted now")
    new_number = article["current_revision"] + 1
    with transaction() as conn:
        conn.execute(
            """
            INSERT INTO article_revisions (id, article_id, revision_number)
            VALUES (%s, %s, %s)
            """,
            (uuid.uuid4(), article["id"], new_number),
        )
        conn.execute(
            "UPDATE articles SET current_revision = %s, updated_at = NOW() WHERE id = %s",
            (new_number, article["id"]),
        )
    updated = fetch_one("SELECT * FROM articles WHERE id = %s", (article["id"],))
    try:
        updated = process_article(updated)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    notify("submission", writer_of(updated), updated)
    return article_detail(updated)


@router.post("/articles/{article_id}/evaluate")
def evaluate_route(article_id: str, request: Request, force: bool = False):
    user = current_user(request)
    article = owned_article(article_id, user)
    if article["overall_status"] == "failed" and article["failure_reason"] == "publishing":
        raise HTTPException(status_code=400, detail="Publishing failed. Retry publishing.")
    if article["overall_status"] not in ("processing", "failed"):
        raise HTTPException(status_code=400, detail="Process the article before evaluation")
    revision = current_revision(article)
    metrics = revision["metrics"] or {}
    if not revision["processed_html"]:
        raise HTTPException(status_code=400, detail="Process the article before evaluation")
    if metrics.get("missing_images"):
        raise HTTPException(status_code=400, detail="Add the missing images before evaluation")
    if article["overall_status"] == "failed":
        change_status(article["id"], "processing", None)
        article = owned_article(article_id, user)
    site = fetch_one("SELECT * FROM wordpress_sites WHERE id = %s", (article["wordpress_site_id"],))
    try:
        saved, created = evaluate_article(article, revision, site, force)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    updated = fetch_one("SELECT * FROM articles WHERE id = %s", (article["id"],))
    if created:
        extra = {
            "overall_score": saved["overall_score"],
            "scores": saved["individual_category_scores"],
            "issues": saved["issues"],
            "suggestions": saved["suggestions"],
        }
        writer = writer_of(updated)
        notify("evaluation_completed", writer, updated, extra)
        if saved["overall_score"] >= 80:
            notify("approved", writer, updated, extra)
        else:
            notify("revision_required", writer, updated, extra)
    detail = article_detail(updated)
    detail["evaluation"] = clean_row(saved)
    return detail


@router.get("/articles/{article_id}/evaluations")
def evaluations_route(article_id: str, request: Request):
    user = current_user(request)
    owned_article(article_id, user)
    return clean_rows(list_evaluations(article_id))


@router.get("/evaluations/{evaluation_id}")
def evaluation_route(evaluation_id: str, request: Request):
    user = current_user(request)
    row = get_evaluation(evaluation_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Evaluation not found")
    owned_article(str(row["article_id"]), user)
    return clean_row(row)


def latest_evaluation(article):
    return fetch_one(
        """
        SELECT * FROM evaluation_results
        WHERE article_id = %s AND revision_id = (
            SELECT id FROM article_revisions
            WHERE article_id = %s AND revision_number = %s
        ) AND error_message IS NULL
        ORDER BY created_at DESC LIMIT 1
        """,
        (article["id"], article["id"], article["current_revision"]),
    )


@router.post("/articles/{article_id}/accept-suggested-tags")
def accept_tags(article_id: str, request: Request):
    user = current_user(request)
    article = owned_article(article_id, user)
    if article["overall_status"] in ("publishing", "published", "scheduled"):
        raise HTTPException(status_code=400, detail="Tags can no longer be changed")
    evaluation = latest_evaluation(article)
    if evaluation is None or not evaluation["suggested_tags"]:
        raise HTTPException(status_code=400, detail="There are no suggested tags")
    if evaluation["tag_decision"]:
        raise HTTPException(status_code=400, detail="The tag suggestion was already decided")
    execute(
        "UPDATE articles SET tags = %s, updated_at = NOW() WHERE id = %s",
        (as_json(evaluation["suggested_tags"]), article["id"]),
    )
    execute(
        "UPDATE evaluation_results SET tag_decision = 'accepted' WHERE id = %s",
        (evaluation["id"],),
    )
    return article_detail(fetch_one("SELECT * FROM articles WHERE id = %s", (article["id"],)))


@router.post("/articles/{article_id}/keep-original-tags")
def keep_tags(article_id: str, request: Request):
    user = current_user(request)
    article = owned_article(article_id, user)
    evaluation = latest_evaluation(article)
    if evaluation is None or not evaluation["suggested_tags"]:
        raise HTTPException(status_code=400, detail="There are no suggested tags")
    if evaluation["tag_decision"]:
        raise HTTPException(status_code=400, detail="The tag suggestion was already decided")
    execute(
        "UPDATE evaluation_results SET tag_decision = 'kept_original' WHERE id = %s",
        (evaluation["id"],),
    )
    return article_detail(article)
