"""The RAG service: embed the corpus once per process, retrieve chunks, answer with citations."""

import asyncio
import json
import math
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from api.rag.corpus import CORPUS_DIR, Chunk, load_corpus, load_system_prompt
from env.rh import env as rh_env
from mistralai.client import Mistral

# The embeddings API rejects a request whose batch exceeds its token budget ("Too many tokens
# overall, split into more batches", code 3210). Chunks average ~4.8k characters (~1.4k tokens),
# so a fixed count of 64 overshoots by an order of magnitude. A character budget packs the small
# chunks most of the corpus is made of while keeping every request under the limit: ~45k chars
# is ~13k tokens, under the 16,384-token batch cap even with a few of the largest chunks aboard.
_EMBED_BATCH_CHARS = 45_000

# The embeddings API rejects a single input beyond its token budget, so a question of any
# length is embedded through its opening: the retrieval only needs the question's gist, and
# the full text still reaches the chat model untruncated.
_EMBED_QUERY_CHARS = 30_000

# The corpus is static, so its vectors are precomputed (tools/corpus/embed.py) and shipped
# alongside it. A serverless cold start then only embeds the incoming question — one call —
# instead of re-embedding 119 chunks inside the platform's request-time budget.
VECTORS_PATH = CORPUS_DIR / "vectors.json"


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = math.fsum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(math.fsum(x * x for x in a))
    norm_b = math.sqrt(math.fsum(x * x for x in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class RagService:
    """Holds the corpus and its embedding matrix; embeds lazily on the first request.

    Embedding needs a Mistral credential, which only exists inside a request (the gateway's
    caller token), so the cache fills on first use and lives for the process.
    """

    def __init__(
        self,
        chunks: list[Chunk] | None = None,
        system_prompt: str | None = None,
        vectors_path: Path | None = VECTORS_PATH,
    ) -> None:
        self.chunks = chunks if chunks is not None else load_corpus()
        self.system_prompt = system_prompt if system_prompt is not None else load_system_prompt()
        self._lock = asyncio.Lock()
        self._embedded = False
        self._attach_shipped_vectors(vectors_path)

    def _attach_shipped_vectors(self, vectors_path: Path | None) -> None:
        """Attach the precomputed vectors, keyed by chunk file; only when every chunk is
        covered does the process skip embedding — a stale or partial file falls back to
        embedding the corpus on demand, exactly as with no file at all."""
        if vectors_path is None or not vectors_path.is_file():
            return
        try:
            stored = json.loads(vectors_path.read_text(encoding="utf-8"))
        except ValueError:
            return
        if not isinstance(stored, dict):
            return
        attached = 0
        for index, chunk in enumerate(self.chunks):
            vector = stored.get(chunk.file)
            if isinstance(vector, list) and len(vector) > 0:
                self.chunks[index] = replace(chunk, vector=vector)
                attached += 1
        if self.chunks and attached == len(self.chunks):
            self._embedded = True

    @property
    def embedded(self) -> bool:
        return self._embedded

    async def embed_texts(self, client: Mistral, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        batch: list[str] = []
        used = 0
        for text in texts:
            if batch and used + len(text) > _EMBED_BATCH_CHARS:
                response = await client.embeddings.create_async(model=rh_env.rh_embedding_model, inputs=batch)
                vectors.extend([list(item.embedding) for item in response.data])
                batch, used = [], 0
            batch.append(text)
            used += len(text)
        if batch:
            response = await client.embeddings.create_async(model=rh_env.rh_embedding_model, inputs=batch)
            vectors.extend([list(item.embedding) for item in response.data])
        return vectors

    async def ensure_embedded(self, client: Mistral) -> None:
        if self._embedded:
            return
        async with self._lock:
            if self._embedded:
                return
            vectors = await self.embed_texts(client, [chunk.text for chunk in self.chunks])
            self.chunks = [
                Chunk(
                    file=chunk.file,
                    title=chunk.title,
                    source_url=chunk.source_url,
                    publisher=chunk.publisher,
                    kind=chunk.kind,
                    articles=chunk.articles,
                    text=chunk.text,
                    vector=vector,
                )
                for chunk, vector in zip(self.chunks, vectors)
            ]
            self._embedded = True

    def retrieve(self, query_vector: Sequence[float], top_k: int) -> list[tuple[Chunk, float]]:
        scored = [(_cosine(query_vector, chunk.vector), chunk) for chunk in self.chunks if chunk.vector]
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [(chunk, score) for score, chunk in scored[: max(1, top_k)]]

    def build_context(self, hits: list[tuple[Chunk, float]], max_chars: int) -> str:
        parts: list[str] = []
        total = 0
        for chunk, score in hits:
            header = f"### {chunk.title}"
            if chunk.articles:
                header += f" ({chunk.articles})"
            header += f" — source : {chunk.source_url}"
            part = f"{header}\n{chunk.text}"
            if total + len(part) > max_chars and parts:
                break
            parts.append(part)
            total += len(part)
        return "\n\n".join(parts)

    async def answer(
        self,
        client: Mistral,
        messages: list[dict[str, str]],
        top_k: int,
        extra_context: str = "",
    ) -> tuple[str, list[tuple[Chunk, float]], str]:
        """Answer the last user message, grounded in the corpus; returns (text, citations, model).

        ``extra_context`` is appended after the corpus: a host that gathers fresh outside
        information (web search) passes it here, and the prompt keeps it clearly apart from
        the official texts the citations come from.
        """
        await self.ensure_embedded(client)
        query = messages[-1]["content"]
        query_vector = (await self.embed_texts(client, [query[:_EMBED_QUERY_CHARS]]))[0]
        hits = self.retrieve(query_vector, top_k)
        context = self.build_context(hits, rh_env.rh_max_context_chars)
        if extra_context:
            context = f"{context}\n\n{extra_context}"
        system = f"{self.system_prompt}\n{context}"
        # Empty messages (an interrupted reply) carry no context: drop them from the history.
        history = [message for message in messages[:-1] if message["content"].strip()][-rh_env.rh_history_limit :]
        chat_messages = [{"role": "system", "content": system}]
        chat_messages.extend({"role": message["role"], "content": message["content"]} for message in history)
        chat_messages.append({"role": "user", "content": query})
        response = await client.chat.complete_async(
            model=rh_env.rh_model,
            messages=chat_messages,
            temperature=0.2,
            max_tokens=2048,
        )
        choice = response.choices[0]
        text = choice.message.content
        if isinstance(text, str):
            return text, hits, rh_env.rh_model
        if isinstance(text, list):
            parts: list[str] = []
            for part in text:
                # Reasoning models answer with typed chunks: ThinkingChunk (its `thinking` field
                # holds a TextChunk) is dropped, TextChunk contributes its `text`.
                if isinstance(part, str):
                    parts.append(part)
                elif isinstance(part, dict):
                    value = part.get("text", "")
                    parts.append(value if isinstance(value, str) else "")
                else:
                    value = getattr(part, "text", None)
                    if isinstance(value, str):
                        parts.append(value)
            return "".join(parts), hits, rh_env.rh_model
        return str(text), hits, rh_env.rh_model

    async def answer_stream(
        self,
        client: Mistral,
        messages: list[dict[str, str]],
        top_k: int,
        extra_context: str = "",
    ):
        """Streaming variant of ``answer``: yields ("token", text) events, then a final
        ("done", hits, model) event, so a host can render the answer as it arrives."""
        await self.ensure_embedded(client)
        query = messages[-1]["content"]
        query_vector = (await self.embed_texts(client, [query[:_EMBED_QUERY_CHARS]]))[0]
        hits = self.retrieve(query_vector, top_k)
        context = self.build_context(hits, rh_env.rh_max_context_chars)
        if extra_context:
            context = f"{context}\n\n{extra_context}"
        system = f"{self.system_prompt}\n{context}"
        # Empty messages (an interrupted reply) carry no context: drop them from the history.
        history = [message for message in messages[:-1] if message["content"].strip()][-rh_env.rh_history_limit :]
        chat_messages = [{"role": "system", "content": system}]
        chat_messages.extend({"role": message["role"], "content": message["content"]} for message in history)
        chat_messages.append({"role": "user", "content": query})
        stream = await client.chat.stream_async(
            model=rh_env.rh_model,
            messages=chat_messages,
            temperature=0.2,
            max_tokens=2048,
        )
        async for event in stream:
            # The SDK has yielded two shapes: newer ones wrap each chunk in a CompletionEvent
            # (the chunk lives under ``.data``), older ones yield the CompletionChunk itself
            # (``.choices`` at the top). Accept both so the pinned and the floating SDK both stream.
            chunk = getattr(event, "data", None)
            if chunk is None and hasattr(event, "choices"):
                chunk = event
            choices = getattr(chunk, "choices", None) if chunk is not None else None
            if not choices:
                continue
            delta = choices[0].delta
            content = delta.content
            if isinstance(content, str) and content:
                yield "token", content
            elif isinstance(content, list):
                for part in content:
                    if isinstance(part, dict):
                        value = part.get("text", "")
                        if isinstance(value, str) and value:
                            yield "token", value
                    else:
                        value = getattr(part, "text", None)
                        if isinstance(value, str) and value:
                            yield "token", value
        yield "done", hits, rh_env.rh_model


service = RagService()
