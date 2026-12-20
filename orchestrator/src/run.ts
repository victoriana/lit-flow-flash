import { GoogleGenAI } from "@google/genai";
import * as readline from "node:readline/promises";
import { stdin as input, stdout as output } from "node:process";
import * as fs from "node:fs/promises";
import * as path from "node:path";
import { fileURLToPath } from "node:url";
import * as trendsMod from "./trends.js";

// Model cascade: Primary model down to high-availability backups
const MODEL_CASCADE = [
  process.env.GEMINI_MODEL || "gemini-3.8-flash",
  "gemini-2.5-flash",
  "gemini-3.5-flash-lite",
  "gemini-flash-lite-latest",
];

const LLM_TIMEOUT_MS = Number(process.env.LLM_TIMEOUT_MS || 25_000);
const USER_ID = process.env.USER_ID || "default";

// ---------------------------------------------------------------------------
// REAL EXCERPT ENGINE — verbatim public-domain text, sliced locally (no LLM)
// ---------------------------------------------------------------------------

const CORPUS_DIR = process.env.CORPUS_DIR || path.join(process.cwd(), ".corpus");
const PG_MIRROR = process.env.PG_MIRROR || "https://www.gutenberg.org";

interface CanonWork {
  id: "udolpho" | "gatsby";
  title: string;
  author: string;
  year: number;
  gutenbergId: number;
}

/** Closed canon: ONLY Udolpho and Gatsby. Both PD in the US. */
const CANON: CanonWork[] = [
  { id: "udolpho", title: "The Mysteries of Udolpho", author: "Ann Radcliffe",       year: 1794, gutenbergId: 3268 },
  { id: "gatsby",  title: "The Great Gatsby",         author: "F. Scott Fitzgerald", year: 1925, gutenbergId: 64317 },
];

const EPIGRAM_FORM = {
  type: "epigram" as const,
  name: "Epigram",
  minWords: 15,
  maxWords: 25,
  description: "15–25 words (single focused flash insight; sage allowed, avoid edicts)",
};

const MAX_EXCERPT_WORDS = 100;

interface EvaluationScore {
  style_alignment: number;
  motif_reuse: number;
  precision: number;
  concision: number;
  originality: number;
  total_score: number;
  feedback: string;
}

interface SavedSession {
  timestamp: string;
  userId: string;
  form: "epigram";
  authorOrWork: string;
  passage: string;
  openingSentence: string;
  closingSentence: string;
  userSubmission: string;
  wordCount: number;
  evaluation: EvaluationScore;
  sourceMode: "verbatim-canon-random";
  gutenbergId: number;
}

// ---------------------------------------------------------------------------
// GRACEFUL EXIT HELPERS
// ---------------------------------------------------------------------------

class ExitRequestedError extends Error {
  constructor() {
    super("User requested exit");
    this.name = "ExitRequestedError";
  }
}

function wantsExit(value: string): boolean {
  const normalized = value.trim().toLowerCase();
  return normalized === "exit" || normalized === "quit" || normalized === ":q";
}

async function promptLine(rl: readline.Interface, promptText: string): Promise<string> {
  const answer = await rl.question(promptText);
  if (wantsExit(answer)) {
    throw new ExitRequestedError();
  }
  return answer.trim();
}

// ---------------------------------------------------------------------------
// GEMINI CALLS WITH TIMEOUT & FALLBACK
// ---------------------------------------------------------------------------

function withTimeout<T>(promise: Promise<T>, ms: number, label: string): Promise<T> {
  if (!Number.isFinite(ms) || ms <= 0) return promise;

  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => {
      reject(new Error(`Timeout after ${(ms / 1000).toFixed(1)}s (${label})`));
    }, ms);

    promise.then(
      (val) => {
        clearTimeout(timer);
        resolve(val);
      },
      (err) => {
        clearTimeout(timer);
        reject(err);
      }
    );
  });
}

async function generateResilientContent(
  ai: GoogleGenAI,
  params: Omit<Parameters<typeof ai.models.generateContent>[0], "model">,
  maxRetriesPerModel = 1
) {
  let lastError: any = null;

  for (const model of MODEL_CASCADE) {
    let attempt = 0;
    let delayMs = 1000;

    while (attempt <= maxRetriesPerModel) {
      const startedAt = Date.now();
      try {
        console.log(
          `[LLM] Calling ${model} (attempt ${attempt + 1}/${maxRetriesPerModel + 1}, timeout ${
            LLM_TIMEOUT_MS / 1000
          }s)...`
        );

        const response = await withTimeout(
          ai.models.generateContent({
            ...params,
            model,
          }),
          LLM_TIMEOUT_MS,
          model
        );

        const elapsed = ((Date.now() - startedAt) / 1000).toFixed(1);
        console.log(`[LLM] ${model} responded in ${elapsed}s.`);
        return response;
      } catch (err: any) {
        lastError = err;
        const elapsed = ((Date.now() - startedAt) / 1000).toFixed(1);
        const status = err?.status ?? err?.error?.code ?? "unknown";
        const msg = err?.message || String(err);

        console.warn(`[LLM] ${model} failed after ${elapsed}s (status=${status}): ${msg}`);

        const is503 =
          status === 503 ||
          msg.includes("503") ||
          msg.toLowerCase().includes("unavailable");

        if (is503 && attempt < maxRetriesPerModel) {
          attempt++;
          console.warn(`[503 Busy] Retrying ${model} in ${delayMs / 1000}s...`);
          await new Promise((resolve) => setTimeout(resolve, delayMs));
          delayMs *= 2;
        } else {
          break;
        }
      }
    }
  }

  throw new Error(`All fallback models failed. Last error: ${lastError?.message || lastError}`);
}

function countWords(text: string): number {
  return text.trim().split(/\s+/).filter((w) => w.length > 0).length;
}

function slug(s: string): string {
  return s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}

async function fetchWithTimeout(url: string, ms = 30_000): Promise<string> {
  const res = await fetch(url, {
    signal: AbortSignal.timeout(ms),
    headers: { "User-Agent": "lit-flow-flash/0.2 (educational exercise)" },
  });
  if (!res.ok) throw new Error(`HTTP ${res.status} for ${url}`);
  return res.text();
}

function cleanProse(raw: string): string {
  let t = raw;
  t = t.split(/\*\*\*\s*END OF THE PROJECT GUTENBERG/i)[0];
  t = t.split(/\*\*\*\s*END OF THIS PROJECT GUTENBERG/i)[0];

  if (/<html[\s>]/i.test(t)) {
    t = t.slice(t.search(/<body[\s>]/i));
    t = t.replace(/<script[\s\S]*?<\/script>/gi, " ");
    t = t.replace(/<style[\s\S]*?<\/style>/gi, " ");
    t = t.replace(/<(?:h\d|p|br|div|li)[^>]*>/gi, "\n\n");
    t = t.replace(/<[^>]+>/g, " ");
    t = t
      .replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")
      .replace(/&quot;/g, '"').replace(/&#8217;|&rsquo;/g, "'")
      .replace(/&#8216;|&lsquo;/g, "'").replace(/&#8220;|&#8221;|&ldquo;|&rdquo;/g, '"')
      .replace(/&#8212;|&mdash;/g, "—").replace(/&#8230;|&hellip;/g, "…")
      .replace(/&nbsp;/g, " ").replace(/&#\d+;/g, " ");
  } else {
    const start = t.search(/\*\*\*\s*START OF THE PROJECT GUTENBERG/i);
    if (start !== -1) t = t.slice(start);
    t = t.replace(/^\s*\*\*\*[^\n]*\*\*\*\s*$/gm, " ");
  }

  t = t.replace(/(\w)-\r?\n(\w)/g, "$1$2");
  t = t.replace(/\s*\r?\n\s*/g, (m) => (/\n\s*\n/.test(m) ? "\n\n" : " "));
  t = t.replace(/([a-z])\d{1,3}\b/g, "$1");
  t = t.replace(/[ \t]{2,}/g, " ").replace(/\n{3,}/g, "\n\n").trim();
  return t;
}

async function fetchRawText(work: CanonWork): Promise<string> {
  const id = work.gutenbergId;
  try {
    return await fetchWithTimeout(`${PG_MIRROR}/cache/epub/${id}/pg${id}.txt.utf-8`);
  } catch {
    return fetchWithTimeout(`${PG_MIRROR}/ebooks/${id}.txt.utf-8`);
  }
}

async function loadCorpus(work: CanonWork): Promise<string> {
  const dir = path.join(CORPUS_DIR, "cache");
  const rawFile   = path.join(dir, `${slug(work.title)}.raw.txt`);
  const cleanFile = path.join(dir, `${slug(work.title)}.clean.txt`);

  try {
    const cached = await fs.readFile(cleanFile, "utf-8");
    if (cached.trim().length > 5000) return cached;
  } catch { /* fall through */ }

  let raw: string;
  try {
    raw = await fs.readFile(rawFile, "utf-8");
    console.log(`\n[corpus] Re-cleaning "${work.title}" from cached raw…`);
  } catch {
    console.log(`\n[corpus] Fetching "${work.title}" (${work.year})…`);
    raw = await fetchRawText(work);
    await fs.mkdir(dir, { recursive: true });
    await fs.writeFile(rawFile, raw, "utf-8");
  }

  const cleaned = cleanProse(raw);
  if (countWords(cleaned) < 5000) {
    throw new Error(`Corpus too small for "${work.title}" — check PG id ${work.gutenbergId}.`);
  }

  await fs.writeFile(cleanFile, cleaned, "utf-8");
  return cleaned;
}

// ---------------------------------------------------------------------------
// RANDOM SENTENCE-BOUNDED EXCERPT (<= 100 WORDS, NO BROKEN SENTENCES)
// ---------------------------------------------------------------------------

interface ExtractedPassage {
  passage: string;
  openingSentence: string;
  closingSentence: string;
  wordCount: number;
}

function splitSentences(prose: string): string[] {
  const normalized = prose.replace(/\s+/g, " ").trim();
  const abbrevs = /\b(?:Mr|Mrs|Ms|Dr|Prof|St|Rev|Gen|Col|Capt|Lt|Sgt|Vol|Ch|Fig|No)\./gi;
  const protectedText = normalized.replace(abbrevs, (m) => m.replace(/\./g, "<DOT>"));
  const rawSentences = protectedText.match(/[^.!?]+(?:[.!?]+["')\]]*)?/g) || [];

  return rawSentences
    .map((s) => s.replace(/<DOT>/g, ".").trim())
    .filter((s) => countWords(s) >= 3);
}

function extractRandomPassage(prose: string, maxWords = MAX_EXCERPT_WORDS): ExtractedPassage {
  const sentences = splitSentences(prose);
  if (sentences.length === 0) {
    throw new Error("Could not split corpus into sentences.");
  }

  // Skip front/back ~5% to avoid title/TOC/colophon noise when possible
  const minIdx = sentences.length > 40 ? Math.floor(sentences.length * 0.05) : 0;
  const maxIdx = sentences.length > 40 ? Math.floor(sentences.length * 0.95) : sentences.length - 1;

  for (let attempt = 0; attempt < 25; attempt++) {
    const startIdx = minIdx + Math.floor(Math.random() * Math.max(1, maxIdx - minIdx + 1));
    const chosen: string[] = [];
    let words = 0;

    for (let i = startIdx; i < sentences.length; i++) {
      const s = sentences[i];
      const sWords = countWords(s);
      if (chosen.length === 0 && sWords > maxWords) {
        break; // Single sentence exceeds budget; reroll start index
      }
      if (words + sWords > maxWords) break;
      chosen.push(s);
      words += sWords;
    }

    if (chosen.length > 0 && words >= 12) {
      return {
        passage: chosen.join(" "),
        openingSentence: chosen[0],
        closingSentence: chosen[chosen.length - 1],
        wordCount: words,
      };
    }
  }

  // Fallback: shortest sentence-bounded window from a valid start
  const startIdx = Math.floor(Math.random() * sentences.length);
  const first = sentences[startIdx];
  return {
    passage: first,
    openingSentence: first,
    closingSentence: first,
    wordCount: countWords(first),
  };
}

// ---------------------------------------------------------------------------
// BOOK SELECTION (ONLY GATSBY & UDOLPHO)
// ---------------------------------------------------------------------------

async function promptBookSelection(rl: readline.Interface): Promise<CanonWork> {
  console.log("\nChoose a book:");
  CANON.forEach((w, i) => {
    console.log(`  ${i + 1}) "${w.title}" (${w.year}) — ${w.author}`);
  });

  while (true) {
    const answer = await promptLine(rl, '\nSelect [1-2] or title (or type "exit"): ');
    const normalized = answer.toLowerCase();

    if (answer === "1" || normalized.includes("udolpho")) return CANON[0];
    if (answer === "2" || normalized.includes("gatsby")) return CANON[1];

    console.log('Pick 1 (Udolpho), 2 (Gatsby), or type "exit".');
  }
}

// ---------------------------------------------------------------------------
// SAVE STATE & CURRENT-RUN CLOSING TREND COMMENT
// ---------------------------------------------------------------------------

async function saveState(session: SavedSession): Promise<void> {
  const stateDir = path.join(process.cwd(), ".state");
  const filePath = path.join(stateDir, `${session.userId}.json`);

  await fs.mkdir(stateDir, { recursive: true });

  let existing: SavedSession[] = [];
  try {
    const data = await fs.readFile(filePath, "utf-8");
    existing = JSON.parse(data);
  } catch {
    existing = [];
  }

  existing.push(session);
  await fs.writeFile(filePath, JSON.stringify(existing, null, 2), "utf-8");
  console.log(`\nSession saved to .state/${session.userId}.json`);
}

function summarizeRunSessions(sessions: SavedSession[]) {
  const totals = sessions.map((s) =>
    typeof s.evaluation?.total_score === "number"
      ? s.evaluation.total_score
      : (s.evaluation?.style_alignment ?? 0) +
        (s.evaluation?.motif_reuse ?? 0) +
        (s.evaluation?.precision ?? 0) +
        (s.evaluation?.concision ?? 0) +
        (s.evaluation?.originality ?? 0)
  );
  const count = totals.length;
  const latestScore = totals[count - 1];
  const prevScore = count > 1 ? totals[count - 2] : null;
  const avg = Number((totals.reduce((a, b) => a + b, 0) / count).toFixed(1));

  const metricKeys = [
    ["Style Alignment", "style_alignment"],
    ["Motif Reuse", "motif_reuse"],
    ["Precision", "precision"],
    ["Concision", "concision"],
    ["Originality", "originality"],
  ] as const;

  const metrics = metricKeys
    .map(([label, key]) => {
      const vals = sessions.map((s) => Number(s.evaluation?.[key] ?? 0));
      const mAvg = Number((vals.reduce((a, b) => a + b, 0) / vals.length).toFixed(1));
      return { label, avg: mAvg };
    })
    .sort((a, b) => a.avg - b.avg);

  return {
    sessionCount: count,
    scoreProgression: totals,
    latestScore,
    rollingAvg: avg,
    deltaFromPrev: prevScore !== null ? latestScore - prevScore : null,
    weakest: metrics[0],
    strongest: metrics[metrics.length - 1],
    recentFeedback: sessions.map((s, idx) => ({
      round: idx + 1,
      form: s.form,
      work: s.authorOrWork,
      score: totals[idx],
      feedback: s.evaluation?.feedback ?? "",
    })),
  };
}

async function printClosingTrendComment(
  ai: GoogleGenAI | null,
  runSessions: SavedSession[]
): Promise<void> {
  if (!runSessions || runSessions.length === 0) {
    console.log("\nClosing note: No rounds completed in this run.");
    return;
  }

  const mod = trendsMod as Record<string, any>;
  const trendFn = typeof mod.computeTrends === "function" ? mod.computeTrends : mod.analyzeTrends;
  const modTrends = typeof trendFn === "function" ? trendFn(runSessions) : null;
  const localStats = summarizeRunSessions(runSessions);

  const count = localStats.sessionCount;
  const avg = localStats.rollingAvg;
  const strongest = modTrends?.strongest ?? modTrends?.strongestMetric ?? localStats.strongest;
  const weakest = modTrends?.weakest ?? modTrends?.weakestMetric ?? localStats.weakest;

  const progressionText = localStats.scoreProgression.map((s) => `${s}/50`).join(" -> ");
  const runScope = count === 1 ? `1 round: ${progressionText}` : `${count} rounds: ${progressionText}`;

  const fallback =
    `In this run (${runScope}), your session average is ${avg}/50. ` +
    `Strongest in this run: ${strongest.label ?? strongest.name} (${strongest.avg}/10); ` +
    `focus next on ${weakest.label ?? weakest.name} (${weakest.avg}/10).`;

  let comment = fallback;

  if (ai) {
    const prompt = `
You are delivering a concise, fact-based closing trend remark as the user exits lit-flow-flash.
Focus ONLY on the rounds completed during THIS run (do not mention any older historical sessions):
${JSON.stringify(
  {
    roundsInThisRun: count,
    scoreProgression: localStats.scoreProgression,
    runAverage: avg,
    strongestMetricThisRun: strongest,
    weakestMetricThisRun: weakest,
    roundByRoundNotes: localStats.recentFeedback,
  },
  null,
  2
)}

Write 2–3 direct sentences remarking strictly on how the user's writing progressed across the rounds in THIS run and naming one concrete focus for their next round. Do not invent numbers or use fluff.
`;

    try {
      const res = await generateResilientContent(ai, { contents: prompt }, 0);
      if (res.text?.trim()) {
        comment = res.text.trim();
      }
    } catch {
      // Keep deterministic fallback if offline or API fails on exit
    }
  }

  console.log("\n==========================================");
  console.log(` CLOSING TREND COMMENT (THIS RUN: ${count} ROUND${count === 1 ? "" : "S"})`);
  console.log("==========================================");
  console.log(comment);
  console.log("==========================================");
}

// ---------------------------------------------------------------------------
// WARM CORPUS
// ---------------------------------------------------------------------------

async function warmCorpus(): Promise<void> {
  console.log(`Warming ${CANON.length} works into ${CORPUS_DIR}/cache …\n`);

  let ok = 0;
  for (const work of CANON) {
    try {
      const prose = await loadCorpus(work);
      console.log(`  ✓ ${work.title} (${countWords(prose).toLocaleString()} words)`);
      ok++;
    } catch (err: any) {
      console.error(`  ✗ ${work.title}: ${err?.message || err}`);
    }
  }

  console.log(`\nDone: ${ok}/${CANON.length} cached.`);
  if (ok < CANON.length) process.exitCode = 1;
}

// ---------------------------------------------------------------------------
// SINGLE SESSION & EXIT LOOP
// ---------------------------------------------------------------------------

async function runSingleSession(
  ai: GoogleGenAI,
  rl: readline.Interface,
  roundNumber: number
): Promise<SavedSession | null> {
  console.log("\n==========================================");
  console.log(`      L I T - F L O W - F L A S H  (R${roundNumber})`);
  console.log('      (Type "exit" at any prompt to quit)');
  console.log("==========================================");

  const work = await promptBookSelection(rl);
  const prose = await loadCorpus(work);

  let extracted = extractRandomPassage(prose, MAX_EXCERPT_WORDS);

  while (true) {
    console.log(`\n--- EXCERPT (${extracted.wordCount} / ${MAX_EXCERPT_WORDS} words max) ---`);
    console.log(extracted.passage);
    console.log("--------------------------------------------------");

    const choice = (
      await promptLine(rl, 'Press [Enter] to write your epigram, "r" to reroll, or "exit": ')
    ).toLowerCase();

    if (choice === "r" || choice === "reroll") {
      extracted = extractRandomPassage(prose, MAX_EXCERPT_WORDS);
      continue;
    }
    break;
  }

  console.log(`\nForm: ${EPIGRAM_FORM.name} — ${EPIGRAM_FORM.description}`);

  let submission = "";
  let wordCount = 0;

  while (true) {
    submission = await promptLine(
      rl,
      `\nDraft your epigram (${EPIGRAM_FORM.minWords}–${EPIGRAM_FORM.maxWords} words, or type "exit"):\n> `
    );
    wordCount = countWords(submission);

    if (wordCount >= EPIGRAM_FORM.minWords && wordCount <= EPIGRAM_FORM.maxWords) break;
    console.log(
      `Word count error: Must be ${EPIGRAM_FORM.minWords}–${EPIGRAM_FORM.maxWords} words (you wrote ${wordCount}). Try again.`
    );
  }

  console.log("\nEvaluating epigram...");

  const judgePrompt = `
You are an uncompromising literary critic evaluating a flash-writing epigram exercise.

SOURCE EXCERPT (VERBATIM PUBLIC-DOMAIN TEXT, <= 100 words, sentence-bounded):
"""
${extracted.passage}
"""

STUDENT EPIGRAM (${EPIGRAM_FORM.minWords}–${EPIGRAM_FORM.maxWords} words):
"""
${submission}
"""

Evaluate across these 5 criteria on a 0-10 scale:
1. style_alignment: Voice and cadence echo of the source author
2. motif_reuse: Subtle reinterpretation of symbols, images, or tensions from the excerpt
3. precision: Exactness of word choice and phrasing
4. concision: Zero wasted filler; sage insight is welcome, but penalize edict-like commands ("never", "always", "must")
5. originality: Fresh transformation (penalize verbatim copying from the excerpt)

Return ONLY a JSON object matching this exact schema:
{
  "style_alignment": number,
  "motif_reuse": number,
  "precision": number,
  "concision": number,
  "originality": number,
  "total_score": number,
  "feedback": "Concise line-wrapped notes detailing strengths and specific fixes"
}
`;

  const evalResponse = await generateResilientContent(ai, {
    contents: judgePrompt,
    config: { responseMimeType: "application/json" },
  });

  const evalText = evalResponse.text?.trim() || "{}";
  const evaluation: EvaluationScore = JSON.parse(evalText);

  console.log("\n==========================================");
  console.log(` SCORE: ${evaluation.total_score} / 50`);
  console.log("==========================================");
  console.log(`Style Alignment: ${evaluation.style_alignment}/10`);
  console.log(`Motif Reuse:     ${evaluation.motif_reuse}/10`);
  console.log(`Precision:       ${evaluation.precision}/10`);
  console.log(`Concision:       ${evaluation.concision}/10`);
  console.log(`Originality:     ${evaluation.originality}/10`);
  console.log("\nFEEDBACK:");
  console.log(evaluation.feedback);
  console.log("==========================================");

  const sessionRecord: SavedSession = {
    timestamp: new Date().toISOString(),
    userId: USER_ID,
    form: "epigram",
    authorOrWork: `"${work.title}" (${work.year}) — ${work.author} · VERBATIM`,
    passage: extracted.passage,
    openingSentence: extracted.openingSentence,
    closingSentence: extracted.closingSentence,
    userSubmission: submission,
    wordCount,
    evaluation,
    sourceMode: "verbatim-canon-random",
    gutenbergId: work.gutenbergId,
  };

  await saveState(sessionRecord);
  return sessionRecord;
}

export async function main() {
  const isWarm = process.argv.includes("--warm");
  const rl = readline.createInterface({ input, output });
  let ai: GoogleGenAI | null = null;
  const currentRunSessions: SavedSession[] = [];

  try {
    if (isWarm) {
      await warmCorpus();
      return;
    }

    const apiKey = process.env.GEMINI_API_KEY;
    if (!apiKey) {
      console.error("Error: GEMINI_API_KEY environment variable is missing.");
      process.exitCode = 1;
      return;
    }

    ai = new GoogleGenAI({ apiKey });

    while (true) {
      const completedSession = await runSingleSession(
        ai,
        rl,
        currentRunSessions.length + 1
      );
      if (completedSession) {
        currentRunSessions.push(completedSession);
      }

      await promptLine(
        rl,
        '\nPress [Enter] for another round, or type "exit" to quit: '
      );
    }
  } catch (error: any) {
    if (error instanceof ExitRequestedError) {
      console.log("\nExiting cleanly...");
      process.exitCode = 0;
    } else {
      console.error("\nExecution failed:", error?.message || error);
      process.exitCode = 1;
    }
  } finally {
    try {
      if (!isWarm) {
        await printClosingTrendComment(ai, currentRunSessions);
      }
    } catch (trendErr: any) {
      console.error("\n[Trends] Could not generate closing remark:", trendErr?.message || trendErr);
    }
    rl.close();
    process.exit(process.exitCode ?? 0);
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  main();
}
