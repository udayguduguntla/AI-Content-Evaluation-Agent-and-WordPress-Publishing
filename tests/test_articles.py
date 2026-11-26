from backend.processor import calculate_metrics, docs_to_html, extract_doc_id, sanitize_html
from tests.conftest import login

SAMPLE_DOC = {
    "body": {
        "content": [
            {"paragraph": {"paragraphStyle": {"namedStyleType": "HEADING_1"}, "elements": [
                {"textRun": {"content": "AI automation guide\n", "textStyle": {}}}
            ]}},
            {"paragraph": {"paragraphStyle": {"namedStyleType": "NORMAL_TEXT"}, "elements": [
                {"textRun": {"content": "This guide explains ", "textStyle": {}}},
                {"textRun": {"content": "AI automation", "textStyle": {"bold": True}}},
                {"textRun": {"content": " for writers.\n", "textStyle": {}}},
            ]}},
            {"paragraph": {"bullet": {"listId": "list1"}, "elements": [
                {"textRun": {"content": "First item\n", "textStyle": {}}}
            ]}},
            {"paragraph": {"bullet": {"listId": "list1"}, "elements": [
                {"textRun": {"content": "Second item\n", "textStyle": {}}}
            ]}},
        ]
    },
    "lists": {"list1": {"listProperties": {"nestingLevels": [{"glyphType": "DECIMAL"}]}}},
}


def test_document_conversion_and_metrics():
    assert extract_doc_id("https://docs.google.com/document/d/abc123/edit") == "abc123"
    html = sanitize_html(docs_to_html(SAMPLE_DOC))
    assert "<h1>AI automation guide</h1>" in html
    assert "<strong>AI automation</strong>" in html
    assert "<ol><li>First item</li><li>Second item</li></ol>" in html
    safe = sanitize_html(html + "<script>alert(1)</script>")
    assert "<script>" not in safe
    metrics = calculate_metrics("AI automation guide", html, "AI automation", ["writers"], 10)
    assert metrics["word_count"] == 14
    assert metrics["primary_count"] == 2
    assert metrics["primary_density"] == 14.29
    assert metrics["placement"]["title"] is True
    assert metrics["placement"]["introduction"] is True
    assert metrics["structure"]["lists"] == 1
    assert metrics["meets_minimum"] is True


def test_placeholder_is_kept():
    document = {
        "body": {"content": [{"paragraph": {"elements": [
            {"textRun": {"content": "See <img>photo.png</img> here\n", "textStyle": {}}}
        ]}}]}
    }
    html = docs_to_html(document)
    assert "[[image:photo.png]]" in html


def make_writer(client):
    login(client)
    response = client.post("/auth/register", json={
        "full_name": "Writer One",
        "email": "writer@example.com",
        "password": "secret1",
    })
    assert response.status_code == 200
    client.post("/auth/logout")
    return login(client, "writer@example.com", "secret1")


def make_site(client):
    login(client)
    response = client.post("/sites", json={
        "site_name": "Example",
        "site_url": "https://example.com",
        "username": "editor",
        "application_password": "app-password",
        "timezone": "Asia/Kolkata",
        "seo_guidelines": "Use clear headings.",
    })
    assert response.status_code == 200
    body = response.json()
    assert "application_password" not in body
    assert "encrypted_application_password" not in body
    client.post("/auth/logout")
    return body


def submit(client, site_id, files=None, data=None):
    payload = {
        "article_title": "AI automation guide",
        "google_docs_url": "https://docs.google.com/document/d/abc123/edit",
        "wordpress_site_id": site_id,
        "primary_keyword": "AI automation",
        "secondary_keywords": "writers, guides",
        "min_word_count": "10",
        "seo_instructions": "Keep it practical",
        "categories": "Guides",
        "tags": "old-tag",
        "publishing_type": "immediate",
        "scheduled_date": "",
        "scheduled_time": "",
        "featured_filename": "",
    }
    if data:
        payload.update(data)
    return client.post("/articles", data=payload, files=files or [])


def test_writer_submission_and_ownership(client):
    site = make_site(client)
    make_writer(client)
    created = submit(client, site["id"])
    assert created.status_code == 200
    article_id = created.json()["id"]
    assert created.json()["overall_status"] == "submitted"
    client.post("/auth/logout")
    login(client)
    other = client.post("/auth/register", json={
        "full_name": "Writer Two",
        "email": "two@example.com",
        "password": "secret1",
    })
    assert other.status_code == 200
    client.post("/auth/logout")
    login(client, "two@example.com", "secret1")
    hidden = client.get("/articles/" + article_id)
    assert hidden.status_code == 404
    listed = client.get("/articles")
    assert listed.json() == []


def test_image_upload_and_retry(client, monkeypatch):
    site = make_site(client)
    make_writer(client)
    failed = submit(client, site["id"], files=[("images", ("photo.png", b"abc", "image/png"))])
    assert failed.status_code == 200
    assert failed.json()["assets"][0]["upload_status"] == "failed"
    monkeypatch.setattr("backend.articles.google_service.create_folder", lambda name, parent: "folder-1")
    monkeypatch.setattr("backend.articles.google_service.upload_bytes", lambda name, data, mime, parent: "drive-1")
    retried = client.post(
        "/articles/" + failed.json()["id"] + "/assets",
        data={"featured_filename": "photo.png"},
        files=[("images", ("photo.png", b"abc", "image/png"))],
    )
    assert retried.status_code == 200
    assert retried.json()["assets"][0]["google_drive_file_id"] == "drive-1"
    assert retried.json()["assets"][0]["is_featured"] is True


def test_site_validation(client):
    login(client)
    bad_time = client.post("/sites", json={
        "site_name": "Bad",
        "site_url": "https://example.com",
        "username": "editor",
        "application_password": "secret",
        "timezone": "Not/AZone",
    })
    assert bad_time.status_code == 400
    bad_url = client.post("/sites", json={
        "site_name": "Bad",
        "site_url": "http://example.com",
        "username": "editor",
        "application_password": "secret",
        "timezone": "UTC",
    })
    assert bad_url.status_code == 400
    client.post("/auth/logout")
    make_writer(client)
    assert client.post("/sites", json={
        "site_name": "Nope",
        "site_url": "https://example.com",
        "username": "editor",
        "application_password": "secret",
        "timezone": "UTC",
    }).status_code == 403
