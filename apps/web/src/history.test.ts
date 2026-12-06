import { describe, expect, test } from "bun:test";

import { normalizeConversation, safeUrl } from "./history";

describe("the history trust boundary", () => {
  test("safeUrl keeps only http(s) links", () => {
    expect(safeUrl("https://sgg-mali.ml/texte")).toBe("https://sgg-mali.ml/texte");
    expect(safeUrl("http://example.fr")).toBe("http://example.fr");
    expect(safeUrl("javascript:alert(1)")).toBe("#");
    expect(safeUrl("data:text/html,x")).toBe("#");
    expect(safeUrl(42)).toBe("#");
    expect(safeUrl(undefined)).toBe("#");
  });

  test("normalizeConversation keeps a well-formed conversation", () => {
    const conversation = normalizeConversation({
      id: "c1",
      title: "SMIG ?",
      createdAt: 1,
      updatedAt: 2,
      messages: [
        {
          role: "user",
          content: "Quel est le SMIG ?",
          at: 3,
        },
      ],
    });
    expect(conversation?.id).toBe("c1");
    expect(conversation?.messages[0]?.content).toBe("Quel est le SMIG ?");
  });

  test("normalizeConversation drops hostile shapes from an imported file", () => {
    // A javascript: citation is dropped, a malformed message is dropped, and a non-string
    // title becomes an empty string instead of crashing the render or the export.
    const conversation = normalizeConversation({
      id: "c2",
      title: 42,
      createdAt: 1,
      updatedAt: 2,
      messages: [
        { role: "attacker", content: "x", at: 1 },
        { role: "assistant", content: "Réponse", at: 2, citations: [{ file: "f", title: "t", articles: "", source_url: "javascript:alert(1)", score: 1 }], web_sources: [{ title: "w", url: "https://ok.example" }] },
      ],
    });
    expect(conversation?.title).toBe("");
    expect(conversation?.messages).toHaveLength(1);
    expect(conversation?.messages[0]?.citations).toEqual([]);
    expect(conversation?.messages[0]?.web_sources).toEqual([{ title: "w", url: "https://ok.example" }]);
  });

  test("normalizeConversation rejects what is not a conversation", () => {
    expect(normalizeConversation(null)).toBeNull();
    expect(normalizeConversation("text")).toBeNull();
    expect(normalizeConversation({ noId: true })).toBeNull();
  });
});
