"""Embed the corpus and write ``apps/api/data/corpus/vectors.json``.

Run with the deployment's key: ``MISTRAL_API_KEY=… uv run --all-packages python tools/corpus/embed.py``
(from the repository root). The service ships and loads this file so a serverless cold start
embeds only the incoming question, never the 119-chunk corpus (see ``api/rag/service.py``).
"""

import asyncio
import json
import os
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[2] / "apps" / "api" / "src"
for entry in (str(_SRC),):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from api.rag.corpus import CORPUS_DIR, load_corpus  # noqa: E402
from api.rag.service import RagService  # noqa: E402
from mistralai.client import Mistral  # noqa: E402


async def main() -> None:
    api_key = os.environ.get("MISTRAL_API_KEY")
    if not api_key:
        raise SystemExit("MISTRAL_API_KEY is not set; nothing to embed with.")
    chunks = load_corpus(CORPUS_DIR)
    service = RagService(chunks=chunks, system_prompt="", vectors_path=None)
    client = Mistral(api_key=api_key)
    vectors = await service.embed_texts(client, [chunk.text for chunk in chunks])
    payload = {chunk.file: [round(value, 6) for value in vector] for chunk, vector in zip(chunks, vectors)}
    target = CORPUS_DIR / "vectors.json"
    target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {len(payload)} vectors to {target} ({target.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    asyncio.run(main())
