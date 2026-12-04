"""The optional web-veille pass: fresh public information, kept apart from the legal corpus.

One turn of Mistral's Conversations API with its ``web_search`` tool gathers recent
developments around the question; the findings are injected into the grounded answer as
clearly-labelled non-official context, and the sources are returned to the caller apart
from the legal citations. It is an enhancement, never a hard failure: any error returns
no findings rather than failing the answer.
"""

import json
import os
from collections.abc import Sequence

from mistralai.client import Mistral

VEILLE_MODEL = os.environ.get("RH_VEILLE_MODEL", "mistral-small-latest")

VEILLE_INSTRUCTIONS = (
    "Tu es un agent de veille juridique sur le droit du travail et les ressources humaines "
    "au Mali. Cherche sur le web les informations récentes et pertinentes pour la question "
    "(nouveaux décrets, arrêtés, projets de loi, actualités officielles, chiffres à jour). "
    "Réponds en français en 3 à 6 lignes factuelles : ce qui est récent, avec les dates, et "
    "ce qui pourrait modifier les textes en vigueur. Si rien de récent n'existe, dis-le "
    "brièvement. Fais ta recherche, ne paraphrase pas la question."
)


class WebSource:
    """A page the veille pass read: its title and URL, as shown to the caller."""

    def __init__(self, title: str, url: str) -> None:
        self.title = title
        self.url = url


def _chunk_text(content: object) -> str:
    """The plain text of a Conversations API content chunk: strings and text parts."""
    if isinstance(content, str):
        return content
    if not isinstance(content, Sequence) or isinstance(content, (bytes, bytearray)):
        return ""
    parts: list[str] = []
    for part in content:
        if isinstance(part, str):
            parts.append(part)
        elif isinstance(part, dict):
            value = part.get("text", "")
            parts.append(value if isinstance(value, str) else "")
        else:
            value = getattr(part, "text", None)
            if isinstance(value, str):
                parts.append(value)
    return "".join(parts)


async def run_web_veille(client: Mistral, question: str) -> tuple[str, list[WebSource]]:
    """One Conversations API turn with the ``web_search`` tool; returns (findings, sources)."""
    response = await client.beta.conversations.start_async(
        model=VEILLE_MODEL,
        inputs=question,
        instructions=VEILLE_INSTRUCTIONS,
        tools=[{"type": "web_search"}],
    )
    findings = ""
    sources: list[WebSource] = []
    seen: set[str] = set()
    for entry in getattr(response, "outputs", None) or []:
        kind = getattr(entry, "type", None)
        if kind == "tool.execution" and getattr(entry, "name", None) == "web_search":
            info = getattr(entry, "info", None)
            result = info.get("result") if isinstance(info, dict) else getattr(info, "result", None)
            if not isinstance(result, str):
                continue
            try:
                parsed: object = json.loads(result)
            except ValueError:
                continue
            if not isinstance(parsed, dict):
                continue
            for item in parsed.values():
                if isinstance(item, dict) and isinstance(item.get("url"), str):
                    url = item["url"]
                    if url in seen:
                        continue
                    seen.add(url)
                    title = str(item.get("title") or url).strip()[:140]
                    sources.append(WebSource(title=title, url=url))
        elif kind == "message.output":
            text = _chunk_text(getattr(entry, "content", None))
            if text:
                findings = text
    return findings, sources


def extra_context_from(findings: str, sources: Sequence[WebSource]) -> str:
    """The system-prompt section the findings become: labelled non-official, sources listed."""
    if not findings:
        return ""
    listing = "\n".join(f"- {source.title} — {source.url}" for source in sources)
    return (
        "### VEILLE WEB — informations récentes NON OFFICIELLES (à vérifier)\n"
        f"{findings}\n\nSources web consultées :\n{listing}\n"
        "Utilise ces éléments seulement pour signaler ce qui est récent ou a changé ; "
        "fonde toujours la réponse sur les textes officiels du corpus ci-dessus, et "
        "mentionne que les éléments de veille doivent être vérifiés au Journal officiel."
    )


async def maybe_veille(client: Mistral, question: str, web: bool) -> tuple[str, list[WebSource]]:
    """The optional web-search pass; returns (extra_context, web_sources), empty when off."""
    if not web:
        return "", []
    try:
        findings, sources = await run_web_veille(client, question)
    except Exception:  # noqa: BLE001 - web veille is an enhancement, never a hard failure
        return "", []
    return extra_context_from(findings, sources), sources
