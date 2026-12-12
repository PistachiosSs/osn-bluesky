# Search strategy: the AI pause debate on Bluesky (June–October 2026)

This document describes exactly how our collection was made, so that other groups can reproduce it.
The code is in this repository: `collector.py` (collection), `search_queries.py` (queries),
`relevance_filter.py` (Boolean filter), `step6_network.py` (reply network).

## 1. Time window and language

- **From** 1 June 2026, 00:00 UTC **to** 1 November 2026, 00:00 UTC (exclusive), so up to and including 31 October 2026.
- English posts only (`lang = "en"` in the search API).
- Bluesky's official search API (`app.bsky.feed.searchPosts`), logged in with an app password, `sort = latest`, 100 posts per page.

## 2. Why many simple queries

Bluesky search does **not** support `OR`, brackets, wildcards (`*`) or proximity (`~5`).
We tested this: such queries return 0 results. Plain words and `"exact phrases"` work, and
several terms in one query must all appear (AND).
So we run many simple queries and apply the full Boolean logic locally afterwards (section 5).

Note: Bluesky also matches text in link previews and image descriptions, not only the post text.
That is why we store the link preview and filter on it as well.

## 3. Queries (five categories)

Queries are sent exactly as written below (quotes = exact phrase).

| Cat | Purpose | Queries |
|---|---|---|
| **A** | Direct pause debate: find explicit arguments | `"AI pause"`, `"pause AI"`, `PauseAI`, `"pause on AI"`, `"global pause" AI`, `"AI moratorium"`, `"moratorium on AI"`, `"Pause Giant AI Experiments"`, `"pause in AI development"`, `"six-month pause" AI`, `"six month pause" AI`, `"Statement on Superintelligence"` |
| **B** | Broader restrictions: posts without the phrase "AI pause" | `"AI slowdown"`, `"slow down AI"`, `"slowdown in AI"`, `"slow the pace" AI`, `"ban superintelligence"`, `"superintelligence ban"`, `"ban on superintelligence"`, `"ban artificial superintelligence"`, `"pause development" AI`, `"pause training" AI`, `"halt development" AI`, `"halt training" AI`, `"AI development" restrictions` |
| **C** | Important figures: reactions to public figures | `"Sam Altman" pause`, `Altman "AI safety"`, `"Elon Musk" AI slowdown`, `Musk Amodei`, `"Dario Amodei" AI`, `"Bernie Sanders" superintelligence`, `"Greg Casar" AI`, `Trump "AI regulation"`, `"David Sacks" "AI pause"` |
| **D** | Events and documents | `"Ban Artificial Superintelligence Act"`, `"Hugging Face" hack`, `"Hugging Face" breach`, `"Hugging Face" attack` |
| **E** | Community discussions: discover communities | `"AI governance"`, `"AI alignment"`, `"AI regulation"`, `"AI acceleration"` |
| **F** | Event-specific (iteration 3 only, section 9) | `Anthropic pledge`, `"safety pledge"`, `"responsible scaling policy"`, `"Pacing the Frontier"`, `superintelligence ban`, `"Anthropic pause"`, `"global pause"`, `"OpenAI pause"`, `"training pause"`, `"pace the frontier"`, `"Amodei essay"`, `"Sanders AI bill"`, `"Anthropic delay"`, `"halt AI"` |
| **G** | Anti-pause signals (iteration 3 only, section 9) | `accelerationism`, `"e/acc"`, `"AI doomers"`, `"AI hype"`, `"regulation kills innovation"`, `"China AI race"` |

Categories F and G are defined in `collect_events.py`; A–E are in `search_queries.py`.

**Removed after the test run** (almost only off-topic results, 1–3% relevant):
`"frontier AI"` (B), `"Pacing the Frontier"` and `"Pace the Frontier"` (D).
They are still used as terms inside the relevance filter.

## 4. Month by month, with page caps

- The window is split into five calendar months (June, July, August, September, October 2026).
- **Every query is run once per month**, using the API's `since` / `until` parameters.
  This gives every month a fair share instead of mostly the newest posts.
- Page cap per query per month (1 page = up to 100 posts):
  - categories **A, B, D: 20 pages** (effectively everything)
  - categories **C, E: 3 pages** (very high volume)
- A post found by several queries is stored once and keeps all of them.

## 5. Relevance filter (`relevance_filter.py`)

Applied to the **post text plus the link preview** (link card title and description).
Case-insensitive. Every post is kept; the filter only sets a flag.

A post is **pause-relevant** (`is_pause_relevant = 1`) if it has

**(1) an AI term**: "artificial intelligence", "AI" (as a whole word), "generative AI", "frontier AI",
"large language model(s)", "superintelligence", "AGI", "PauseAI" ("Pause AI" is covered by "AI")

**AND (2) at least one of:**

- **a. a pause phrase**: "AI pause", "pause AI", "PauseAI", "pause on AI", "global pause", "AI moratorium",
  "moratorium on AI", "Pause Giant AI Experiments", "pause in AI development", "Statement on Superintelligence",
  "AI slowdown", "slow down AI", "slowdown in AI", "slow the pace", "ban artificial superintelligence"
  (also covers "Ban Artificial Superintelligence Act"), "ban on superintelligence", "superintelligence ban",
  "Pacing the Frontier", "Pace the Frontier"
- **b. a proximity match**: one of the words pause / paused / pausing / halt / slow with **at most 5 other words**
  between it and development / training (either order). Example: "halt all new model training" matches.
- **c. a restriction word and a target word** anywhere in the post:
  restriction = pause, pausing, moratorium, halt, suspension, prohibition, ban, "six-month pause", "six month pause";
  target = development, training, "frontier model(s)", superintelligence.

Words must match exactly as listed (e.g. "halted" or "bans" do not count).

**Hugging Face flag** (`is_hf_incident = 1`): the post mentions "Hugging Face" together with a word starting
with hack, breach or attack (e.g. "hacked", "attackers"). Use it to exclude the incident later if needed.

Run `python relevance_filter.py` to see the filter on example sentences.

## 6. Which conversations are crawled

For each search hit that is a reply or has replies, we look at the **first post of its conversation**.
The full reply tree (up to 100 levels) is crawled if

- the first post is itself a search hit from category **A, B or D**, **or**
- the first post passes the relevance filter.

Conversations whose first post fails the filter and is not an A/B/D hit (typically from categories C and E)
are **not** crawled, to avoid huge off-topic threads. Deleted first posts are skipped.

## 7. Output files and columns

All files are in `output_pause_2026-06-01_2026-11-01/`. Lists inside one cell are separated by ` | `.

### posts.csv (one row per post)

| Column | Meaning |
|---|---|
| uri | Unique Bluesky id of the post |
| author_did | Permanent id of the author |
| author_handle | Author's handle at collection time |
| created_at | Time the post was written (UTC) |
| text | Post text |
| link_text | Title and description of the link preview, if the post shares a link |
| langs | Language tags set by the author |
| parent_uri | Post this one replies to (empty if not a reply) |
| root_uri | First post of the conversation |
| replies, likes, reposts, quotes | Counts at collection time |
| source | `search` = found by a query; `thread` = found only by crawling a conversation |
| search_category | Category (A–E) of the queries that found it (empty for thread posts) |
| matched_queries | All queries that found it |
| search_month | Month slice(s) in which it was found (YYYY-MM) |
| is_pause_relevant | 1 if it passes the relevance filter (section 5), else 0 |
| is_hf_incident | 1 if it is about the Hugging Face hack/breach/attack, else 0 |

### edges.csv (one row per reply)

| Column | Meaning |
|---|---|
| reply_uri | The reply post |
| source_did | Author of the reply |
| target_did | Author of the post being replied to |
| root_uri | Conversation it belongs to |
| created_at | Time of the reply |
| is_self | 1 if the author replied to themselves (removed in the network analysis) |

### conversations.csv (one row per conversation found)

| Column | Meaning |
|---|---|
| root_uri | First post of the conversation |
| query | First query that led to it |
| category | Categories of the search hits that led to it |
| on_topic | 1 = crawled (or to be crawled), 0 = not |
| screen_reason | `search hit A/B/D` or `relevant first post` (empty if not crawled) |
| status | `done`, `off_topic`, `missing` (first post deleted) or `failed` |
| reply_links | Number of replies collected |
| error | Error message if crawling failed |

### run_summary.json

Settings and counts of the run: time window, months, all queries, page caps, posts per category / month / query,
number of relevant posts, conversations crawled and reply links.

## 8. How to reproduce

```bash
pip install -r requirements.txt
# .env with BSKY_HANDLE and BSKY_APP_PASSWORD (a Bluesky app password)
python collector.py --test   # optional: 1 page per query, October only, separate files
python collector.py          # full run; if it stops, run it again and it continues
python step6_network.py      # reply network and communities
```

Results can differ slightly between runs, because posts can be deleted or made private after we collected them,
and because Bluesky's search index can change over time.

## 9. Iteration 3: event windows 2026 (`collect_events.py`)

Sections 1–8 describe the June–October collection. Iteration 3 reuses its queries, filter and crawler, with these
changes.

**Windows.** 7 event windows (day 0 ± 5 days) and 3 baselines of 11 days (see README). Every post gets
`window_id`, `day_offset`, `phase` (`pre_window` / `before` / `event` / `after` / `baseline`) and `breach_day`.
E3 is anchored to 28 July. Its days 16–22 July are `pre_window`, and 21 July (the Hugging Face breach) is flagged
`breach_day = 1`.

**Pause stream.** All 62 queries (A–G) run in **all** windows, one request series per query per **day**, with all
pages and no cap (safety stop at 200 pages; no day reached it). Multi-word F and G queries were sent as exact
phrases.
- `query_category` lists every category that found a post.
- `found_by_general = 1` if any A–E or G query found it.

**Why F and G.**
- F catches posts about the specific events, which often lack the general pause phrases.
- G tries to reach the anti-pause side, which rarely uses pause words.

**Results for F and G.**
- F added 1,343 posts that no other query found, 406 of them pause-relevant.
- G added 4,579 posts, but only 11 G posts pass the relevance filter.
- The filter also misses most E1 pledge posts. So anti-pause voices and the pledge debate have to be measured by
  labelling, not by the filter.

**AI sample.** 5 general AI queries (`AI`, `"artificial intelligence"`, `ChatGPT`, `OpenAI`, `Anthropic`), in
1-hour slices, with one page (100 newest posts) per query per slice. It gives the share of pause-relevant posts in
general AI talk per window (`ai_share`). For `AI`, one page covers only the last minutes of each hour, so use the
share to compare windows, not as an absolute share.

**Crawl.** The full reply tree (depth 100) of every conversation whose first post is pause-relevant and dated inside a
window. Conversations and replies are placed by the first post's date.

**Cleaning.**
- Bot-like posts are flagged by `bot_detection.py`.
- Duplicates (same author, same text of at least 20 characters; the earliest is kept) get `is_duplicate = 1`.
- The summary counts only clean posts.

**Gaps.**
- E7 (25 Nov – 5 Dec) is incomplete and needs a top-up.
- About 4,300 first posts could not be fetched (mostly deleted).
- Details are in `output_events_2026/README.txt` and `collection_gaps.csv`.
