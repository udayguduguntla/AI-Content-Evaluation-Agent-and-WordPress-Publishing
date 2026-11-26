from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from backend.database import fetch_all, fetch_one
from backend.evaluator import EvaluationResult, check_scores
from backend.wordpress import slugify
from tests.test_articles import make_site, make_writer, submit

PLAIN_DOC = {
    "body": {"content": [{"paragraph": {"elements": [
        {"textRun": {"content": "AI automation is useful for writers.\n", "textStyle": {}}}
    ]}}]}
}

IMAGE_DOC = {
    "body": {"content": [{"paragraph": {"elements": [
        {"textRun": {"content": "AI automation <img>photo.png</img> helps writers.\n", "textStyle": {}}}
    ]}}]}
}


def evaluation(seo_score=10, tags=None, confidence="low", reason=""):
    return EvaluationResult(
        relevance_score=16,
        completeness_score=12,
        readability_score=12,
        structure_score=12,
        keyword_score=12,
        editorial_score=8,
        seo_score=seo_score,
        strengths=["Clear explanation"],
        issues=["Add an example"],
        suggestions=["Add a short example"],
        keyword_analysis="The keyword is used naturally",
        evaluation_summary="Checked against the supplied article",
        suggested_tags=tags or [],
        tag_confidence=confidence,
        tag_reason=reason,
    )


def test_score_limit_and_slug():
    scores, total = check_scores(evaluation())
    assert total == 82
    assert scores["seo_score"] == 10
    assert slugify("AI Automation Guide") == "ai-automation-guide"


def test_password_is_encrypted(client):
    make_site(client)
    row = fetch_one("SELECT encrypted_application_password FROM wordpress_sites")
    assert row["encrypted_application_password"] != "app-password"
    assert "app-password" not in row["encrypted_application_password"]


def test_connection_and_writer_site_view(client, monkeypatch):
    site = make_site(client)
    login_admin_and_test(client, site, monkeypatch)
    make_writer(client)
    listed = client.get("/sites")
    assert listed.status_code == 200
    assert "username" not in listed.json()[0]


def login_admin_and_test(client, site, monkeypatch):
    from tests.conftest import login

    class Response:
        status_code = 200
        text = "{}"

        def json(self):
            return {"name": "Editor"}

    monkeypatch.setattr("backend.wordpress.requests.request", lambda *args, **kwargs: Response())
    login(client)
    tested = client.post("/sites/" + site["id"] + "/test-connection")
    assert tested.status_code == 200
    assert tested.json()["name"] == "Editor"
    client.post("/auth/logout")


def prepare_processed_article(client, monkeypatch, document, files=None):
    site = make_site(client)
    make_writer(client)
    monkeypatch.setattr("backend.articles.google_service.create_folder", lambda name, parent: "folder-1")
    monkeypatch.setattr("backend.articles.google_service.upload_bytes", lambda name, data, mime, parent: "drive-1")
    monkeypatch.setattr("backend.articles.google_service.get_document", lambda document_id: document)
    created = submit(client, site["id"], files=files)
    assert created.status_code == 200
    article_id = created.json()["id"]
    processed = client.post("/articles/" + article_id + "/process")
    return article_id, processed


def test_missing_image_blocks_processing(client, monkeypatch):
    article_id, processed = prepare_processed_article(client, monkeypatch, IMAGE_DOC)
    assert processed.status_code == 400
    status = client.get("/articles/" + article_id + "/status")
    assert status.json()["overall_status"] == "failed"
    assert "missing.png" not in processed.json()["detail"]
    assert "photo.png" in processed.json()["detail"]


def test_evaluation_tags_and_revision(client, monkeypatch):
    article_id, processed = prepare_processed_article(client, monkeypatch, PLAIN_DOC)
    assert processed.status_code == 200
    monkeypatch.setattr(
        "backend.evaluator.run_chain",
        lambda packet: evaluation(tags=["better-tag"], confidence="high", reason="The old tag is unrelated"),
    )
    evaluated = client.post("/articles/" + article_id + "/evaluate")
    assert evaluated.status_code == 200
    body = evaluated.json()
    assert body["overall_status"] == "approved"
    assert body["tags"] == ["old-tag"]
    assert body["evaluation"]["suggested_tags"] == ["better-tag"]
    accepted = client.post("/articles/" + article_id + "/accept-suggested-tags")
    assert accepted.json()["tags"] == ["better-tag"]
    logs = fetch_all("SELECT notification_type, status FROM email_logs WHERE article_id = %s", (article_id,))
    kinds = [row["notification_type"] for row in logs]
    assert "submission" in kinds
    assert "approved" in kinds
    assert "evaluation_completed" in kinds
    assert all(row["status"] == "failed" for row in logs)


def test_revision_keeps_old_evaluation(client, monkeypatch):
    article_id, processed = prepare_processed_article(client, monkeypatch, PLAIN_DOC)
    assert processed.status_code == 200
    monkeypatch.setattr("backend.evaluator.run_chain", lambda packet: evaluation(seo_score=7))
    low = client.post("/articles/" + article_id + "/evaluate")
    assert low.status_code == 200
    assert low.json()["overall_status"] == "revision_required"
    assert client.post("/articles/" + article_id + "/publish").status_code == 400
    revised = client.post("/articles/" + article_id + "/resubmit")
    assert revised.status_code == 200
    assert revised.json()["current_revision"] == 2
    assert len(revised.json()["revisions"]) == 2
    assert len(revised.json()["evaluations"]) == 1


def test_bad_model_output_can_be_retried(client, monkeypatch):
    article_id, processed = prepare_processed_article(client, monkeypatch, PLAIN_DOC)
    assert processed.status_code == 200

    def bad_output(packet):
        return {"relevance_score": 50}

    monkeypatch.setattr("backend.evaluator.run_chain", bad_output)
    failed = client.post("/articles/" + article_id + "/evaluate")
    assert failed.status_code == 400
    assert client.get("/articles/" + article_id + "/status").json()["overall_status"] == "failed"
    monkeypatch.setattr("backend.evaluator.run_chain", lambda packet: evaluation())
    retried = client.post("/articles/" + article_id + "/evaluate")
    assert retried.status_code == 200
    assert retried.json()["overall_status"] == "approved"


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.status_code = status_code
        self.text = str(payload)
        self.payload = payload

    def json(self):
        return self.payload


def test_publish_and_schedule_once(client, monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs.get("json")))
        if url.endswith("/media"):
            return FakeResponse({"id": 55, "source_url": "https://example.com/photo.png"}, 201)
        if url.endswith("/categories") and method == "GET":
            return FakeResponse([])
        if url.endswith("/categories") and method == "POST":
            return FakeResponse({"id": 7, "name": kwargs["json"]["name"]}, 201)
        if url.endswith("/tags") and method == "GET":
            return FakeResponse([])
        if url.endswith("/tags") and method == "POST":
            return FakeResponse({"id": 9, "name": kwargs["json"]["name"]}, 201)
        if url.endswith("/posts") and method == "GET":
            return FakeResponse([])
        if url.endswith("/posts") and method == "POST":
            return FakeResponse({"id": 101, "link": "https://example.com/ai-automation-guide"}, 201)
        return FakeResponse({"error": url}, 500)

    monkeypatch.setattr("backend.wordpress.requests.request", fake_request)
    monkeypatch.setattr("backend.wordpress.google_service.download_bytes", lambda file_id: b"image")
    files = [("images", ("photo.png", b"abc", "image/png"))]
    article_id, processed = prepare_processed_article(client, monkeypatch, IMAGE_DOC, files=files)
    assert processed.status_code == 200
    monkeypatch.setattr("backend.evaluator.run_chain", lambda packet: evaluation())
    assert client.post("/articles/" + article_id + "/evaluate").status_code == 200
    published = client.post("/articles/" + article_id + "/publish")
    assert published.status_code == 200
    assert published.json()["status"] == "published"
    post_calls = [item for item in calls if item[0] == "POST" and item[1].endswith("/posts")]
    assert len(post_calls) == 1
    assert post_calls[0][2]["status"] == "publish"
    assert "https://example.com/photo.png" in post_calls[0][2]["content"]
    again = client.post("/articles/" + article_id + "/publish")
    assert again.json()["already_published"] is True
    post_calls = [item for item in calls if item[0] == "POST" and item[1].endswith("/posts")]
    assert len(post_calls) == 1
    history = client.get("/articles/" + article_id + "/publishing-history")
    assert history.json()[-1]["publishing_status"] == "published"


def test_scheduled_publish(client, monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs.get("json")))
        if url.endswith("/categories") and method == "GET":
            return FakeResponse([{"id": 3, "name": "Guides"}])
        if url.endswith("/tags") and method == "GET":
            return FakeResponse([{"id": 4, "name": "old-tag"}])
        if url.endswith("/posts") and method == "GET":
            return FakeResponse([])
        if url.endswith("/posts") and method == "POST":
            return FakeResponse({"id": 202, "link": "https://example.com/scheduled"}, 201)
        return FakeResponse({"error": url}, 500)

    site = make_site(client)
    make_writer(client)
    monkeypatch.setattr("backend.articles.google_service.get_document", lambda document_id: PLAIN_DOC)
    monkeypatch.setattr("backend.evaluator.run_chain", lambda packet: evaluation())
    monkeypatch.setattr("backend.wordpress.requests.request", fake_request)
    when = datetime.now(ZoneInfo("Asia/Kolkata")) + timedelta(days=2)
    created = submit(client, site["id"], data={
        "publishing_type": "scheduled",
        "scheduled_date": when.strftime("%Y-%m-%d"),
        "scheduled_time": when.strftime("%H:%M"),
    })
    assert created.status_code == 200
    article_id = created.json()["id"]
    assert client.post("/articles/" + article_id + "/process").status_code == 200
    assert client.post("/articles/" + article_id + "/evaluate").status_code == 200
    scheduled = client.post("/articles/" + article_id + "/publish")
    assert scheduled.status_code == 200
    assert scheduled.json()["status"] == "scheduled"
    payload = [item for item in calls if item[0] == "POST" and item[1].endswith("/posts")][0][2]
    assert payload["status"] == "future"
    assert payload["date_gmt"]
