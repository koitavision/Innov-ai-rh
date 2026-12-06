"""Tests for the Malian HR RAG assistant: corpus, retrieval, and the chat route."""

import json
import re
from dataclasses import replace
from types import SimpleNamespace

import pytest
from api.rag.corpus import CORPUS_DIR, load_corpus, load_system_prompt, parse_document
from api.rag.service import RagService
from api.routers.api.v1.rh import chat as chat_module
from fastapi.testclient import TestClient
from conftest import build_app

KEYWORDS = ["durée légale du travail ne peut", "préavis", "SMIG", "indemnité de licenciement"]


def fake_vector(text: str) -> list[float]:
    lowered = re.sub(r"\s+", " ", text).lower()
    return [1.0 if keyword.lower() in lowered else 0.0 for keyword in KEYWORDS]


class FakeEmbeddings:
    async def create_async(self, *, model: str, inputs: list[str], **kwargs: object) -> object:
        return SimpleNamespace(data=[SimpleNamespace(embedding=fake_vector(text)) for text in inputs])


class FakeChat:
    async def complete_async(self, *, model: str, messages: list[dict[str, str]], **kwargs: object) -> object:
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="Réponse de test, art. 131 du Code du travail."))]
        )


class FakeClient:
    def __init__(self) -> None:
        self.embeddings = FakeEmbeddings()
        self.chat = FakeChat()


class FakeStream:
    """An async iterator of chat.completion.chunk events, as the SDK's stream yields them."""

    def __init__(self, chunks: list[SimpleNamespace]) -> None:
        self._chunks = chunks

    def __aiter__(self) -> "FakeStream":
        return self

    async def __anext__(self) -> SimpleNamespace:
        if not self._chunks:
            raise StopAsyncIteration
        return self._chunks.pop(0)


class FakeStreamingChat:
    def __init__(self, chunks: list[SimpleNamespace]) -> None:
        self._chunks = chunks

    async def stream_async(self, *, model: str, messages: list[dict[str, str]], **kwargs: object) -> FakeStream:
        return FakeStream(list(self._chunks))


class FakeStreamingClient:
    def __init__(self) -> None:
        self.embeddings = FakeEmbeddings()
        self.chat = FakeStreamingChat(
            [
                SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="Réponse "))]),
                SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="en flux, art. 131."))]),
                SimpleNamespace(choices=[]),
            ]
        )


class FakeEventedStreamingChat:
    """The newer SDK's stream: each event wraps the chunk under ``data``."""

    def __init__(self, chunks: list[SimpleNamespace]) -> None:
        self._chunks = chunks

    async def stream_async(self, *, model: str, messages: list[dict[str, str]], **kwargs: object) -> FakeStream:
        return FakeStream([SimpleNamespace(data=chunk) for chunk in self._chunks])


class FakeEventedStreamingClient:
    def __init__(self) -> None:
        self.embeddings = FakeEmbeddings()
        self.chat = FakeEventedStreamingChat(
            [
                SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="Réponse "))]),
                SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="en flux, art. 131."))]),
                SimpleNamespace(choices=[]),
            ]
        )


@pytest.fixture
def app() -> object:
    return build_app()


@pytest.fixture(autouse=True)
def fresh_rate_buckets():
    """The chat route's per-IP buckets are module state; each test starts with a clean bucket."""
    chat_module._buckets.clear()
    yield
    chat_module._buckets.clear()


def test_corpus_loads_with_front_matter() -> None:
    chunks = load_corpus(CORPUS_DIR)
    assert len(chunks) >= 50
    for chunk in chunks:
        assert chunk.title
        assert len(chunk.text) > 100
        assert chunk.source_url.startswith("http")
    prompt = load_system_prompt()
    assert "Mali" in prompt


def test_parse_document_reads_front_matter() -> None:
    path = next(CORPUS_DIR.glob("code-du-travail-consolide-*.md"))
    chunk = parse_document(path)
    assert chunk.kind == "loi"
    assert chunk.title.startswith("Code du travail")
    assert "sgg-mali.ml" in chunk.source_url


def test_retrieval_ranks_the_relevant_chunk_first() -> None:
    service = RagService(chunks=load_corpus(CORPUS_DIR), system_prompt="prompt")
    service.chunks = [replace(chunk, vector=fake_vector(chunk.text)) for chunk in service.chunks]
    hits = service.retrieve([1.0, 0.0, 0.0, 0.0], top_k=5)
    assert hits
    assert "durée légale du travail ne peut" in hits[0][0].text


def test_shipped_vectors_skip_embedding(tmp_path) -> None:
    """The precomputed vectors.json covers every chunk: the process never embeds the corpus."""
    chunks = load_corpus(CORPUS_DIR)
    vectors_path = tmp_path / "vectors.json"
    vectors_path.write_text(json.dumps({chunk.file: fake_vector(chunk.text) for chunk in chunks}))
    service = RagService(chunks=load_corpus(CORPUS_DIR), system_prompt="prompt", vectors_path=vectors_path)
    assert service.embedded is True
    hits = service.retrieve([1.0, 0.0, 0.0, 0.0], top_k=5)
    assert hits
    assert "durée légale du travail ne peut" in hits[0][0].text


def test_partial_shipped_vectors_fall_back_to_embedding(tmp_path) -> None:
    """A stale or partial file attaches what it has and still embeds the rest on demand."""
    chunks = load_corpus(CORPUS_DIR)
    vectors_path = tmp_path / "vectors.json"
    vectors_path.write_text(json.dumps({chunks[0].file: fake_vector(chunks[0].text)}))
    service = RagService(chunks=load_corpus(CORPUS_DIR), system_prompt="prompt", vectors_path=vectors_path)
    assert service.embedded is False
    assert service.chunks[0].vector, "the covered chunk still gets its vector attached"


def test_chat_answers_with_citations(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    service = chat_module.service
    service.chunks = [replace(chunk, vector=fake_vector(chunk.text)) for chunk in service.chunks]
    service._embedded = True
    monkeypatch.setattr(service, "embed_texts", lambda client, texts: _async_fake(texts))
    monkeypatch.setattr(chat_module, "caller_mistral_client", lambda: FakeClient())

    response = client.post(
        "/api/v1/rh/chat",
        json={"messages": [{"role": "user", "content": "La durée légale du travail ne peut excéder combien d'heures par semaine au Mali ?"}]},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["answer"].startswith("Réponse de test")
    assert data["citations"]
    assert data["citations"][0]["file"].startswith("code-du-travail-consolide")
    assert data["model"]


def test_chat_accepts_empty_content_messages(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """An interrupted reply can leave an empty assistant message in the stored history;
    it must never fail the conversation (this is what produced the 422s)."""
    service = chat_module.service
    service.chunks = [replace(chunk, vector=fake_vector(chunk.text)) for chunk in service.chunks]
    service._embedded = True
    monkeypatch.setattr(service, "embed_texts", lambda client, texts: _async_fake(texts))
    monkeypatch.setattr(chat_module, "caller_mistral_client", lambda: FakeClient())
    response = client.post(
        "/api/v1/rh/chat",
        json={
            "messages": [
                {"role": "user", "content": "Bonjour"},
                {"role": "assistant", "content": ""},
                {"role": "user", "content": "salut"},
            ]
        },
    )
    assert response.status_code == 200
    assert response.json()["answer"].startswith("Réponse de test")


def test_chat_rejects_a_last_message_not_from_the_user(client: TestClient) -> None:
    response = client.post(
        "/api/v1/rh/chat",
        json={"messages": [{"role": "user", "content": "Bonjour"}, {"role": "assistant", "content": "Salut"}]},
    )
    assert response.status_code == 422


def test_chat_rejects_an_empty_history(client: TestClient) -> None:
    response = client.post("/api/v1/rh/chat", json={"messages": []})
    assert response.status_code == 422


def test_chat_accepts_a_very_long_message(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """A question is as long as it is: a pasted contract must not be refused."""
    service = chat_module.service
    service.chunks = [replace(chunk, vector=fake_vector(chunk.text)) for chunk in service.chunks]
    service._embedded = True
    monkeypatch.setattr(service, "embed_texts", lambda client, texts: _async_fake(texts))
    monkeypatch.setattr(chat_module, "caller_mistral_client", lambda: FakeClient())
    response = client.post(
        "/api/v1/rh/chat",
        json={"messages": [{"role": "user", "content": "a" * 20_000}]},
    )
    assert response.status_code == 200
    assert response.json()["answer"].startswith("Réponse de test")


def test_chat_accepts_a_long_stored_history(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """A stored conversation runs long; only its tail reaches the prompt, none of it is refused."""
    service = chat_module.service
    service.chunks = [replace(chunk, vector=fake_vector(chunk.text)) for chunk in service.chunks]
    service._embedded = True
    monkeypatch.setattr(service, "embed_texts", lambda client, texts: _async_fake(texts))
    monkeypatch.setattr(chat_module, "caller_mistral_client", lambda: FakeClient())
    messages = [
        {"role": "user" if i % 2 == 0 else "assistant", "content": f"message {i}"} for i in range(101)
    ]
    messages.append({"role": "user", "content": "Et maintenant ?"})
    response = client.post("/api/v1/rh/chat", json={"messages": messages})
    assert response.status_code == 200
    assert response.json()["answer"].startswith("Réponse de test")


def test_chat_streams_tokens_over_sse(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    service = chat_module.service
    service.chunks = [replace(chunk, vector=fake_vector(chunk.text)) for chunk in service.chunks]
    service._embedded = True
    monkeypatch.setattr(service, "embed_texts", lambda client, texts: _async_fake(texts))
    monkeypatch.setattr(chat_module, "caller_mistral_client", lambda: FakeStreamingClient())

    response = client.post(
        "/api/v1/rh/chat",
        json={
            "messages": [
                {"role": "user", "content": "La durée légale du travail ne peut excéder combien d'heures ?"}
            ],
            "stream": True,
        },
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    payloads = [
        json.loads(frame[len("data: ") :])
        for frame in response.text.split("\n\n")
        if frame.startswith("data: ")
    ]
    tokens = [payload for payload in payloads if payload["type"] == "token"]
    done = [payload for payload in payloads if payload["type"] == "done"]
    assert "".join(payload["text"] for payload in tokens) == "Réponse en flux, art. 131."
    assert done, "the stream must end with a done event"
    assert done[0]["citations"]
    assert done[0]["web_sources"] == []
    assert done[0]["model"]


def test_chat_streams_tokens_with_the_evented_sdk_shape(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """mistralai 3.9+ wraps each chunk in a CompletionEvent whose ``data`` holds it."""
    service = chat_module.service
    service.chunks = [replace(chunk, vector=fake_vector(chunk.text)) for chunk in service.chunks]
    service._embedded = True
    monkeypatch.setattr(service, "embed_texts", lambda client, texts: _async_fake(texts))
    monkeypatch.setattr(chat_module, "caller_mistral_client", lambda: FakeEventedStreamingClient())

    response = client.post(
        "/api/v1/rh/chat",
        json={"messages": [{"role": "user", "content": "SMIG ?"}], "stream": True},
    )
    assert response.status_code == 200
    payloads = [
        json.loads(frame[len("data: ") :])
        for frame in response.text.split("\n\n")
        if frame.startswith("data: ")
    ]
    tokens = [payload for payload in payloads if payload["type"] == "token"]
    assert "".join(payload["text"] for payload in tokens) == "Réponse en flux, art. 131."


def test_chat_rate_limits_a_burst(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    service = chat_module.service
    service.chunks = [replace(chunk, vector=fake_vector(chunk.text)) for chunk in service.chunks]
    service._embedded = True
    monkeypatch.setattr(service, "embed_texts", lambda client, texts: _async_fake(texts))
    monkeypatch.setattr(chat_module, "caller_mistral_client", lambda: FakeClient())
    payload = {"messages": [{"role": "user", "content": "Quel est le SMIG au Mali ?"}]}

    for _ in range(chat_module._RATE_LIMIT):
        assert client.post("/api/v1/rh/chat", json=payload).status_code == 200
    assert client.post("/api/v1/rh/chat", json=payload).status_code == 429


def test_sources_and_status_endpoints(client: TestClient) -> None:
    sources = client.get("/api/v1/rh/sources")
    assert sources.status_code == 200
    assert sources.json()["count"] >= 10
    assert sources.json()["chunks"] >= 50
    status = client.get("/api/v1/rh/status")
    assert status.status_code == 200
    assert status.json()["chunks"] >= 50


async def _async_fake(texts: list[str]) -> list[list[float]]:
    return [fake_vector(text) for text in texts]
