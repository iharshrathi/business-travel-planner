"""FastAPI application. Run with:  uvicorn app.main:app --reload"""
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .config import Settings
from .database import create_tables, make_engine, make_session_factory
from .llm import LLMClient
from .rag.store import KnowledgeIndex
from .routes import approvals, auth, insights, trips
from .tools import build_registry
from .workflow.service import Services

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("travel")


def create_app(settings: Settings | None = None, services: Services | None = None, engine=None) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = engine or make_engine(settings.database_url)
    create_tables(engine)
    services = services or Services(settings, build_registry(settings, KnowledgeIndex()), LLMClient(settings))

    app = FastAPI(title="Business Travel Planner (agentic)", version="1.0.0")
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])
    app.state.session_factory = make_session_factory(engine)
    app.state.services = services
    for module in (auth, trips, approvals, insights):
        app.include_router(module.router)

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    log.info("Started. LLM mode: %s", services.llm.mode)
    return app


_app = None


def __getattr__(name):
    """`uvicorn app.main:app` builds the app on first use (importing this module has no side effects)."""
    global _app
    if name == "app":
        if _app is None:
            _app = create_app()
        return _app
    raise AttributeError(name)
