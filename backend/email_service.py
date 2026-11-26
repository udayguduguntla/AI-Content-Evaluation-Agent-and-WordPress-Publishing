import html
import smtplib
import uuid
from email.message import EmailMessage

from backend.config import settings
from backend.database import execute


def send_email(recipient, subject, html_body, kind, article_id=None):
    status = "sent"
    error = None
    try:
        if settings.smtp_host == "":
            raise RuntimeError("SMTP is not configured")
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = settings.smtp_from
        message["To"] = recipient
        message.set_content("Please view this email in HTML.")
        message.add_alternative(html_body, subtype="html")
        if settings.smtp_port == 465:
            server = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=20)
        else:
            server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20)
            server.starttls()
        if settings.smtp_username:
            server.login(settings.smtp_username, settings.smtp_password)
        server.send_message(message)
        server.quit()
    except Exception as exc:
        status = "failed"
        error = str(exc)
    try:
        execute(
            """
            INSERT INTO email_logs
            (id, article_id, recipient, notification_type, status, error_message)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (uuid.uuid4(), article_id, recipient, kind, status, error),
        )
    except Exception:
        return "failed"
    return status


def lines(items):
    if not items:
        return "<li>None</li>"
    return "".join("<li>" + html.escape(str(item)) + "</li>" for item in items)


def build_message(kind, article, extra):
    title = html.escape(article["article_title"])
    link = html.escape(settings.app_base_url + "/article.html?id=" + str(article["id"]))
    if kind == "submission":
        subject = "Article submitted: " + article["article_title"]
        body = "<p>Your article <strong>" + title + "</strong> was submitted.</p>"
    elif kind == "evaluation_completed":
        subject = "Evaluation completed: " + article["article_title"]
        body = "<p><strong>" + title + "</strong> scored " + html.escape(str(extra.get("overall_score", ""))) + ".</p>"
    elif kind == "revision_required":
        subject = "Revision required: " + article["article_title"]
        scores = extra.get("scores") or {}
        score_lines = []
        for name, value in scores.items():
            score_lines.append(name + ": " + str(value))
        body = (
            "<p><strong>" + title + "</strong> scored "
            + html.escape(str(extra.get("overall_score", "")))
            + " and needs revision.</p>"
            + "<p>Category scores</p><ul>" + lines(score_lines) + "</ul>"
            + "<p>Issues</p><ul>" + lines(extra.get("issues")) + "</ul>"
            + "<p>Suggestions</p><ul>" + lines(extra.get("suggestions")) + "</ul>"
        )
    elif kind == "approved":
        subject = "Article approved: " + article["article_title"]
        body = "<p><strong>" + title + "</strong> scored " + html.escape(str(extra.get("overall_score", ""))) + " and is approved.</p>"
    elif kind == "published":
        subject = "Article published: " + article["article_title"]
        body = "<p><strong>" + title + "</strong> was published.</p><p>" + html.escape(extra.get("url", "")) + "</p>"
    elif kind == "scheduled":
        subject = "Article scheduled: " + article["article_title"]
        body = "<p><strong>" + title + "</strong> was scheduled.</p><p>" + html.escape(extra.get("url", "")) + "</p>"
    else:
        subject = "Publishing failed: " + article["article_title"]
        body = "<p>Publishing failed for <strong>" + title + "</strong>.</p><p>" + html.escape(extra.get("error", "")) + "</p>"
    body += '<p><a href="' + link + '">Open the article</a></p>'
    return subject, "<html><body>" + body + "</body></html>"


def notify(kind, user, article, extra=None):
    subject, body = build_message(kind, article, extra or {})
    return send_email(user["email"], subject, body, kind, article["id"])
