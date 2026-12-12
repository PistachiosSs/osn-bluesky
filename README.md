# Stop or Accelerate? The AI Pause Debate on Bluesky

Team 4 · COIN Online Social Networks (Uni Bamberg)
Ibad Ur Rehman · Huzaifa Jamal · Usama Bin Ayaz

## Research questions

**Big question:** How do people on Bluesky debate pausing, slowing or accelerating the development of advanced AI?

- **RQ1 · Topics:** What do people discuss when AI pauses and slowdowns are in the news?
- **RQ2 · Attitudes:** Do they support or oppose a pause, and does this change around key events?
- **RQ3 · Communities:** Who replies to whom, and which communities form?

## Iteration 3: event windows 2026

We collect Bluesky posts in **10 windows**: 7 events and 3 quiet baselines. Each event window runs from 5 days
before to 5 days after day 0 (phases `before`, `event`, `after`).

| Window | Day 0 | Event | Days |
|---|---|---|---|
| E1 | 2026-02-25 | Anthropic drops its pause pledge | 02-20 – 03-02 |
| E2 | 2026-06-04 | Anthropic calls on labs to pause | 05-30 – 06-09 |
| E3 | 2026-07-28 | Second event (Hugging Face breach on 07-21 is flagged `breach_day`; 07-16 – 07-22 = `pre_window`) | 07-16 – 08-02 |
| E4 | 2026-08-18 | OpenAI two-week training pause | 08-13 – 08-23 |
| E5 | 2026-09-12 | Amodei essay "We Must Pace the Frontier" | 09-07 – 09-17 |
| E6 | 2026-09-23 | Superintelligence ban bill introduced | 09-18 – 09-28 |
| E7 | 2026-11-30 | Anthropic delays its next model | 11-25 – 12-05 |
| B1, B2, B3 | – | Baselines (phase `baseline`) | 03-23 – 04-02, 05-04 – 05-14, 10-20 – 10-30 |

Notes: E6 `before` overlaps the end of E5. **E7 is incomplete** (collected on 2 December) and needs a top-up
collection.

`collect_events.py` is the source of truth for the windows and queries. [docs/event_windows.csv](docs/event_windows.csv)
and [docs/queries_F_G.csv](docs/queries_F_G.csv) (posts found per F/G query) are copies for reference only and hold
no post data.

### Two search streams

| Stream | Queries | How |
|---|---|---|
| **Pause stream** | 62 queries in categories A–G (A–E in `search_queries.py`; F event-specific and G anti-pause signals in `collect_events.py`) | one request series per query per **day**, all pages, English |
| **AI sample** | `AI`, `"artificial intelligence"`, `ChatGPT`, `OpenAI`, `Anthropic` | **one page** (100 newest posts) per query per **hour**: a systematic sample to measure the share of pause talk |

Then:
1. Every post gets the relevance flag from `relevance_filter.py`.
2. The full reply tree of every pause-relevant first post is crawled (for RQ3).
3. Bot-like posts (`bot_detection.py`) and duplicates are flagged.

See [SEARCH_STRATEGY.md](SEARCH_STRATEGY.md) for all queries and rules.

### Hand labelling and model labelling (round 4)

110 posts were labelled blind by two coders (Huzaifa and Usama) with [docs/codebook_v3_3.md](docs/codebook_v3_3.md):
relevance (yes/no) and stance (supports / opposes / mixed / no clear stance). Cohen's κ was 0.876 for relevance,
0.616 for stance and 0.713 for the combined label. Disagreements were settled in discussion. A local model
(qwen3:8b via Ollama) labelled the same posts and was scored against the final labels.

## Scripts

| Script | What it does |
|---|---|
| `collect_events.py` | Iteration 3 collection: windows, both streams, reply trees, cleaning and summary (stages below) |
| `collector.py` | Bluesky login, rate-limit-safe requests and helpers (also the earlier June–October collection) |
| `search_queries.py` | Pause-stream queries, categories A–E |
| `relevance_filter.py` | Boolean relevance filter and Hugging Face flag (`python relevance_filter.py` shows examples) |
| `bot_detection.py` | Flags bot-like posts and accounts; uses `manual_bot_accounts.txt` |
| `step6_network.py` | Reply network, Louvain communities (seed 42), modularity and betweenness |
| `make_round4_sheets.py` | Draws the 110 round-4 posts (seed 44) and makes the blind coding sheets |
| `agreement.py` | Cohen's κ between the two coders, `disagreements.xlsx`, and (`--score`) Qwen vs. final labels |
| `qwen_label.py` | Labels the round-4 posts with qwen3:8b on a local Ollama server (no post text leaves the computer) |
| `make_round3_sheets.py`, `classify_posts.py`, `make_sample_findings.py`, `make_presentation_data.py` | Earlier rounds and the status-meeting / presentation numbers (June–October collection) |

## Setup

Requires Python 3.10 or newer.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
```

Create a file called `.env` in the project folder (it is ignored by Git):

```
BSKY_HANDLE=yourname.bsky.social
BSKY_APP_PASSWORD=xxxx-xxxx-xxxx-xxxx
```

Use a Bluesky **app password** (Settings → Privacy and Security → App Passwords), never your main password.

Two account lists are kept local and are not in the repository, so no real account is named in public:
`manual_bot_accounts.txt` (for `bot_detection.py`) and `seed_accounts.txt` (for `make_presentation_data.py`).
Copy the examples in `docs/` to create them. Both scripts still run without them and print a note.

For `qwen_label.py`, install [Ollama](https://ollama.com), then run `ollama pull qwen3:8b` and keep `ollama serve`
running.

## Run

Every collection stage saves after each request: if it stops, run the same command again and it continues.

```bash
python collect_events.py windows    # write event_windows.csv
python collect_events.py pause      # pause stream (62 queries, day by day)
python collect_events.py ai         # AI sample (hour by hour; add --ai-ok if the estimate is over 3 hours)
python collect_events.py crawl      # screen first posts and crawl reply trees
python collect_events.py clean      # export posts/edges/conversations, bot detection, duplicates
python collect_events.py summary    # summary.csv, category F/G tables

python make_round4_sheets.py        # round-4 coding sheets (coding/round4/)
python qwen_label.py --limit 5      # speed test; without --limit: all 110 posts (resumable)
python agreement.py                 # agreement report + disagreements.xlsx
python agreement.py --score         # after final labels are filled in: Qwen vs. final labels
```

## Where the outputs go

| Folder | Contents |
|---|---|
| `output_events_2026/` | `events_2026.db`, `posts.csv`, `edges.csv`, `conversations.csv`, `summary.csv`, `event_windows.csv`, `collection_gaps.csv`, `queries_F_G.csv`, bot tables, logs, `README.txt` |
| `coding/round4/` | coding sheets, `round4_key.csv`, `qwen_labels.csv`, `disagreements.xlsx`, `final_labels.csv`, `agreement_report.md` |
| `output_pause_2026-06-01_2026-11-01/` | the earlier June–October collection (`collector.py`) |

## Data and ethics

- Only public posts, collected through Bluesky's official API.
- **Collected data is not part of this repository.** Databases, CSV/JSON/XLSX files, the output and coding
  folders and all exports are excluded by `.gitignore` and shared only within the team.
- Post texts are never sent to online APIs for the 2026 data; model labelling runs locally.
- Users are anonymised in all reports and slides.
- Ethics approval is not required for this project under Uni Bamberg regulations, as confirmed by Prof. Janine Hacker (October 2026).
