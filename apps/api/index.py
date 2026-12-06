"""Vercel serverless entry for the Innov AI RH API.

Standalone ASGI app that reuses the RAG service, corpus and web veille of apps/api but
authenticates against the Mistral API with MISTRAL_API_KEY, since Vercel has no Mistral
Apps gateway to provide a caller token. Routes mirror apps/api/src/api/routers/api/v1/rh.
"""

import json
import os
import sys
import time
import traceback
from collections import defaultdict, deque
from pathlib import Path

_SRC = Path(__file__).resolve().parent
for entry in (str(_SRC / "src"), str(_SRC)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.responses import JSONResponse, StreamingResponse  # noqa: E402
from mistralai.client import Mistral  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402
from typing import Literal  # noqa: E402

from api.rag.service import service  # noqa: E402
from api.rag.veille import maybe_veille  # noqa: E402
from api.routers.api.v1.rh.sources import router as sources_router  # noqa: E402
from api.routers.api.v1.rh.status import router as status_router  # noqa: E402

app = FastAPI(title="INNOV RH Mali", docs_url=None, redoc_url=None, openapi_url=None)

# In-memory per-IP rate limit, best effort on serverless: each instance keeps its own
# bucket, which still caps a single hot instance from burning the Mistral budget. The
# table caps its own size so a flood of spoofed peers cannot grow it without bound.
_RATE_LIMIT = 15
_RATE_WINDOW_SECONDS = 60
_MAX_BUCKETS = 10_000
_buckets: dict[str, deque[float]] = defaultdict(deque)


def _rate_limited(host: str) -> bool:
    now = time.monotonic()
    if len(_buckets) > _MAX_BUCKETS:
        _buckets.clear()
    bucket = _buckets[host]
    while bucket and now - bucket[0] > _RATE_WINDOW_SECONDS:
        bucket.popleft()
    if len(bucket) >= _RATE_LIMIT:
        return True
    bucket.append(now)
    return False


# Opt-in gate: unlike the Mistral Apps deployment, nothing here vouches for the caller, so
# anyone who finds the URL spends this deployment's own MISTRAL_API_KEY. Setting RH_API_KEY
# makes every /api/v1 call require it as the X-Api-Key header; leave it unset for a public
# web frontend that cannot hold a secret, and rely on the rate limit above.
_GATE_KEY = os.environ.get("RH_API_KEY")


@app.middleware("http")
async def _gate_and_secure(request: Request, call_next):
    if _GATE_KEY is not None and request.url.path.startswith("/api/v1"):
        if request.headers.get("X-Api-Key") != _GATE_KEY:
            return JSONResponse({"detail": "X-Api-Key missing or invalid."}, status_code=401)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


def _mistral_client() -> Mistral:
    api_key = os.environ.get("MISTRAL_API_KEY")
    if not api_key:
        raise HTTPException(status_code=503, detail="MISTRAL_API_KEY is not configured.")
    return Mistral(api_key=api_key)


class ChatMessage(BaseModel):
    # No length or content rules: an empty message (a reply interrupted mid-stream) must
    # never fail the whole conversation.
    role: Literal["user", "assistant"]
    content: str = ""


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1)
    top_k: int | None = Field(default=None, ge=1, le=20)
    web: bool = False
    stream: bool = True


class Citation(BaseModel):
    file: str
    title: str
    articles: str
    source_url: str
    score: float


class WebSource(BaseModel):
    title: str
    url: str


class ChatResponse(BaseModel):
    answer: str
    citations: list[Citation]
    web_sources: list[WebSource]
    model: str


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


def _citations_payload(hits) -> list[dict]:
    return [
        {
            "file": chunk.file,
            "title": chunk.title,
            "articles": chunk.articles,
            "source_url": chunk.source_url,
            "score": round(score, 4),
        }
        for chunk, score in hits
    ]


@app.post("/api/v1/rh/chat")
async def chat(request: ChatRequest, http_request: Request):
    messages = [message.model_dump() for message in request.messages]
    if messages[-1]["role"] != "user":
        raise HTTPException(status_code=422, detail="The last message must come from the user.")
    if _rate_limited(http_request.client.host if http_request.client else "unknown"):
        raise HTTPException(status_code=429, detail="Trop de requêtes, réessayez dans une minute.")
    client = _mistral_client()
    question = messages[-1]["content"]
    top_k = request.top_k or 8

    if request.stream:
        return StreamingResponse(
            _sse_chat(client, messages, top_k, question, request.web),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    extra_context, web_sources = await maybe_veille(client, question, request.web)
    try:
        answer, hits, model = await service.answer(client, messages, top_k, extra_context=extra_context)
    except Exception as error:  # noqa: BLE001 - the failure is upstream's; the detail is not the caller's
        traceback.print_exc(file=sys.stderr)
        raise HTTPException(status_code=502, detail="L'appel au modèle a échoué. Réessayez dans un instant.") from error
    return ChatResponse(
        answer=answer,
        citations=[Citation(**item) for item in _citations_payload(hits)],
        web_sources=[WebSource(title=source.title, url=source.url) for source in web_sources],
        model=model,
    )


async def _sse_chat(client: Mistral, messages: list[dict], top_k: int, question: str, web: bool):
    """Server-sent events: token events as the answer streams, then a done event with the
    citations and web sources, or an error event."""
    try:
        if web:
            yield _sse({"type": "status", "text": "Veille web en cours…"})
        extra_context, web_sources = await maybe_veille(client, question, web)
        print(f"[rh] veille done, embedding corpus (chunks={len(service.chunks)}, embedded={service.embedded})", file=sys.stderr)
        async for event in service.answer_stream(client, messages, top_k, extra_context=extra_context):
            if event[0] == "token":
                yield _sse({"type": "token", "text": event[1]})
            else:
                _, hits, model = event
                print(f"[rh] stream done, hits={len(hits)}, model={model}", file=sys.stderr)
                yield _sse(
                    {
                        "type": "done",
                        "citations": _citations_payload(hits),
                        "web_sources": [{"title": source.title, "url": source.url} for source in web_sources],
                        "model": model,
                    }
                )
    except Exception:  # noqa: BLE001 - the stream is open: report, never crash mid-flight
        traceback.print_exc(file=sys.stderr)
        yield _sse({"type": "error", "message": "L'appel au modèle a échoué. Réessayez dans un instant."})


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


app.include_router(sources_router, prefix="/api/v1/rh/sources")
app.include_router(status_router, prefix="/api/v1/rh/status")
