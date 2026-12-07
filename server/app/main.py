import os
from contextlib import asynccontextmanager
from fastapi import FastAPI

from app.database import engine, Base, DATA_DIR
from app.models import models  # noqa: F401 -- import so tables register on Base before create_all
from app.routers import auth, employees, sessions, screenshots, region, eod, managers, updates
from app.utils.retention import start_retention_worker

Base.metadata.create_all(bind=engine)
os.makedirs(os.path.join(DATA_DIR, "screenshots"), exist_ok=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    start_retention_worker()
    yield


# No CORS middleware: the clients are desktop apps, not browsers, so it isn't needed.
# Screenshots are served through an authenticated route in routers/screenshots.py.
app = FastAPI(title="Watchtower", version="0.3.0", lifespan=lifespan)

app.include_router(auth.router)
app.include_router(employees.router)
app.include_router(sessions.router)
app.include_router(screenshots.router)
app.include_router(region.router)
app.include_router(eod.router)
app.include_router(managers.router)
app.include_router(updates.router)


@app.get("/health")
def health():
    return {"status": "ok"}