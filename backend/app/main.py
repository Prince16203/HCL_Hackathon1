"""FastAPI app. Run from backend/:  uvicorn app.main:app --reload --port 8000"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import config
from app.api import service
from app.api.routes import router


@asynccontextmanager
async def lifespan(app: FastAPI):
    service.startup()  # create tables, seed POs/shipments from the Excel on first run, demo users
    yield


app = FastAPI(title="Invoice Intelligence & Dispute Management", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)


@app.get("/health")
def health():
    return {"ok": True, "llm": bool(config.GEMINI_API_KEY), "model": config.LLM_MODEL}
