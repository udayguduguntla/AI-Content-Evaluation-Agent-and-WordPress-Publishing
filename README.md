<h1 align="center">LLM Content Evaluation API</h1>
 
<p align="center">
  An OpenAI agent with tool calling that scores article content on keywords and other checks.<br>
  Low score: the writer gets an email to revise. Good score: the article can be published to WordPress from the app.
</p>
<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.11%20%7C%203.12-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-API-009688?logo=fastapi&logoColor=white">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-psycopg-4169E1?logo=postgresql&logoColor=white">
  <img alt="OpenAI" src="https://img.shields.io/badge/OpenAI-gpt--4o--mini-412991?logo=openai&logoColor=white">
  <img alt="LangChain" src="https://img.shields.io/badge/LangChain-tool%20calling-1C3C3C">
  <img alt="WordPress" src="https://img.shields.io/badge/WordPress-REST%20API-21759B?logo=wordpress&logoColor=white">
  <img alt="Tests" src="https://img.shields.io/badge/tests-pytest-0A9EDC?logo=pytest&logoColor=white">
</p>
<p align="center">
  <a href="#what-it-does">What it does</a> ·
  <a href="#flow">Flow</a> ·
  <a href="#features">Features</a> ·
  <a href="#tech-stack">Tech stack</a> ·
  <a href="#folder-structure">Folders</a> ·
  <a href="#setup">Setup</a> ·
  <a href="#how-scoring-works">Scoring</a> ·
  <a href="#api-endpoints">API</a> ·
  <a href="#notes">Notes</a>
</p>
---
 
## What it does
 
Writers submit a Google Doc. An OpenAI agent reads it, uses two tools to count words and keywords, and scores it against a 7-part rubric.
Documents that score 80 or more are approved. Below 80, the writer gets a "revision required" email.
Approved documents are published to WordPress right away or scheduled for later.
 
## Flow
 
```text
Writer submits a Google Doc link          status: submitted
        |
        v
Process: read the Doc, make clean HTML,   status: processing
         check the images
        |
        v
Evaluate (agent with tools):
  count_words, keyword_stats  ->  rubric score out of 100
        |
        +-- 80 or more ----->  approved
        |
        +-- below 80 ------->  revision_required + email to the writer
                                   |
                                   v
                               Writer edits the Doc and resubmits
                               (new revision, back to Process)
 
Approved article
        |
        +-- publish now ----->  published
        |
        +-- scheduled ------->  scheduled (WordPress posts it at the set time)
```
 
A step that fails sets the status to `failed`, and the writer can try that step again.
 
## Features
 
| Area | What it does |
|---|---|
| **Roles** | An admin adds writers, switches them on or off, and manages WordPress websites. A writer sees only their own articles. |
| **Websites** | Supports multiple WordPress sites. Each has its own timezone and keyword guidelines. Application passwords are stored encrypted. |
| **Submission** | Google Docs link, primary and secondary keywords, minimum word count, categories, tags and optional images. |
| **Document** | The Doc is turned into clean HTML. Only a short list of tags is kept. |
| **Images** | Marked in the Doc like `<img>photo.jpg</img>`. Stored in Google Drive on upload, sent to the WordPress media library when publishing. One can be the featured image. |
| **Agent** | Calls tools for word and keyword counts, then returns scores, strengths, issues and suggestions. |
| **Suggestions** | Can suggest replacement tags (the writer accepts or keeps their own) and up to 3 extra keywords. |
| **History** | Every revision and evaluation is kept, so old scores stay visible after a resubmit. |
| **Email** | SMTP emails for submission, evaluation, approval, revision required, publishing and failures. Each one is written to a log table. |
| **Publishing** | Publish now, or schedule in the website's timezone. A publishing log is kept per article. An article is not posted twice: the stored post id and the slug are checked first. |
| **Frontend** | Plain HTML, CSS and JavaScript with five pages: login, dashboard, submit, article and websites. |
 
## Tech stack
 
| Part | What is used |
|---|---|
| Language | Python 3.11 or 3.12 |
| API | FastAPI, Uvicorn, signed session cookie |
| Database | PostgreSQL with psycopg and psycopg_pool, plain SQL |
| AI | OpenAI `gpt-4o-mini` through LangChain (tool calling and structured output) |
| Data checks | Pydantic |
| Google | Google Docs and Drive APIs with a service account |
| WordPress | WordPress REST API with `requests` |
| Email | SMTP with `smtplib` |
| Security | `cryptography` (Fernet) for stored passwords, `nh3` to clean HTML |
| Frontend | Plain HTML, one `style.css`, one `app.js` |
| Tests | pytest |
| Docker | Only to run PostgreSQL |
 
## Folder structure
 
```text
backend/
  main.py             FastAPI app, session cookie, serves the frontend
  config.py           Reads settings from the .env file
  database.py         Connection pool, small SQL helpers, allowed status changes
  auth.py             Login, logout, users and roles
  articles.py         Submit, process, resubmit, evaluate, images and tag routes
  processor.py        Google Doc to clean HTML, word and keyword counting helpers
  evaluator.py        Agent prompt, tools, tool loop, scoring and saving
  wordpress.py        WordPress sites, media upload, categories and tags, publish, schedule
  google_service.py   Google Docs and Drive calls
  email_service.py    SMTP emails and the email log
frontend/
  login.html          Login page
  dashboard.html      Article list, and writer management for admins
  submit.html         New article form
  article.html        One article: actions, images, revisions, evaluations
  sites.html          WordPress websites (admin)
  css/style.css       All styles
  js/app.js           All page code
database/
  schema.sql          Tables, created when the app starts
tests/
  conftest.py         Test settings and client (makes its own encryption key)
  test_auth.py        Login and user tests
  test_articles.py    Document conversion, submission and image tests
  test_integrations.py  Evaluation, publishing and scheduling tests with fake services
  test_evaluator.py   The two agent tools and the tool loop
docker-compose.yml    PostgreSQL only
requirements.txt      Pinned packages
pytest.ini            pytest settings
.env.example          Settings template
```
 
## Setup
 
**1. Start PostgreSQL** (it listens on port 5433):
 
```bash
docker compose up -d
```
 
**2. Copy the settings file and fill it in:**
 
```bash
cp .env.example .env
```
 
Make an encryption key and paste it after `ENCRYPTION_KEY=`:
 
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
 
Set `OPENAI_API_KEY` as well. Google and SMTP settings are covered in the [Notes](#notes).
 
**3. Create a virtual environment** with Python 3.11 or 3.12 and install the packages:
 
```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```
 
**4. Start the app** and open http://127.0.0.1:8000:
 
```bash
uvicorn backend.main:app --reload
```
 
The tables are created when the app starts. The first admin comes from `ADMIN_EMAIL` and `ADMIN_PASSWORD` in `.env`.
 
> [!WARNING]
> The default admin password (`admin123`) is for local demo only. Change it before anyone else uses the app.
 
**5. Run the tests:**
 
```bash
pytest
```
 
> [!NOTE]
> The tests use the same database as the app and clear its tables at the start of each test. Do not run them on data you want to keep. They use fake OpenAI, Google and WordPress answers, so they need no keys.
 
The login cookie is not https-only by default, so it works on `http://127.0.0.1`. When the site is served over https, set `COOKIE_SECURE=true` in `.env`.
 
## How scoring works
 
The model scores the article out of 100 using this rubric:
 
| Part | Points |
|---|---:|
| Relevance and search intent | 20 |
| Completeness | 15 |
| Readability | 15 |
| Structure | 15 |
| Keyword use and placement | 15 |
| Editorial quality (grammar) | 10 |
| Keyword guidelines and metadata | 10 |
| **Total** | **100** |
 
- **80 or more:** the article is approved and can be published.
- **Below 80:** the status becomes `revision_required` and the writer gets an email with the scores, issues and suggestions.
- Each part is checked against its maximum in code. A reply outside the limits is rejected.
- If the model call fails or the reply is not valid, it is tried once more. If it fails again, the article is marked `failed` and the writer can press Evaluate again.
### The two tools
 
The agent does not receive word or keyword counts in the prompt. It has to ask for them. Both tools read the article text of the current run, so the model only passes the keyword.
 
| Tool | Returns |
|---|---|
| `count_words()` | total word count, the minimum, and whether the minimum is met |
| `keyword_stats(keyword)` | how many times it appears, density in percent, and whether it is in the title, the introduction and the headings |
 
The prompt tells the model to call `count_words` once, call `keyword_stats` for the primary keyword and every secondary keyword, and optionally check up to 3 extra keywords it thinks the article should target.
The loop runs at most 5 rounds of tool calls. Then one last call returns the structured result (scores, strengths, issues, suggestions, suggested tags and suggested keywords).
Suggested extra keywords are saved inside the keyword analysis text, as a line like `Suggested extra keywords: a, b`.
 
The temperature is 0, but model scores can still vary a little between runs. The prompt asks the model to use the tools, and the code does not check that it did.
 
## API endpoints
 
Writers can use every endpoint except those marked admin.
 
<details>
<summary><b>Show all endpoints</b></summary>
<br>
| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/login` | Log in |
| POST | `/auth/logout` | Log out |
| GET | `/auth/me` | Current user |
| GET | `/auth/setup` | Service account email shown on the submit page |
| POST | `/auth/register` | Create a writer (admin) |
| GET | `/auth/users` | List users (admin) |
| PUT | `/auth/users/{id}/active` | Switch a user on or off (admin) |
| GET | `/sites` | List websites (writers see active ones only) |
| POST | `/sites` | Add a website (admin) |
| GET | `/sites/{id}` | One website |
| PUT | `/sites/{id}` | Edit a website (admin) |
| POST | `/sites/{id}/test-connection` | Check the WordPress login (admin) |
| GET | `/articles` | List articles |
| POST | `/articles` | Submit an article |
| GET | `/articles/{id}` | One article with revisions, evaluations and logs |
| GET | `/articles/{id}/status` | Status only |
| POST | `/articles/{id}/assets` | Add or retry images |
| POST | `/articles/{id}/process` | Read the Google Doc |
| POST | `/articles/{id}/resubmit` | Start a new revision |
| POST | `/articles/{id}/evaluate` | Run the agent |
| GET | `/articles/{id}/evaluations` | All evaluations of an article |
| GET | `/evaluations/{id}` | One evaluation |
| POST | `/articles/{id}/accept-suggested-tags` | Use the suggested tags |
| POST | `/articles/{id}/keep-original-tags` | Keep the writer's tags |
| POST | `/articles/{id}/publish` | Publish or schedule |
| GET | `/articles/{id}/publishing-history` | Publishing log |
 
</details>
## Notes
 
- This is a simplified rebuild of an internal tool. It is not the original code.
- The live parts need your own accounts: an OpenAI API key, a Google service account file (`GOOGLE_SERVICE_ACCOUNT_FILE`) with a Drive folder (`GOOGLE_DRIVE_FOLDER_ID`), and a WordPress site with an application password (entered on the Websites page). Share each Google Doc with the service account email. SMTP is optional: without it, emails are not sent and the failure is written to the email log.
- The automated tests use fake answers for OpenAI, Google and WordPress.
- The frontend (HTML, CSS and JavaScript) was created with ChatGPT assistance and reviewed by me. The backend is my own work.
 # AI-Content-Evaluation-Agent-and-WordPress-Publishing
