import { createFileRoute, Link } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";

import { CYAN, INK, LogoMark, Wordmark } from "../brand";
import { ThemeToggle } from "../theme";

/**
 * The landing page: the product's front door. The brand animates in two beats — the ring
 * spins first, and it is as it turns that the wordmark INNOV-AI-RH appears, letter by
 * letter. Then a typewriter cycles example questions. `/chat` is the application itself.
 */

const EXAMPLE_QUESTIONS = [
  "Quelle est la durée légale du travail au Mali ?",
  "Comment calculer l'ITS sur un salaire de 250 000 FCFA ?",
  "Quels sont les délais de préavis de licenciement ?",
  "Un salarié étranger a-t-il besoin d'un permis de travail ?",
  "Comment est calculée l'indemnité de licenciement ?",
];

const FEATURES = [
  {
    icon: "📚",
    title: "Corpus juridique officiel",
    text: "Code du travail, Code de prévoyance sociale, décrets, arrêtés et barèmes DGI/INPS — les textes qui font foi.",
  },
  {
    icon: "🌍",
    title: "Veille web optionnelle",
    text: "Un clic, et l'assistante cherche aussi sur le web les nouveautés récentes — sources affichées à part.",
  },
  {
    icon: "🎙️",
    title: "Parlez, écoutez",
    text: "Dictez vos questions et faites lire les réponses à voix haute, directement dans le navigateur.",
  },
  {
    icon: "🧠",
    title: "Mémoire sur votre appareil",
    text: "Historique, recherche, export/import : vos conversations restent chez vous, jamais sur un serveur tiers.",
  },
];

const STATS: Array<{ label: string; value?: number; suffix?: string; text?: string }> = [
  { value: 119, label: "extraits de textes officiels" },
  { value: 40, suffix: " h", label: "durée légale hebdomadaire — art. 131" },
  { text: "SMIG", label: "40 000 FCFA/mois — décret 2015-0363" },
  { value: 48, suffix: " h", label: "durée légale agricole — art. 138" },
];

/** A stat figure counting up once it scrolls into view, easing out so it settles. */
const CountUp = ({ target, suffix = "" }: { target: number; suffix?: string }) => {
  const [value, setValue] = useState(0);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    const reduced =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    // Where the browser (or a test DOM) offers no observer, the figure settles at once.
    if (reduced || typeof IntersectionObserver === "undefined") {
      setValue(target);
      return;
    }
    let frame = 0;
    const observer = new IntersectionObserver(
      (entries) => {
        if (!entries.some((entry) => entry.isIntersecting)) return;
        observer.disconnect();
        const start = performance.now();
        const duration = 1300;
        const tick = (now: number) => {
          const progress = Math.min(1, (now - start) / duration);
          const eased = 1 - (1 - progress) ** 3;
          setValue(Math.round(target * eased));
          if (progress < 1) frame = requestAnimationFrame(tick);
        };
        frame = requestAnimationFrame(tick);
      },
      { threshold: 0.4 }
    );
    observer.observe(node);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [target]);

  return (
    <div
      ref={ref}
      className="bg-clip-text text-2xl font-semibold tracking-tight text-transparent"
      style={{ backgroundImage: `linear-gradient(100deg, ${INK}, ${CYAN})` }}
    >
      {value}
      {suffix}
    </div>
  );
};

/** Types the example questions one character at a time, then moves to the next. */
const Typewriter = () => {
  const [questionIndex, setQuestionIndex] = useState(0);
  const [length, setLength] = useState(0);

  useEffect(() => {
    const question = EXAMPLE_QUESTIONS[questionIndex] ?? "";
    if (length < question.length) {
      const timer = window.setTimeout(() => setLength(length + 1), 34);
      return () => window.clearTimeout(timer);
    }
    const timer = window.setTimeout(() => {
      setQuestionIndex((questionIndex + 1) % EXAMPLE_QUESTIONS.length);
      setLength(0);
    }, 2200);
    return () => window.clearTimeout(timer);
  }, [length, questionIndex]);

  const question = EXAMPLE_QUESTIONS[questionIndex] ?? "";
  return (
    <span>
      {question.slice(0, length)}
      <span className="caret-blink ml-0.5 inline-block h-[1.1em] w-[2px] translate-y-[0.2em] bg-brand" />
    </span>
  );
};

const Home = () => {
  // The wordmark stays hidden until the ring has done its opening turn.
  const [revealed, setRevealed] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setRevealed(true), 1400);
    return () => window.clearTimeout(timer);
  }, []);

  return (
    <div className="min-h-full overflow-hidden bg-gradient-to-b from-cyan-50/50 via-white to-white dark:from-[#0a0e1c] dark:via-[#0a0e1c] dark:to-[#0a0e1c]">
      {/* Animated background blobs, behind the content. */}
      <div className="pointer-events-none fixed inset-0 -z-10 overflow-hidden" aria-hidden="true">
        <div className="blob-drift absolute -top-32 -left-24 h-96 w-96 rounded-full bg-brand/15 blur-3xl dark:bg-brand/10" />
        <div className="blob-drift-slow absolute top-40 -right-28 h-[28rem] w-[28rem] rounded-full bg-ink/10 blur-3xl dark:bg-ink/40" />
        <div
          className="blob-drift absolute bottom-0 left-1/3 h-72 w-72 rounded-full bg-brand/10 blur-3xl dark:bg-brand/5"
          style={{ animationDelay: "-7s" }}
        />
      </div>

      <header className="mx-auto flex max-w-6xl items-center justify-between px-5 py-5 sm:px-8">
        <span className="flex items-center gap-2.5">
          <LogoMark size={34} spin />
          <Wordmark className="text-[16px] dark:text-white" />
        </span>
        <div className="flex items-center gap-2">
          <Link
            to="/chat"
            className="rounded-xl border border-neutral-300 bg-white px-4 py-2 text-sm font-semibold text-ink shadow-sm transition-all hover:-translate-y-0.5 hover:border-brand hover:shadow-md active:translate-y-0 dark:border-white/15 dark:bg-white/5 dark:text-white dark:hover:border-brand"
          >
            Ouvrir l'assistant
          </Link>
          <ThemeToggle />
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-5 sm:px-8">
        <section className="flex flex-col items-center pb-14 pt-10 text-center sm:pt-14">
          {/* The brand, animated in two beats: the ring turns, then INNOV-AI-RH appears. */}
          <div className="animate-fade-in-up flex items-center gap-4">
            <LogoMark size={72} className="logo-spin-fast drop-shadow-md" />
            <Wordmark reveal={revealed} hidden={!revealed} className="text-4xl sm:text-5xl dark:text-white" />
          </div>

          <div className="animate-fade-in-up mt-6 inline-flex items-center gap-2 rounded-full border border-cyan-200 bg-white/80 px-3.5 py-1.5 text-xs font-medium text-cyan-700 shadow-sm backdrop-blur dark:border-cyan-400/25 dark:bg-white/5 dark:text-cyan-300">
            <span className="h-1.5 w-1.5 rounded-full bg-brand" />
            Propulsée par Mistral AI · RAG sur les textes officiels du Mali
          </div>

          <h1 className="animate-fade-in-up mt-6 max-w-3xl text-3xl font-semibold leading-[1.15] tracking-tight text-neutral-900 dark:text-white sm:text-5xl">
            <span className="text-shimmer">L'expertise RH</span> du droit du travail malien,
            <br className="hidden sm:block" /> à votre écoute
          </h1>
          <p
            className="animate-fade-in-up mt-5 max-w-xl text-[15px] leading-relaxed text-neutral-600 dark:text-neutral-400 sm:text-base"
            style={{ animationDelay: "0.15s" }}
          >
            Contrats, licenciement, durée du travail, congés, paie (SMIG, ITS, cotisations
            INPS/AMO/ANPE), sécurité sociale et travailleurs étrangers — chaque réponse cite les
            articles des textes officiels.
          </p>

          {/* A fake chat input with a typewriter cycling example questions. */}
          <div
            className="animate-fade-in-up mt-8 w-full max-w-xl rounded-2xl border border-neutral-200 bg-white p-3 text-left shadow-lg shadow-ink/5 dark:border-white/10 dark:bg-[#131a30] dark:shadow-black/30"
            style={{ animationDelay: "0.25s" }}
          >
            <div className="flex items-center gap-2 rounded-xl bg-neutral-50 px-4 py-3 text-[15px] text-neutral-700 dark:bg-white/5 dark:text-neutral-200">
              <span className="text-brand">
                <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                  <path d="M8 2.5 9.5 6l3.5 1.5L9.5 9 8 12.5 6.5 9 3 7.5 6.5 6 8 2.5Z" fill="currentColor" />
                </svg>
              </span>
              <Typewriter />
            </div>
          </div>

          <div
            className="animate-fade-in-up mt-6 flex flex-col items-center gap-3 sm:flex-row"
            style={{ animationDelay: "0.35s" }}
          >
            <Link
              to="/chat"
              className="flex items-center gap-2.5 rounded-2xl bg-gradient-to-r from-ink to-[#26335c] px-7 py-3.5 text-[15px] font-semibold text-white shadow-lg shadow-ink/20 transition-all hover:-translate-y-0.5 hover:shadow-xl hover:brightness-125 active:translate-y-0"
            >
              <LogoMark size={20} spin />
              Discuter avec l'assistante
            </Link>
            <a
              href="https://sgg-mali.ml"
              target="_blank"
              rel="noreferrer"
              className="rounded-2xl px-5 py-3.5 text-[15px] font-medium text-neutral-600 transition-colors hover:text-ink dark:text-neutral-400 dark:hover:text-white"
            >
              Consulter le Journal officiel ↗
            </a>
          </div>
        </section>

        <section className="grid grid-cols-1 gap-4 pb-14 sm:grid-cols-2 lg:grid-cols-4">
          {FEATURES.map((feature, index) => (
            <div
              key={feature.title}
              style={{ animationDelay: `${0.45 + index * 80}ms` }}
              className="animate-fade-in-up group relative overflow-hidden rounded-2xl border border-neutral-200/80 bg-white/80 p-5 shadow-sm backdrop-blur transition-all hover:-translate-y-1 hover:border-cyan-300 hover:shadow-lg dark:border-white/10 dark:bg-[#131a30]/80 dark:hover:border-cyan-400/40"
            >
              <span className="card-glow pointer-events-none absolute inset-0" aria-hidden="true" />
              <span className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-cyan-50 to-ink/5 text-lg shadow-inner transition-transform duration-300 group-hover:scale-110 dark:from-cyan-400/15 dark:to-white/5">
                {feature.icon}
              </span>
              <h2 className="mt-3.5 text-[15px] font-semibold text-neutral-900 dark:text-white">{feature.title}</h2>
              <p className="mt-1.5 text-[13px] leading-relaxed text-neutral-500 dark:text-neutral-400">{feature.text}</p>
            </div>
          ))}
        </section>

        <section
          className="animate-fade-in-up mb-14 grid grid-cols-2 gap-3 rounded-3xl border border-neutral-200/80 bg-white/70 p-6 shadow-sm backdrop-blur dark:border-white/10 dark:bg-[#131a30]/70 sm:grid-cols-4 sm:p-8"
          style={{ animationDelay: "0.8s" }}
        >
          {STATS.map((stat) => (
            <div key={stat.label} className="text-center">
              {stat.value !== undefined ? (
                <CountUp target={stat.value} suffix={stat.suffix} />
              ) : (
                <div
                  className="bg-clip-text text-2xl font-semibold tracking-tight text-transparent"
                  style={{ backgroundImage: `linear-gradient(100deg, ${INK}, ${CYAN})` }}
                >
                  {stat.text}
                </div>
              )}
              <div className="mt-1 text-[11.5px] leading-snug text-neutral-500 dark:text-neutral-400">{stat.label}</div>
            </div>
          ))}
        </section>
      </main>

      <footer className="border-t border-neutral-200/70 bg-white/60 py-6 backdrop-blur dark:border-white/10 dark:bg-[#0d1326]/60">
        <div className="mx-auto max-w-6xl px-5 text-center sm:px-8">
          <p className="text-[11.5px] leading-relaxed text-neutral-400 dark:text-neutral-500">
            Information à titre indicatif — ce n'est pas un conseil juridique. Vérifiez les textes au
            Journal officiel du Mali (sgg-mali.ml).
          </p>
          <p className="mt-2 text-[11px] font-medium text-neutral-400 dark:text-neutral-500">
            © {new Date().getFullYear()} INNOVTECH — INNOV-AI-RH
          </p>
        </div>
      </footer>
    </div>
  );
};

export const Route = createFileRoute("/")({
  staticData: { landing: false },
  component: Home,
});
