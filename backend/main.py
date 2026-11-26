from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from backend.articles import router as article_router
from backend.auth import ensure_admin, router as auth_router
from backend.config import settings
from backend.database import close_pool, init_schema, open_pool
from backend.wordpress import router as wordpress_router

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"


@asynccontextmanager
async def lifespan(app):
    open_pool()
    init_schema()
    ensure_admin()
    yield
    close_pool()


app = FastAPI(title="Content Evaluation", lifespan=lifespan)
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    same_site="lax",
    # Keep this false for http://127.0.0.1. Set COOKIE_SECURE=true when the site is served over https.
    https_only=settings.cookie_secure,
    max_age=60 * 60 * 24 * 7,
)
app.include_router(auth_router)
app.include_router(article_router)
app.include_router(wordpress_router)


@app.get("/")
def home():
    return RedirectResponse("/login.html")


app.mount("/", StaticFiles(directory=FRONTEND), name="frontend")
