import * as fs from "node:fs/promises";
import * as path from "node:path";

export type FormType = "epigram";
export type CanonWorkId = "udolpho" | "gatsby";

export const CANON_GUTENBERG_IDS: Record<CanonWorkId, number> = {
  udolpho: 3268,
  gatsby: 64317,
};

export interface EvaluationData {
  style_alignment?: number;
  motif_reuse?: number;
  precision?: number;
  concision?: number;
  originality?: number;
  total_score?: number;
  feedback?: string;
}

export interface SessionRecord {
  timestamp?: string;
  userId?: string;
  form?: FormType | "vignette" | "drabble" | string;
  authorOrWork?: string;
  bookTitle?: string;
  gutenbergId?: number;
  sourceMode?: "verbatim-canon-random" | "verbatim-canon" | string;
  wordCount?: number;
  evaluation?: EvaluationData;
  scores?: Record<string, number | undefined>;
  feedback?: string;
}

export interface TrendSummary {
  form: FormType;
  totalSessions: number;
  recentAverage: number;
  overallAverage: number;
  latestScore: number;
  deltaFromPrev: number | null;
  weakestMetric: { name: string; avg: number };
  strongestMetric: { name: string; avg: number };
  byWork: Record<CanonWorkId, number>;
  recentNotes: string[];
}

export interface TrendFilter {
  workId?: CanonWorkId;
  gutenbergId?: number;
  /** When true, excludes legacy non-epigram records instead of normalizing them. */
  strictEpigramOnly?: boolean;
}

function getStatePath(userId = process.env.USER_ID || "default"): string {
  const safeId = userId.replace(/[^a-zA-Z0-9_-]/g, "_") || "default";
  return path.resolve(process.cwd(), ".state", `${safeId}.json`);
}

export async function loadState(userId = process.env.USER_ID || "default"): Promise<SessionRecord[]> {
  try {
    const raw = await fs.readFile(getStatePath(userId), "utf-8");
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) return parsed;
    if (Array.isArray(parsed?.sessions)) return parsed.sessions;
    if (Array.isArray(parsed?.history)) return parsed.history;
    return [];
  } catch {
    return [];
  }
}

export async function loadDefaultState(): Promise<SessionRecord[]> {
  return loadState("default");
}

function readCriterion(s: SessionRecord, snakeKey: string, camelKey: string): number {
  const evalObj = (s.evaluation ?? {}) as Record<string, unknown>;
  const scoreObj = (s.scores ?? {}) as Record<string, unknown>;

  const raw = evalObj[snakeKey] ?? scoreObj[camelKey] ?? scoreObj[snakeKey];
  return typeof raw === "number" && Number.isFinite(raw) ? raw : 0;
}

function getSessionTotal(s: SessionRecord): number {
  if (typeof s.evaluation?.total_score === "number" && Number.isFinite(s.evaluation.total_score)) {
    return s.evaluation.total_score;
  }
  return (
    readCriterion(s, "style_alignment", "styleAlignment") +
    readCriterion(s, "motif_reuse", "motifReuse") +
    readCriterion(s, "precision", "precision") +
    readCriterion(s, "concision", "concision") +
    readCriterion(s, "originality", "originality")
  );
}

function inferWorkId(s: SessionRecord): CanonWorkId | null {
  if (s.gutenbergId === CANON_GUTENBERG_IDS.udolpho) return "udolpho";
  if (s.gutenbergId === CANON_GUTENBERG_IDS.gatsby) return "gatsby";

  const haystack = `${s.bookTitle ?? ""} ${s.authorOrWork ?? ""}`.toLowerCase();
  if (haystack.includes("udolpho")) return "udolpho";
  if (haystack.includes("gatsby")) return "gatsby";
  return null;
}

function filterSessions(history: SessionRecord[], filter?: TrendFilter): SessionRecord[] {
  let rows = history;

  if (filter?.strictEpigramOnly) {
    rows = rows.filter((s) => s.form === "epigram");
  }

  if (filter?.workId) {
    const targetId = CANON_GUTENBERG_IDS[filter.workId];
    rows = rows.filter((s) => s.gutenbergId === targetId || inferWorkId(s) === filter.workId);
  } else if (typeof filter?.gutenbergId === "number") {
    rows = rows.filter((s) => s.gutenbergId === filter.gutenbergId);
  }

  return rows;
}

export function analyzeTrends(
  history: SessionRecord[],
  filter?: TrendFilter
): TrendSummary | null {
  if (!Array.isArray(history) || history.length === 0) return null;

  const scoped = filterSessions(history, filter);
  if (scoped.length === 0) return null;

  const recent = scoped.slice(-5);
  const avg = (nums: number[]) =>
    nums.length === 0 ? 0 : nums.reduce((a, b) => a + b, 0) / nums.length;

  const totals = scoped.map(getSessionTotal);
  const recentTotals = recent.map(getSessionTotal);

  const latestScore = totals[totals.length - 1];
  const prevScore = totals.length > 1 ? totals[totals.length - 2] : null;

  const metricDefs = [
    { name: "Style Alignment", snake: "style_alignment", camel: "styleAlignment" },
    { name: "Motif Reuse", snake: "motif_reuse", camel: "motifReuse" },
    { name: "Precision", snake: "precision", camel: "precision" },
    { name: "Concision", snake: "concision", camel: "concision" },
    { name: "Originality", snake: "originality", camel: "originality" },
  ];

  const metricAverages = metricDefs.map((m) => ({
    name: m.name,
    avg: Number(avg(recent.map((s) => readCriterion(s, m.snake, m.camel))).toFixed(2)),
  }));

  metricAverages.sort((a, b) => a.avg - b.avg);

  const byWork: Record<CanonWorkId, number> = { udolpho: 0, gatsby: 0 };
  for (const s of scoped) {
    const workId = inferWorkId(s);
    if (workId) byWork[workId]++;
  }

  const recentNotes = recent
    .slice(-3)
    .map((s) => {
      const note = s.evaluation?.feedback ?? s.feedback;
      if (!note) return null;
      const formLabel: FormType = "epigram";
      const scoreLabel = getSessionTotal(s);
      return `[${formLabel} | ${scoreLabel}/50]: ${note}`;
    })
    .filter((n): n is string => Boolean(n));

  return {
    form: "epigram",
    totalSessions: scoped.length,
    recentAverage: Number(avg(recentTotals).toFixed(1)),
    overallAverage: Number(avg(totals).toFixed(1)),
    latestScore,
    deltaFromPrev: prevScore !== null ? Number((latestScore - prevScore).toFixed(1)) : null,
    weakestMetric: metricAverages[0],
    strongestMetric: metricAverages[metricAverages.length - 1],
    byWork,
    recentNotes,
  };
}

export const computeTrends = analyzeTrends;
