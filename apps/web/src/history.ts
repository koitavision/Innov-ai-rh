/**
 * The conversation history: each chat is stored in the browser's localStorage, so past
 * conversations survive reloads and visits — the assistant's memory of a user's questions
 * lives on their device, never on a server.
 */

import { createIsomorphicFn } from "@tanstack/react-start";

export interface Citation {
  file: string;
  title: string;
  articles: string;
  source_url: string;
  score: number;
}

/** A web source the assistant consulted in "veille web" mode, kept apart from legal citations. */
export interface WebSource {
  title: string;
  url: string;
}

export interface StoredMessage {
  role: "user" | "assistant";
  content: string;
  citations?: Citation[];
  web_sources?: WebSource[];
  at: number;
}

export interface Conversation {
  id: string;
  title: string;
  createdAt: number;
  updatedAt: number;
  messages: StoredMessage[];
}

const STORAGE_KEY = "innov-rh-mali:conversations";
const MAX_CONVERSATIONS = 50;

const canUseStorage = (): boolean =>
  typeof window !== "undefined" && window.localStorage !== undefined;

/** Only http(s) links are ever rendered as anchors: anything else (a `javascript:` URI, a
 * `data:` URL, a non-string) from a hand-edited or imported history file stays inert. */
export const safeUrl = (url: unknown): string =>
  typeof url === "string" && /^https?:\/\//u.test(url) ? url : "#";

const asString = (value: unknown, fallback = ""): string =>
  typeof value === "string" ? value : fallback;

const asNumber = (value: unknown): number =>
  typeof value === "number" && Number.isFinite(value) ? value : Date.now();

const normalizeMessage = (value: unknown): StoredMessage | null => {
  if (!value || typeof value !== "object") return null;
  const record = value as Record<string, unknown>;
  if (record.role !== "user" && record.role !== "assistant") return null;
  const content = asString(record.content);
  if (!content) return null;
  const message: StoredMessage = {
    role: record.role,
    content,
    at: asNumber(record.at),
  };
  if (Array.isArray(record.citations)) {
    message.citations = record.citations.flatMap((citation) => {
      if (!citation || typeof citation !== "object") return [];
      const entry = citation as Record<string, unknown>;
      const url = safeUrl(entry.source_url);
      return url === "#"
        ? []
        : [
            {
              file: asString(entry.file),
              title: asString(entry.title),
              articles: asString(entry.articles),
              source_url: url,
              score: typeof entry.score === "number" ? entry.score : 0,
            },
          ];
    });
  }
  if (Array.isArray(record.web_sources)) {
    message.web_sources = record.web_sources.flatMap((source) => {
      if (!source || typeof source !== "object") return [];
      const entry = source as Record<string, unknown>;
      const url = safeUrl(entry.url);
      return url === "#" ? [] : [{ title: asString(entry.title), url }];
    });
  }
  return message;
};

/** Whatever storage or an imported file holds, only a well-formed conversation reaches the
 * app: a hostile edit of the history file cannot smuggle a bad URL, a crash-inducing title,
 * or a message shape the render does not expect. */
export const normalizeConversation = (value: unknown): Conversation | null => {
  if (!value || typeof value !== "object") return null;
  const record = value as Record<string, unknown>;
  const id = asString(record.id);
  if (!id) return null;
  const rawMessages = Array.isArray(record.messages) ? record.messages : [];
  return {
    id,
    title: asString(record.title),
    createdAt: asNumber(record.createdAt),
    updatedAt: asNumber(record.updatedAt),
    messages: rawMessages.flatMap((message) => {
      const normalized = normalizeMessage(message);
      return normalized ? [normalized] : [];
    }),
  };
};

/** Storage is the browser's only: on the server there is no history to read. */
export const loadConversations = createIsomorphicFn()
  .server((): Conversation[] => [])
  .client((): Conversation[] => {
    if (!canUseStorage()) return [];
    try {
      const raw = window.localStorage.getItem(STORAGE_KEY);
      if (!raw) return [];
      const parsed: unknown = JSON.parse(raw);
      if (!Array.isArray(parsed)) return [];
      return parsed.flatMap((entry) => {
        const conversation = normalizeConversation(entry);
        return conversation ? [conversation] : [];
      });
    } catch {
      return [];
    }
  });

export const saveConversations = (conversations: Conversation[]): void => {
  if (!canUseStorage()) return;
  try {
    const trimmed = [...conversations]
      .sort((a, b) => b.updatedAt - a.updatedAt)
      .slice(0, MAX_CONVERSATIONS);
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(trimmed));
  } catch {
    // A full or blocked localStorage just means no history is kept.
  }
};

export const newConversation = (): Conversation => ({
  id:
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `c-${Date.now()}-${Math.random().toString(16).slice(2)}`,
  title: "",
  createdAt: Date.now(),
  updatedAt: Date.now(),
  messages: [],
});

/** A conversation's display title: its first user question, truncated. */
export const titleFromQuestion = (question: string): string => {
  const text = question.trim().replace(/\s+/g, " ");
  return text.length > 52 ? `${text.slice(0, 52)}…` : text;
};

export const relativeDate = (timestamp: number): string => {
  const minutes = Math.round((Date.now() - timestamp) / 60_000);
  if (minutes < 1) return "à l'instant";
  if (minutes < 60) return `il y a ${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `il y a ${hours} h`;
  const days = Math.round(hours / 24);
  if (days < 7) return `il y a ${days} j`;
  return new Date(timestamp).toLocaleDateString("fr-FR");
};
