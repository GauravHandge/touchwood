from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import get_settings
from app.database.session import Base, SessionLocal, engine
import app.models  # noqa: F401
from app.routers import ai, auth, candidates, dashboards, hierarchy, interviews, jobs, notifications, reports
from app.services.automation_service import start_scheduler, stop_scheduler
from app.utils.seed import seed_database

settings = get_settings()
FRONTEND_DIR = Path(__file__).resolve().parents[2] / "frontend"


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    # Safe additive column migration for existing SQLite / PostgreSQL databases
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    user_cols = {col["name"] for col in insp.get_columns("users")} if insp.has_table("users") else set()
    if "needs_setup" not in user_cols:
        with engine.begin() as conn:
            default_expr = "FALSE" if engine.dialect.name == "postgresql" else "0"
            conn.execute(text(f"ALTER TABLE users ADD COLUMN needs_setup BOOLEAN NOT NULL DEFAULT {default_expr}"))
    db = SessionLocal()
    try:
        seed_database(db)
    finally:
        db.close()
    start_scheduler()
    yield
    stop_scheduler()


app = FastAPI(
    title=settings.APP_NAME,
    description="Enterprise AI-Powered Recruitment Management System for Touchwood World",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={"detail": f"Internal server error: {str(exc)}" if settings.DEBUG else "Internal server error."},
    )


# Register API Routers
app.include_router(auth.router)
app.include_router(hierarchy.router)
app.include_router(jobs.router)
app.include_router(candidates.router)
app.include_router(interviews.router)
app.include_router(ai.router)
app.include_router(dashboards.router)
app.include_router(notifications.router)
app.include_router(reports.router)


@app.get("/api/health")
def health_check():
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "database_dialect": engine.dialect.name,
        "groq_configured": bool(settings.GROQ_API_KEY),
    }


# Serve Frontend Static Assets & Pages
if FRONTEND_DIR.exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIR / "assets")), name="assets")
    for sub in ["dashboards", "candidates", "interviews", "hierarchy", "ai", "reports", "notifications"]:
        sub_dir = FRONTEND_DIR / sub
        if sub_dir.exists():
            app.mount(f"/{sub}", StaticFiles(directory=str(sub_dir), html=True), name=sub)

    @app.get("/")
    def serve_index():
        return FileResponse(str(FRONTEND_DIR / "index.html"))

    @app.get("/{page_name}.html")
    def serve_root_html(page_name: str):
        target = FRONTEND_DIR / f"{page_name}.html"
        if target.exists():
            return FileResponse(str(target))
        return FileResponse(str(FRONTEND_DIR / "index.html"))

