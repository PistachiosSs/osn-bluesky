"""
Bluesky collector v3 - AI pause debate, month by month, robust and resumable.

What it does, in four phases:
  1. SEARCH  : every query (search_queries.py), once per month, page by page
  2. SCREEN  : check the FIRST post of every conversation; keep only relevant ones
  3. CRAWL   : walk the full reply tree of every kept conversation
  4. EXPORT  : write posts.csv, edges.csv, conversations.csv and run_summary.json

Every post gets flags from relevance_filter.py (is_pause_relevant, is_hf_incident).
No post is deleted; non-relevant posts are only flagged.

Why it does not lose work:
  - Everything is saved to a small database file (SQLite) after every page and
    every conversation. If the script stops (crash, Wi-Fi, laptop closed), just run
    it again: it continues where it stopped instead of starting over.
  - Temporary errors (rate limits, network) are retried with increasing waits.
  - Permanent errors (deleted / blocked posts) are recorded and skipped.

Run:       python collector.py
Test run:  python collector.py --test   (1 page per query per month, no crawling;
                                         uses its own database and output folder)
"""
import json
import logging
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from itertools import zip_longest

import pandas as pd
from atproto import Client
from dotenv import load_dotenv

from relevance_filter import is_hf_incident, is_pause_relevant
from search_queries import CATEGORIES, MAX_PAGES, TRUSTED_CATEGORIES

# ======================= SETTINGS (change these) =======================
RUN_TAG = "pause"                # name of this collection, part of the file names
SINCE = "2026-06-01T00:00:00Z"   # start of time window (first day of a month)
UNTIL = "2026-11-01T00:00:00Z"   # end of time window, exclusive (= up to 31 Oct 2026)
LANG = "en"                      # search language
MAX_THREADS = None     # None = crawl ALL kept conversations; or a number
THREAD_DEPTH = 100     # how many reply levels to follow
PAUSE = 0.3            # seconds between requests (be polite to the server)
MAX_RETRIES = 6        # attempts for temporary errors before giving up
TEST_MONTHS = ["2026-10"]  # months used by the --test run; None = all months
# Queries, categories and page caps per category live in search_queries.py
# =======================================================================

TEST = "--test" in sys.argv

# One database per run, so different runs never mix
RUN_NAME = f"{RUN_TAG}_{SINCE[:10]}_{UNTIL[:10]}"
if TEST:
    RUN_NAME += "_test" + ("_" + "_".join(TEST_MONTHS) if TEST_MONTHS else "")
DB_FILE = f"bluesky_{RUN_NAME}.db"
OUT_DIR = f"output_{RUN_NAME}"
SEP = " | "                      # separator for lists inside one cell

QUERY_CATEGORY = {q: cat for cat, queries in CATEGORIES.items() for q in queries}
assert len(QUERY_CATEGORY) == sum(map(len, CATEGORIES.values())), "a query is listed twice"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.FileHandler(f"collector_{RUN_NAME}.log", encoding="utf-8"),
              logging.StreamHandler()],
)
logging.getLogger("httpx").setLevel(logging.WARNING)   # hide one line per request
log = logging.info


def month_slices(since, until):
    """Split the time window into calendar months: [(label, since, until), ...]."""
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    start = datetime.strptime(since, fmt).replace(tzinfo=timezone.utc)
    end = datetime.strptime(until, fmt).replace(tzinfo=timezone.utc)
    slices = []
    while start < end:
        nxt = datetime(start.year + start.month // 12, start.month % 12 + 1, 1, tzinfo=timezone.utc)
        nxt = min(nxt, end)
        slices.append((start.strftime("%Y-%m"), start.strftime(fmt), nxt.strftime(fmt)))
        start = nxt
    return slices


MONTHS = month_slices(SINCE, UNTIL)
if TEST and TEST_MONTHS:
    MONTHS = [m for m in MONTHS if m[0] in TEST_MONTHS]


def page_cap(category):
    return 1 if TEST else MAX_PAGES[category]


def link_text(record):
    """Title and description of the link preview (link card), if the post has one."""
    embed = getattr(record, "embed", None)
    parts = []
    for e in (embed, getattr(embed, "media", None)):       # media = link card next to a quote
        ext = getattr(e, "external", None)
        if ext is not None:
            parts += [getattr(ext, "title", "") or "", getattr(ext, "description", "") or ""]
    return " | ".join(p.strip() for p in parts if p and p.strip())


def merge(cell, value):
    """Add value to a ' | '-separated cell if it is not there yet."""
    items = [x for x in (cell or "").split(SEP) if x]
    if value and value not in items:
        items.append(value)
    return SEP.join(items)


# ----------------------------------------------------------------------
# Database: the script's memory
# ----------------------------------------------------------------------
def open_db():
    db = sqlite3.connect(DB_FILE)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS posts (
            uri TEXT PRIMARY KEY, author_did TEXT, author_handle TEXT, created_at TEXT,
            text TEXT, link_text TEXT, langs TEXT, parent_uri TEXT, root_uri TEXT,
            replies INTEGER, likes INTEGER, reposts INTEGER, quotes INTEGER,
            source TEXT, search_category TEXT, matched_queries TEXT, search_month TEXT,
            is_pause_relevant INTEGER, is_hf_incident INTEGER);
        CREATE TABLE IF NOT EXISTS edges (
            reply_uri TEXT PRIMARY KEY, source_did TEXT, target_did TEXT,
            root_uri TEXT, created_at TEXT, is_self INTEGER);
        CREATE TABLE IF NOT EXISTS search_progress (
            query TEXT, month TEXT, category TEXT, cursor TEXT, pages INTEGER,
            posts INTEGER, done INTEGER, PRIMARY KEY (query, month));
        CREATE TABLE IF NOT EXISTS conversations (
            root_uri TEXT PRIMARY KEY, query TEXT, category TEXT, on_topic INTEGER,
            screen_reason TEXT, status TEXT, reply_links INTEGER, error TEXT);
    """)
    return db


def save_post(db, post, source, query="", category="", month=""):
    """Insert a post, or add the query / category / month if we already have it."""
    row = db.execute("SELECT matched_queries, search_category, search_month FROM posts WHERE uri = ?",
                     (post.uri,)).fetchone()
    if row:
        if source == "search":  # a search hit is stronger evidence than a thread find
            db.execute("""UPDATE posts SET source = 'search', matched_queries = ?,
                          search_category = ?, search_month = ? WHERE uri = ?""",
                       (merge(row[0], query), merge(row[1], category), merge(row[2], month), post.uri))
        return
    r = post.record
    reply = getattr(r, "reply", None)
    text = getattr(r, "text", "") or ""
    link = link_text(r)
    db.execute(
        # columns named, so extra columns added later (is_bot_like, bot_detection.py) do not break this
        "INSERT INTO posts (uri, author_did, author_handle, created_at, text, link_text, langs, "
        "parent_uri, root_uri, replies, likes, reposts, quotes, source, search_category, "
        "matched_queries, search_month, is_pause_relevant, is_hf_incident) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (post.uri, post.author.did, post.author.handle, getattr(r, "created_at", ""),
         text, link, ",".join(getattr(r, "langs", None) or []),
         reply.parent.uri if reply else "", reply.root.uri if reply else post.uri,
         post.reply_count or 0, post.like_count or 0, post.repost_count or 0,
         post.quote_count or 0, source, category, query, month,
         int(is_pause_relevant(text, link)), int(is_hf_incident(text, link))),
    )


# ----------------------------------------------------------------------
# Safe API calls: retry temporary errors, skip permanent ones
# ----------------------------------------------------------------------
class PermanentError(Exception):
    """The request can never succeed (deleted, blocked, invalid) - skip it."""


def safe_call(client, func, params, what):
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            result = func(params=params)
            time.sleep(PAUSE)
            return result
        except Exception as error:
            response = getattr(error, "response", None)
            status = getattr(response, "status_code", None)
            headers = getattr(response, "headers", None) or {}

            if status == 429:                                  # rate limited
                reset = headers.get("ratelimit-reset") or headers.get("RateLimit-Reset")
                wait = max(5, int(reset) - int(time.time())) if reset else 60
                wait = min(wait, 900)
                log(f"  rate limit reached - waiting {wait}s ({what})")
                time.sleep(wait)
                continue
            if status == 401:                                  # session expired
                log("  session expired - logging in again")
                login(client)
                continue
            if status is not None and 400 <= status < 500:     # deleted / blocked / invalid
                raise PermanentError(f"HTTP {status}: {str(error)[:150]}")

            wait = min(2 ** attempt, 120)                      # network or server error
            log(f"  {type(error).__name__} on {what} - retry {attempt}/{MAX_RETRIES} in {wait}s")
            time.sleep(wait)
    raise RuntimeError(f"gave up after {MAX_RETRIES} attempts: {what}")


def login(client):
    handle, password = os.getenv("BSKY_HANDLE"), os.getenv("BSKY_APP_PASSWORD")
    if not handle or not password:
        raise SystemExit("Missing BSKY_HANDLE or BSKY_APP_PASSWORD in your .env file.")
    client.login(handle, password)


# ----------------------------------------------------------------------
# Phase 1: search, every query once per month
# ----------------------------------------------------------------------
def search_one(client, db, query, category, month, since, until):
    row = db.execute("SELECT cursor, pages, posts, done FROM search_progress WHERE query = ? AND month = ?",
                     (query, month)).fetchone()
    cursor, pages, found, done = row if row else (None, 0, 0, 0)
    cap = page_cap(category)
    if done:
        return pages, found, True
    while pages < cap:
        params = {"q": query, "lang": LANG, "since": since, "until": until,
                  "limit": 100, "sort": "latest"}
        if cursor:
            params["cursor"] = cursor
        try:
            res = safe_call(client, client.app.bsky.feed.search_posts, params, f"search {query} {month}")
        except (PermanentError, RuntimeError) as error:
            log(f"  {month} {query}: stopped on page {pages + 1} ({error})")
            break
        pages += 1
        for post in res.posts:
            save_post(db, post, "search", query, category, month)
        found += len(res.posts)
        cursor = res.cursor
        finished = not cursor or not res.posts
        db.execute("INSERT OR REPLACE INTO search_progress VALUES (?,?,?,?,?,?,?)",
                   (query, month, category, cursor, pages, found, int(finished or pages >= cap)))
        db.commit()                                             # saved after every page
        if finished:
            break
    db.execute("""INSERT INTO search_progress VALUES (?,?,?,?,?,?,1)
                  ON CONFLICT (query, month) DO UPDATE SET done = 1""",
               (query, month, category, cursor, pages, found))
    db.commit()
    return pages, found, False


def phase_search(client, db):
    log(f"PHASE 1: searching {len(QUERY_CATEGORY)} queries x {len(MONTHS)} month(s)")
    for month, since, until in MONTHS:
        for query, category in QUERY_CATEGORY.items():
            pages, found, was_done = search_one(client, db, query, category, month, since, until)
            note = "already done" if was_done else f"pages={pages}"
            log(f"  {month}  {category}  {query:42} {note:14} posts={found}")


# ----------------------------------------------------------------------
# Phase 2: screen conversations by their first post
# ----------------------------------------------------------------------
def phase_screen(client, db):
    log("PHASE 2: screening conversations")
    rows = db.execute("""SELECT root_uri, matched_queries, search_category FROM posts
                         WHERE source = 'search' AND (replies > 0 OR parent_uri != '')""").fetchall()
    for root, queries, cats in rows:
        old = db.execute("SELECT category FROM conversations WHERE root_uri = ?", (root,)).fetchone()
        if old is None:
            db.execute("INSERT INTO conversations (root_uri, query, category, status) VALUES (?,?,?,'pending')",
                       (root, (queries or "").split(SEP)[0], cats))
        else:
            merged = old[0]
            for c in (cats or "").split(SEP):
                merged = merge(merged, c)
            db.execute("UPDATE conversations SET category = ? WHERE root_uri = ?", (merged, root))
    db.commit()

    todo = [r[0] for r in db.execute("SELECT root_uri FROM conversations WHERE on_topic IS NULL")]
    first_posts = {}   # root uri -> (text, link text, is a search hit from a trusted category)
    for uri in todo:
        row = db.execute("SELECT text, link_text, source, search_category FROM posts WHERE uri = ?",
                         (uri,)).fetchone()
        if row:
            trusted = row[2] == "search" and bool(set((row[3] or "").split(SEP)) & TRUSTED_CATEGORIES)
            first_posts[uri] = (row[0], row[1], trusted)
    # first posts we don't have: fetch them, 25 at a time
    missing = [u for u in todo if u not in first_posts]
    for i in range(0, len(missing), 25):
        batch = missing[i:i + 25]
        try:
            res = safe_call(client, client.app.bsky.feed.get_posts, {"uris": batch}, "get root posts")
            for post in res.posts:
                first_posts[post.uri] = (getattr(post.record, "text", ""), link_text(post.record), False)
        except (PermanentError, RuntimeError) as error:
            log(f"  could not fetch {len(batch)} root posts ({error})")

    for uri in todo:
        if uri not in first_posts:                              # deleted or blocked root
            db.execute("UPDATE conversations SET on_topic = 0, status = 'missing' WHERE root_uri = ?", (uri,))
            continue
        text, link, trusted = first_posts[uri]
        relevant = is_pause_relevant(text, link)
        keep = trusted or relevant
        reason = "search hit A/B/D" if trusted else ("relevant first post" if relevant else "")
        db.execute("UPDATE conversations SET on_topic = ?, screen_reason = ?, status = ? WHERE root_uri = ?",
                   (int(keep), reason, "pending" if keep else "off_topic", uri))
    db.commit()

    counts = dict(db.execute("SELECT status, COUNT(*) FROM conversations GROUP BY status").fetchall())
    log(f"  conversations: {sum(counts.values())} total | "
        f"kept {counts.get('pending', 0) + counts.get('done', 0) + counts.get('failed', 0)} | "
        f"off-topic {counts.get('off_topic', 0)} | root missing {counts.get('missing', 0)}")


# ----------------------------------------------------------------------
# Phase 3: crawl full reply trees
# ----------------------------------------------------------------------
def crawl_one(client, db, root):
    res = safe_call(client, client.app.bsky.feed.get_post_thread,
                    {"uri": root, "depth": THREAD_DEPTH}, "thread")
    links = 0
    stack = [res.thread]                       # walk the tree without deep recursion
    while stack:
        node = stack.pop()
        if not hasattr(node, "post"):          # deleted or blocked reply
            continue
        save_post(db, node.post, "thread")
        for child in (getattr(node, "replies", None) or []):
            if not hasattr(child, "post"):
                continue
            src, tgt = child.post.author.did, node.post.author.did
            db.execute("INSERT OR IGNORE INTO edges VALUES (?,?,?,?,?,?)",
                       (child.post.uri, src, tgt, root,
                        getattr(child.post.record, "created_at", ""), int(src == tgt)))
            links += 1
            stack.append(child)
    return links


def phase_crawl(client, db):
    log("PHASE 3: crawling conversations")
    pending = db.execute("SELECT root_uri, query FROM conversations WHERE status = 'pending'").fetchall()
    # take conversations from every query in turn, so no query dominates
    by_query = {}
    for root, query in pending:
        by_query.setdefault(query, []).append(root)
    order = [r for group in zip_longest(*by_query.values()) for r in group if r]

    already = db.execute("SELECT COUNT(*) FROM conversations WHERE status = 'done'").fetchone()[0]
    if MAX_THREADS is not None:
        order = order[:max(0, MAX_THREADS - already)]
    log(f"  {already} already crawled, {len(order)} to go")

    for i, root in enumerate(order, 1):
        try:
            links = crawl_one(client, db, root)
            db.execute("UPDATE conversations SET status = 'done', reply_links = ? WHERE root_uri = ?",
                       (links, root))
        except (PermanentError, RuntimeError) as error:
            db.execute("UPDATE conversations SET status = 'failed', error = ? WHERE root_uri = ?",
                       (str(error)[:200], root))
        db.commit()                                             # saved after every conversation
        if i % 25 == 0 or i == len(order):
            total = db.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
            log(f"  {i}/{len(order)} conversations, {total} reply links in total")


# ----------------------------------------------------------------------
# Phase 4: export
# ----------------------------------------------------------------------
def counts_of(series):
    """Count the items of a ' | '-separated column (a post can be in several)."""
    items = series.fillna("").str.split(SEP, regex=False).explode()
    return {k: int(v) for k, v in items[items != ""].value_counts().sort_index().items()}


def test_report(db, posts):
    """Per query: posts found and share passing is_pause_relevant (test run only)."""
    raw = pd.read_sql("SELECT query, category, month, posts FROM search_progress", db)
    progress = raw.pivot_table(index=["query", "category"], columns="month", values="posts",
                               aggfunc="sum", fill_value=0)
    progress["total"] = progress.sum(axis=1)
    progress = progress.reset_index()
    order = {q: i for i, q in enumerate(QUERY_CATEGORY)}             # same order as search_queries.py
    progress = progress.sort_values("query", key=lambda s: s.map(order))
    hits = posts[posts["source"] == "search"][["matched_queries", "is_pause_relevant"]].copy()
    hits["query"] = hits["matched_queries"].str.split(SEP, regex=False)
    share = hits.explode("query").groupby("query")["is_pause_relevant"].mean()
    progress["share_relevant"] = progress["query"].map(share).fillna(0).round(2)
    progress.columns.name = None
    progress.to_csv(f"{OUT_DIR}/test_report.csv", index=False, encoding="utf-8-sig")
    cats = hits.assign(category=posts.loc[hits.index, "search_category"].str.split(SEP, regex=False))
    per_cat = cats.explode("category").groupby("category")["is_pause_relevant"].agg(["count", "sum", "mean"])
    per_cat.columns = ["posts", "relevant", "share_relevant"]
    per_cat["share_relevant"] = per_cat["share_relevant"].round(2)
    with pd.option_context("display.max_rows", None, "display.width", 200):
        log("TEST REPORT\n" + progress.to_string(index=False) + "\n\nPER CATEGORY\n" + per_cat.to_string())


def phase_export(db):
    log("PHASE 4: exporting")
    os.makedirs(OUT_DIR, exist_ok=True)
    posts = pd.read_sql("SELECT * FROM posts", db)
    edges = pd.read_sql("SELECT * FROM edges", db)
    convs = pd.read_sql("SELECT * FROM conversations", db)
    posts.to_csv(f"{OUT_DIR}/posts.csv", index=False, encoding="utf-8-sig")
    edges.to_csv(f"{OUT_DIR}/edges.csv", index=False, encoding="utf-8-sig")
    convs.to_csv(f"{OUT_DIR}/conversations.csv", index=False, encoding="utf-8-sig")

    search = posts[posts["source"] == "search"]
    thread = posts[posts["source"] == "thread"]
    real = edges[edges["is_self"] == 0]
    sizes = convs.loc[convs["status"] == "done", "reply_links"]
    summary = {
        "finished_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_tag": RUN_TAG,
        "test_run": TEST,
        "time_window": [SINCE, UNTIL],
        "months": [m[0] for m in MONTHS],
        "language": LANG,
        "queries": CATEGORIES,
        "settings": {"max_pages_per_query_per_month": {c: page_cap(c) for c in CATEGORIES},
                     "max_threads": MAX_THREADS, "thread_depth": THREAD_DEPTH,
                     "always_crawl_categories": sorted(TRUSTED_CATEGORIES)},
        "posts_total": len(posts),
        "posts_from_search": len(search),
        "posts_from_conversations": len(thread),
        "search_posts_per_category": counts_of(search["search_category"]),
        "search_posts_per_month": counts_of(search["search_month"]),
        "search_posts_per_query": counts_of(search["matched_queries"]),
        "pause_relevant_posts": {"total": int(posts["is_pause_relevant"].sum()),
                                 "from_search": int(search["is_pause_relevant"].sum()),
                                 "from_conversations": int(thread["is_pause_relevant"].sum())},
        "pause_relevant_search_posts_per_category": counts_of(search.loc[search["is_pause_relevant"] == 1,
                                                                         "search_category"]),
        "filter_input": "post text + link_text (link card title and description)",
        "hf_incident_posts": int(posts["is_hf_incident"].sum()),
        "conversations": {k: int(v) for k, v in convs["status"].value_counts().items()},
        "conversations_crawled": int((convs["status"] == "done").sum()),
        "conversations_kept_by_reason": counts_of(convs["screen_reason"]),
        "reply_links_total": len(edges),
        "self_replies": int(edges["is_self"].sum()) if len(edges) else 0,
        "reply_links_between_users": len(real),
        "users_in_network": int(pd.concat([real["source_did"], real["target_did"]]).nunique()) if len(real) else 0,
        "largest_conversation_share": round(float(sizes.max() / sizes.sum()), 3) if len(sizes) and sizes.sum() else 0,
    }
    with open(f"{OUT_DIR}/run_summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    if TEST:
        test_report(db, posts)
    else:
        log("SUMMARY\n" + json.dumps({k: v for k, v in summary.items() if k != "queries"}, indent=2))
    log(f"Saved to folder {OUT_DIR}/")


def main():
    load_dotenv()
    client = Client()
    login(client)
    db = open_db()
    log(f"Run {RUN_NAME}: database {DB_FILE}, output {OUT_DIR}/" + ("  [TEST RUN]" if TEST else ""))
    try:
        phase_search(client, db)
        if not TEST:
            phase_screen(client, db)
            phase_crawl(client, db)
    except KeyboardInterrupt:
        log("Stopped by you. Progress is saved - run again to continue.")
    finally:
        db.commit()
        phase_export(db)
        db.close()


if __name__ == "__main__":
    main()
