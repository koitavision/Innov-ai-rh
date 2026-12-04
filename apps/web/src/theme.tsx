/**
 * The light/dark theme: a toggle that puts `.dark` on <html> (Tailwind's class strategy,
 * declared in index.css) and remembers the choice in localStorage. Defaults to the OS
 * preference on first visit.
 */

import { useCallback, useEffect, useState } from "react";

const THEME_KEY = "innov-rh-mali:theme";

const initialDark = (): boolean => {
  if (typeof window === "undefined") return false;
  try {
    const stored = window.localStorage.getItem(THEME_KEY);
    if (stored === "dark") return true;
    if (stored === "light") return false;
  } catch {
    // ignore and fall through to the OS preference
  }
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false;
};

export const useTheme = (): [boolean, () => void] => {
  const [dark, setDark] = useState<boolean>(false);

  useEffect(() => {
    setDark(initialDark());
  }, []);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    try {
      window.localStorage.setItem(THEME_KEY, dark ? "dark" : "light");
    } catch {
      // a blocked localStorage just means the choice is not remembered
    }
  }, [dark]);

  const toggle = useCallback(() => setDark((current) => !current), []);
  return [dark, toggle];
};

export const SunIcon = () => (
  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <circle cx="8" cy="8" r="3.2" stroke="currentColor" strokeWidth="1.5" />
    <path
      d="M8 1.5v1.7M8 12.8v1.7M1.5 8h1.7M12.8 8h1.7M3.4 3.4l1.2 1.2M11.4 11.4l1.2 1.2M12.6 3.4l-1.2 1.2M4.6 11.4l-1.2 1.2"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinecap="round"
    />
  </svg>
);

export const MoonIcon = () => (
  <svg width="15" height="15" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path
      d="M13.5 9.5A5.8 5.8 0 0 1 6.5 2.5a5.8 5.8 0 1 0 7 7Z"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeLinejoin="round"
    />
  </svg>
);

export const ThemeToggle = () => {
  const [dark, toggle] = useTheme();
  return (
    <button
      type="button"
      onClick={toggle}
      className="rounded-lg border border-neutral-200 p-1.5 text-neutral-500 transition-colors hover:bg-neutral-100 hover:text-neutral-700 dark:border-white/15 dark:text-neutral-400 dark:hover:bg-white/10 dark:hover:text-neutral-200"
      aria-label={dark ? "Passer en mode clair" : "Passer en mode sombre"}
      title={dark ? "Mode clair" : "Mode sombre"}
    >
      {dark ? <SunIcon /> : <MoonIcon />}
    </button>
  );
};
