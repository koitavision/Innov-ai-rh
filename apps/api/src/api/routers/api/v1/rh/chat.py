"""POST /api/v1/rh/chat — ask the Malian HR expert; the answer cites the legal corpus.

The answer streams as server-sent events (``{"type": "token"|"status"|"done"|"error"}``
frames, one JSON object per ``data:`` line) when ``stream`` is true, and comes back as one
JSON object otherwise. With ``web``, a veille pass first asks Mistral's web search for
recent public information; its findings join the prompt as clearly-labelled non-official
context and its sources are returned apart from the legal citations.
"""

import json
import time
from collections import defaultdict, deque
from typing import Literal

from api.rag.service import Chunk, service
from api.rag.veille import WebSource, maybe_veille
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from utils.mistral import MistralNotConfiguredError, caller_mistral_client

router = APIRouter()

# No length caps on the request: a question is as long as it is (a pasted contract, a long
# stored conversation), and rejecting it was breaking real usage. The embeddings API has its
# own per-input token budget, so the service truncates only what it embeds (see RagService);
# the full message always reaches the chat model.

# In-memory per-IP rate limit, one bucket per process: each Mistral call costs money, so a
# runaway client must not be able to spend the app's budget. The buckets cap their count so
# a flood of spoofed addresses cannot grow the table without bound.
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


class ChatMessage(BaseModel):
    # No length or content rules: a message is whatever the client stored, and an empty
    # one (a reply interrupted mid-stream) must never fail the whole conversation.
    role: Literal["user", "assistant"]
    content: str = ""


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1)
    top_k: int | None = Field(default=None, ge=1, le=20)
    web: bool = False
    stream: bool = False


class Citation(BaseModel):
    file: str
    title: str
    articles: str
    source_url: str
    score: float


class WebSourceOut(BaseModel):
    title: str
    url: str


class ChatResponse(BaseModel):
    answer: str
    citations: list[Citation]
    web_sources: list[WebSourceOut]
    model: str


def _citations_payload(hits: list[tuple[Chunk, float]]) -> list[Citation]:
    return [
        Citation(
            file=chunk.file,
            title=chunk.title,
            articles=chunk.articles,
            source_url=chunk.source_url,
            score=round(score, 4),
        )
        for chunk, score in hits
    ]


def _sources_payload(sources: list[WebSource]) -> list[WebSourceOut]:
    return [WebSourceOut(title=source.title, url=source.url) for source in sources]


def _sse(payload: dict) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _sse_chat(client: object, messages: list[dict[str, str]], top_k: int, question: str, web: bool):
    """Server-sent events: status while the veille runs, tokens as the answer streams, then a
    done event with the citations and web sources, or an error event."""
    try:
        if web:
            yield _sse({"type": "status", "text": "Veille web en cours…"})
        extra_context, web_sources = await maybe_veille(client, question, web)  # type: ignore[arg-type]
        async for event in service.answer_stream(client, messages, top_k, extra_context=extra_context):  # type: ignore[arg-type]
            if event[0] == "token":
                yield _sse({"type": "token", "text": event[1]})
            else:
                _, hits, model = event
                yield _sse(
                    {
                        "type": "done",
                        "citations": [citation.model_dump() for citation in _citations_payload(hits)],
                        "web_sources": [source.model_dump() for source in _sources_payload(web_sources)],
                        "model": model,
                    }
                )
    except Exception:  # noqa: BLE001 - the stream is open: report, never crash mid-flight
        yield _sse({"type": "error", "message": "L'appel au modèle a échoué. Réessayez dans un instant."})


@router.post(
    "",
    operation_id="rh_chat",
    summary="Ask the Malian HR expert (RAG over the legal corpus)",
    response_model=ChatResponse,
)
async def chat(request: ChatRequest, http_request: Request) -> ChatResponse | StreamingResponse:
    """Answer the last user message with the corpus as grounding, returning the citations used."""
    messages = [message.model_dump() for message in request.messages]
    if messages[-1]["role"] != "user":
        raise HTTPException(status_code=422, detail="The last message must come from the user.")
    if _rate_limited(http_request.client.host if http_request.client else "unknown"):
        raise HTTPException(status_code=429, detail="Trop de requêtes, réessayez dans une minute.")
    question = messages[-1]["content"]
    top_k = request.top_k or 8
    try:
        client = caller_mistral_client()
    except MistralNotConfiguredError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    if request.stream:
        return StreamingResponse(
            _sse_chat(client, messages, top_k, question, request.web),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    try:
        extra_context, web_sources = await maybe_veille(client, question, request.web)
        answer, hits, model = await service.answer(client, messages, top_k, extra_context=extra_context)
    except MistralNotConfiguredError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except Exception as error:  # noqa: BLE001 - an SDK failure is upstream's, not the caller's
        raise HTTPException(status_code=502, detail="L'appel au modèle a échoué. Réessayez dans un instant.") from error
    return ChatResponse(
        answer=answer,
        citations=_citations_payload(hits),
        web_sources=_sources_payload(web_sources),
        model=model,
    )
