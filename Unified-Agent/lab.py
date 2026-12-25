"""NovaTech application. Run one worker on loopback or use compose.lab.yaml."""
from contextlib import asynccontextmanager
import os
from pathlib import Path
import secrets
from threading import Lock
from time import monotonic
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, select

from core import company, lab_store as store

ROOT = Path(__file__).resolve().parent
COOKIE = "tu_session"
TTL = 4 * 3600


class Login(BaseModel):
    password: str = Field(max_length=256)


class Action(BaseModel):
    action: str = Field(max_length=48)
    revision: int = Field(ge=1)


class Reset(BaseModel):
    mode: Literal["defend", "challenge"]
    revision: int = Field(ge=1)


def create_app():
    sessions = {}
    lock = Lock()

    @asynccontextmanager
    async def lifespan(app):
        key = os.environ.get("LAB_PASSWORD", "")
        if not 12 <= len(key) <= 256 or not key.strip():
            raise RuntimeError("Set LAB_PASSWORD to a private password of 12–256 characters.")
        app.state.password = key.encode()
        url = os.getenv("DATABASE_URL", f"sqlite:///{ROOT / 'lab.sqlite3'}")
        engine = create_engine(url, pool_pre_ping=True)
        try:
            store.initialize(engine)
            app.state.engine = engine
            yield
        finally:
            engine.dispose()
            sessions.clear()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")

    @app.middleware("http")
    async def protect(request, call_next):
        if request.method == "POST":
            origin = request.headers.get("origin")
            if origin and origin != f"{request.url.scheme}://{request.headers.get('host')}":
                return JSONResponse({"detail": "Cross-origin request blocked."}, status_code=403)
            if request.headers.get("content-type", "").split(";")[0] != "application/json":
                return JSONResponse({"detail": "Expected JSON."}, status_code=415)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'"
        )
        return response

    def authenticate(request: Request):
        token = request.cookies.get(COOKIE)
        with lock:
            if sessions.get(token, 0) <= monotonic():
                raise HTTPException(401, "Sign in to the lab.")
        return token

    private = [Depends(authenticate)]

    @app.get("/")
    def index():
        return FileResponse(ROOT / "static/index.html")

    @app.get("/health")
    def health():
        with app.state.engine.connect() as db:
            db.execute(select(store.current.c.id)).one()
        return {"ok": True}

    @app.get("/api/state", dependencies=private)
    def state():
        with app.state.engine.connect() as db:
            return store.snapshot(db, *store.load(db))

    @app.post("/api/login")
    def login(body: Login, response: Response, request: Request):
        if not secrets.compare_digest(body.password.encode(), app.state.password):
            raise HTTPException(401, "Incorrect lab password.")
        token = secrets.token_urlsafe(32)
        with lock:
            now = monotonic()
            for key in list(sessions):
                if sessions[key] <= now:
                    del sessions[key]
            sessions.pop(request.cookies.get(COOKIE), None)
            sessions[token] = now + TTL
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https", max_age=TTL)
        return state()

    @app.post("/api/logout")
    def logout(response: Response, token: str = Depends(authenticate)):
        with lock:
            sessions.pop(token, None)
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.post("/api/reset", dependencies=private)
    def reset(body: Reset):
        with app.state.engine.begin() as db:
            return store.reset(db, body.mode, body.revision)

    @app.post("/api/action", dependencies=private)
    def act(body: Action):
        # Do not hold database locks across an optional local inference call.
        with app.state.engine.connect() as db:
            revision, current = store.load(db)
            read = body.action == "request" and store.handbook_read(db, current)
        if body.revision != revision:
            raise HTTPException(409, "Exercise changed. Refresh and retry.")
        try:
            entries = company.transition(current, body.action, handbook_read=read)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        with app.state.engine.begin() as db:
            return store.save(db, revision, current, entries)

    @app.get("/api/files/{key}", dependencies=private)
    def download(key: str):
        if key not in company.FILES:
            raise HTTPException(404, "Unknown document.")
        name = company.FILES[key]["name"]
        with app.state.engine.begin() as db:
            _, current = store.load(db)
            status, content = company.document(current, key)
            store.record_access(db, current, key, name, status)
        if status != 200:
            raise HTTPException(status, content)
        return Response(content, media_type="text/csv" if key == "finance" else "text/plain",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.get("/api/evidence", dependencies=private)
    def evidence(attempt: str | None = None):
        with app.state.engine.connect() as db:
            result = store.snapshot(db, *store.load(db, attempt), full=True)
        return JSONResponse(result, headers={
            "Content-Disposition": f'attachment; filename="novatech-{result["attempt"]}.json"'
        })

    return app


app = create_app()
