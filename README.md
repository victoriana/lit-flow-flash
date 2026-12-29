# lit-flow-flash

**lit-flow-flash** pairs flow reading with flash compression: pick The Mysteries of Udolpho or The Great Gatsby, it draws a randomized, sentence-bounded excerpt of up to 100 words (rerollable), and you flash-write an **Epigram** (15–25 words) that echoes the passage's voice, carries its motifs forward, and reinterprets them in a new context. A fact-based coach scores your epigram against that excerpt and tracks clarity and style trends across your run and in local state.

## Why it works

**lit-flow-flash** joins deliberate reading and flash compression into a single loop—without form pickers or manual boundary hunting.

The excerpt engine draws verbatim public-domain text from Project Gutenberg and slices a random passage locally (up to 100 words, snapped to sentence boundaries, with `r` / `reroll` support). No start/end phrase entry is required.

The writing target is fixed to **Epigram** (15–25 words): a single focused flash insight delivered in one conversational breath. Sage tone is welcome; edict-like commands (*never*, *always*, *must*) are penalized during evaluation.

No word is filler. Every word must earn its place by echoing the tone of what you read, carrying a motif forward, and reinterpreting it without verbatim copying. At exit, the coach summarizes your run's score progression, strongest/weakest criteria, and next focus.

## Try it yourself

See [sample-session2.md](sample-session.md) for a read→write→judge transcript illustrating epigram scoring against F. Scott Fitzgerald.

---

## The session loop

1. **Select a book** — *The Mysteries of Udolpho* or *The Great Gatsby*.
2. **Load & extract excerpt** — corpus loads from cache (or Project Gutenberg); a random sentence-bounded passage (up to 100 words) is sliced locally.
3. **Accept or reroll** — press **Enter** to keep the excerpt, or **`r`** / **`reroll`** to draw another.
4. **Draft epigram** — write **15–25 words** (enforced by the CLI before judging).
5. **Evaluate & save** — Gemini scores the epigram across five 0–10 metrics (out of 50) and appends the session to `.state/<USER_ID>.json`.
6. **Repeat or exit** — press **Enter** for another round, or type **`exit`** / **`quit`** / **`:q`** to print the closing trend summary for the current run.

## Corpus

The app draws verbatim excerpts from a closed two-book public-domain canon on Project Gutenberg US:

| Title | Author | Year | PG ID |
|---|---|---|---|
| *The Mysteries of Udolpho* | Ann Radcliffe | 1794 | [3268](https://www.gutenberg.org/ebooks/3268) |
| *The Great Gatsby* | F. Scott Fitzgerald | 1925 | [64317](https://www.gutenberg.org/ebooks/64317) |

Pre-warm the corpus once with python warm.py (or uv run warm.py / pip run warm.py) to download, clean, and cache both texts under CORPUS_DIR (.corpus/cache).

## Form

| Form | Word Count | Purpose & Conversational Equivalent |
|---|---|---|
| **Epigram** | 15–25 words | Single focused flash insight; 1 spoken breath/remark (sage allowed, avoid edicts) |

Word counts are strictly enforced by the CLI before submission to the evaluator.

## Architecture & Tech Stack

| Component | Runtime | Role | Key Files |
|---|---|---|---|
| **Orchestrator** | Python | Interactive CLI, random sentence-bounded excerpt slicer, epigram validation, Gemini evaluation, state saving, run trend summary | `main.py`, `orchestrator/*.py` |
| **Trends** | Python | Session loading, metric aggregation, canon work counts, legacy state compatibility | `orchestrator/trends.py` |
| **Eval Harness** | Python | Batch evaluation runner | `eval-harness/engine/evaluator.py` |

## Quick Start

### Prerequisites

- Node.js 18+ with `npm` (and `tsx`)
- Google Gemini API key (from Google AI Studio)

### Installation & Run

0. Pull code
```bash
# MinGW
#
# one-time
cd /c/Users/subspaceling/projects
git clone https://github.com/victoriana/ai-agent-scaffold
cd /c/Users/subspaceling/projects/lit-flow-flash
git pull origin main
#
# subsequent times
cd /c/Users/subspaceling/projects/lit-flow-flash
git pull origin main
# if you make a change perhaps using Visual Studio
git status
git add .
git commit -m "comment here"
git push origin main
```

1. Install dependencies:
```bash
pip install -r requirements.txt
# or: pip install -e .
# or: uv sync
```
2. Set your Google Gemini API key:
```bash
    # one time
    echo 'export GEMINI_API_KEY="your_api_key_here" >> ~/.bashrc
    # subsequently only do this
     ~/.bashrc
```
   (On Windows PowerShell: $env:GEMINI_API_KEY="your_api_key_here")

3. Pre-warm the corpus (downloads and caches all six novels):
```bash
    python warm.py          # or: python -m lit_flow.warm
```
4. Start an epigram session:
```bash
    python main.py          # or: python -m lit_flow
```
5. Typecheck:
```bash
   mypy orchestrator/      # or: pyright, ruff check
```

## Configuration

| Variable | Default | Description |
|---|---|---|
| `GEMINI_API_KEY` | *(required)* | Google AI Studio API key |
| `GEMINI_MODEL` | `gemini-3.8-flash` | Primary model at the top of the fallback cascade |
| `LLM_TIMEOUT_MS` | `25000` | Per-call timeout in milliseconds |
| `USER_ID` | `default` | Session identifier for state tracking (`.state/<USER_ID>.json`) |
| `CORPUS_DIR` | `.corpus` | Directory for cached raw and cleaned Gutenberg files |
| `PG_MIRROR` | `https://www.gutenberg.org` | Base URL for Project Gutenberg downloads |

### Example CLI Shortcuts

```bash
python warm.py              # pre-warm Udolpho and Gatsby
USER_ID=alex python main.py # save rounds to .state/alex.json
mypy orchestrator/          # verify Python types
```
## Scoring & State

Gemini evaluates each epigram on five metrics (0–10 scale):

| Metric | Description |
|---|---|
| `style_alignment` | Voice and cadence echo of the source author |
| `motif_reuse` | Subtle reinterpretation of symbols, images, or tensions from the excerpt |
| `precision` | Exactness of word choice and phrasing |
| `concision` | Zero wasted filler; sage insight allowed, edict-like commands penalized |
| `originality` | Fresh transformation (penalizes verbatim copying from the excerpt) |

**Total Score:** `style_alignment + motif_reuse + precision + concision + originality` (out of 50).

Sessions are saved to `.state/<USER_ID>.json` with `form: "epigram"`, `sourceMode: "verbatim-canon-random"`, `gutenbergId`, boundary sentences, excerpt, submission, word count, and evaluation scores. Legacy `.state/*.json` records from earlier multi-form runs remain readable by `trends.ts` (or filterable via `strictEpigramOnly: true`).


## What Makes This Special

Instead of an open-ended chat box or a manual boundary-hunting ritual, **lit-flow-flash** pairs low-friction excerpting (`r` to reroll, sentence-bounded <= 100 words) with a single high-leverage constraint (15–25 word epigrams) and strict post-round scoring. It acts as a cognitive gym for compression, cadence, and conversational precision.

**NEXT STEPS:**
Implementing Adaptive Passage Selection as a bounded tool-calling loop makes your system legitimately and unmistakably agentic, while keeping the rest of your app fast, predictable, and easy to understand.
Here is why interviewers and hiring managers recognize this pattern immediately:
• Autonomous Tool Use: You don't pre-fetch the user's history or search the book in Python before calling Gemini. Instead, you give Gemini a goal ("Pick a <=100-word excerpt tailored to this user's recent weaknesses") and two tools (read_user_history and search_passages).
• Multi-Step Reasoning (Plan -> Act -> Observe):
	• Step 1: Gemini decides to call read_user_history(user_id) and sees you scored 3/10 on Style Alignment in The Great Gatsby.
	• Step 2: Gemini decides to call search_passages(book="gatsby", query="green light bay twilight cadence") to find a rhythm-heavy passage.
	• Step 3: Gemini selects the best candidate, explains why it chose it for your practice, and terminates the loop.
• Production Guardrail: If the agent reaches MAX_STEPS = 3 or hits an API timeout, it gracefully falls back to your existing sample_excerpt() function—so the user experience never breaks.

What We'll Build (Plain Python, Zero Heavy Frameworks)

We can add a single, readable file orchestrator/agent.py (~120 lines) that uses Gemini's native tools / functionDeclarations REST API (matching your existing urllib.request setup) and hooks into orchestrator/main.py right where sample_excerpt() is called—so pressing r can either ask the agent for another pick or fall back to random sampling.
Ready for me to write orchestrator/agent.py and show you the exact 5-line hook in orchestrator/main.py to wire it in?


---
