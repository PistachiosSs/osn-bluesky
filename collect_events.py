"""
Event-window collection 2026 (phase 1: data only, no labelling).

Two search streams over 10 windows (7 events, 3 baselines), one day / one hour at a time:
  pause stream : the A-E queries of search_queries.py + new categories F (event-specific) and G (anti-pause
                 signals), one request slice
                 per DAY, every page (no cap). Days that hit the safety limit or an error -> collection_gaps.csv
  AI sample    : 5 general AI queries, 1-HOUR slices, ONE page (100 posts) per query per slice.
                 With sort=latest this is a systematic sample of the last minutes of every hour; the earliest
                 and latest timestamp of each slice are saved in ai_sample_slices.csv.
Then: crawl the full reply tree of every conversation whose first post is pause-relevant and in a window,
flag bots with bot_detection.py (unchanged, pointed at the new database), flag duplicates, and summarise.

Reuses collector.py (safe_call with its rate-limit handling, login, link_text, merge), search_queries.py,
relevance_filter.py and bot_detection.py without changing them.

Output: output_events_2026/ (new database events_2026.db, posts.csv, edges.csv, conversations.csv,
        event_windows.csv, collection_gaps.csv, ai_sample_slices.csv, bots_removed.csv, summary.csv, README.txt)
Run   : python collect_events.py windows   (write event_windows.csv only)
        python collect_events.py pause     (pause stream; resumable)
        python collect_events.py ai        (AI sample; asks for --ai-ok if the estimate is over 3 hours)
        python collect_events.py crawl     (screen conversations + crawl reply trees; resumable)
        python collect_events.py clean     (export, bot detection, duplicates)
        python collect_events.py summary   (summary.csv and the numbers for the README)
Everything is saved after every request: stop at any time and run the same command again to continue.
"""
import logging
import os
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta, timezone

OUT = "output_events_2026"
os.makedirs(OUT, exist_ok=True)
# set up logging BEFORE importing collector, so its basicConfig (and its log file) is not used
logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S",
                    handlers=[logging.FileHandler(f"{OUT}/collect_events.log", encoding="utf-8"),
                              logging.StreamHandler()])
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.info

import pandas as pd                                                       # noqa: E402
from atproto import Client                                                # noqa: E402
from dotenv import load_dotenv                                            # noqa: E402

_FileHandler = logging.FileHandler           # collector.py builds a FileHandler at import (which creates its
logging.FileHandler = lambda *a, **k: _FileHandler(*a, **{**k, "delay": True})   # log file); delay = no file
import collector                                                          # noqa: E402
logging.FileHandler = _FileHandler
from collector import PermanentError, link_text, login, merge, safe_call  # noqa: E402
from relevance_filter import is_hf_incident, is_pause_relevant            # noqa: E402
from search_queries import CATEGORIES                                     # noqa: E402

# ======================= SETTINGS =======================
DB = f"{OUT}/events_2026.db"
LANG = "en"
COLLECT_UNTIL = date(2026, 12, 2)     # last day that can be collected now (E7 is topped up after 6 Dec)
SAFETY_PAGES = 200                    # pause stream has no cap; this only stops endless paging (logged as gap)
AI_MAX_HOURS = 3.0                    # AI sample asks for --ai-ok if the estimate is longer
SEP = " | "

F_QUERIES = [                         # category F "event-specific", run in ALL windows
    "Anthropic pledge",               # unquoted (both words), as tested in step 0
    '"safety pledge"',
    '"responsible scaling policy"',
    '"Pacing the Frontier"',
    "superintelligence ban",          # unquoted; B already has the exact phrase '"superintelligence ban"'
    # extra pass (added after the first run); phrases in quotes, as in search_queries.py
    '"Anthropic pause"', '"global pause"', '"OpenAI pause"', '"training pause"', '"pace the frontier"',
    '"Amodei essay"', '"Sanders AI bill"', '"Anthropic delay"', '"halt AI"',
]
G_QUERIES = [                         # category G "anti-pause signals", run in ALL windows (extra pass)
    "accelerationism", '"e/acc"', '"AI doomers"', '"AI hype"', '"regulation kills innovation"', '"China AI race"',
]
GENERAL = set("ABCDEG")               # found_by_general = 1 if any A-E or G query found the post
PAUSE_QUERIES = {q: cat for cat, qs in CATEGORIES.items() for q in qs} | {q: "F" for q in F_QUERIES} \
    | {q: "G" for q in G_QUERIES}
AI_QUERIES = ["AI", '"artificial intelligence"', "ChatGPT", "OpenAI", "Anthropic"]

WINDOWS = [   # id, kind, day 0, label, first day, last day, breach day (E3 only)
    ("E1", "event", "2026-02-25", "Anthropic drops pause pledge", "2026-02-20", "2026-03-02", ""),
    ("E2", "event", "2026-06-04", "Anthropic calls on labs to pause", "2026-05-30", "2026-06-09", ""),
    # E3 re-anchored to the second event (07-28); 07-16..07-22 = pre_window, Hugging Face breach 07-21 = breach_day
    ("E3", "event", "2026-07-28", "Second event 07-28 (Hugging Face breach 07-21 = breach_day)", "2026-07-16",
     "2026-08-02", "2026-07-21"),
    ("E4", "event", "2026-08-18", "OpenAI two-week training pause", "2026-08-13", "2026-08-23", ""),
    ("E5", "event", "2026-09-12", 'Amodei essay "We Must Pace the Frontier"', "2026-09-07", "2026-09-17", ""),
    ("E6", "event", "2026-09-23", "Superintelligence ban bill introduced", "2026-09-18", "2026-09-28", ""),
    ("E7", "event", "2026-11-30", "Anthropic delays its next model", "2026-11-25", "2026-12-05", ""),
    ("B1", "baseline", "2026-03-28", "baseline", "2026-03-23", "2026-04-02", ""),
    ("B2", "baseline", "2026-05-09", "baseline", "2026-05-04", "2026-05-14", ""),
    ("B3", "baseline", "2026-10-25", "baseline", "2026-10-20", "2026-10-30", ""),
]
PHASES = ["pre_window", "before", "event", "after", "baseline"]
# ========================================================


def d(s):
    return datetime.strptime(s, "%Y-%m-%d").date()


def window_days():
    """{day: (window_id, day_offset, phase, breach_day)} for every window day."""
    out = {}
    for wid, kind, day0, _, first, last, breach in WINDOWS:
        day = d(first)
        while day <= d(last):
            off = (day - d(day0)).days
            if kind == "baseline":
                phase = "baseline"
            else:
                phase = "pre_window" if off < -5 else "before" if off < 0 else "event" if off == 0                     else "after" if off <= 5 else "after_extended"
            out[day] = (wid, off, phase, int(breach == day.isoformat()))
            day += timedelta(days=1)
    return out


DAYS = window_days()
COLLECT_DAYS = sorted(x for x in DAYS if x <= COLLECT_UNTIL)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def open_db():
    db = sqlite3.connect(DB)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS posts (
            uri TEXT PRIMARY KEY, author_did TEXT, author_handle TEXT, created_at TEXT,
            text TEXT, link_text TEXT, langs TEXT, parent_uri TEXT, root_uri TEXT,
            replies INTEGER, likes INTEGER, reposts INTEGER, quotes INTEGER,
            source TEXT, search_category TEXT, matched_queries TEXT, search_day TEXT,
            in_pause_search INTEGER DEFAULT 0, in_ai_sample INTEGER DEFAULT 0, ai_queries TEXT,
            is_pause_relevant INTEGER, is_hf_incident INTEGER);
        CREATE TABLE IF NOT EXISTS edges (
            reply_uri TEXT PRIMARY KEY, source_did TEXT, target_did TEXT,
            root_uri TEXT, created_at TEXT, is_self INTEGER);
        CREATE TABLE IF NOT EXISTS search_progress (
            stream TEXT, query TEXT, slice TEXT, cursor TEXT, pages INTEGER, posts INTEGER,
            done INTEGER, status TEXT, earliest TEXT, latest TEXT, seconds REAL,
            PRIMARY KEY (stream, query, slice));
        CREATE TABLE IF NOT EXISTS conversations (
            root_uri TEXT PRIMARY KEY, root_created_at TEXT, status TEXT, reply_links INTEGER, error TEXT);
    """)
    return db


def save_post(db, post, source, stream="", query="", category="", day=""):
    """Insert a post, or add stream / query / category to the one we already have."""
    row = db.execute("SELECT matched_queries, search_category, search_day, ai_queries, source FROM posts "
                     "WHERE uri = ?", (post.uri,)).fetchone()
    if row:
        if stream == "pause":
            db.execute("UPDATE posts SET source = 'search', in_pause_search = 1, matched_queries = ?, "
                       "search_category = ?, search_day = ? WHERE uri = ?",
                       (merge(row[0], query), merge(row[1], category), row[2] or day, post.uri))
        elif stream == "ai":
            db.execute("UPDATE posts SET source = 'search', in_ai_sample = 1, ai_queries = ?, search_day = ? "
                       "WHERE uri = ?", (merge(row[3], query), row[2] or day, post.uri))
        return
    r = post.record
    reply = getattr(r, "reply", None)
    text = getattr(r, "text", "") or ""
    link = link_text(r)
    db.execute(
        "INSERT INTO posts (uri, author_did, author_handle, created_at, text, link_text, langs, parent_uri, "
        "root_uri, replies, likes, reposts, quotes, source, search_category, matched_queries, search_day, "
        "in_pause_search, in_ai_sample, ai_queries, is_pause_relevant, is_hf_incident) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (post.uri, post.author.did, post.author.handle, getattr(r, "created_at", ""), text, link,
         ",".join(getattr(r, "langs", None) or []), reply.parent.uri if reply else "",
         reply.root.uri if reply else post.uri, post.reply_count or 0, post.like_count or 0,
         post.repost_count or 0, post.quote_count or 0, source,
         category if stream == "pause" else "", query if stream == "pause" else "", day,
         int(stream == "pause"), int(stream == "ai"), query if stream == "ai" else "",
         int(is_pause_relevant(text, link)), int(is_hf_incident(text, link))))


def search_slice(client, db, stream, query, category, since, until, max_pages, day):
    """Search one query in one time slice; saved after every page. Returns (pages, posts, status)."""
    key = (stream, query, iso(since))
    row = db.execute("SELECT cursor, pages, posts, done, status, earliest, latest, seconds FROM search_progress "
                     "WHERE stream = ? AND query = ? AND slice = ?", key).fetchone()
    cursor, pages, found, done, status, early, late, secs = row if row else (None, 0, 0, 0, "", None, None, 0.0)
    if done:
        return pages, found, status, 0
    requests = 0
    while pages < max_pages:
        params = {"q": query, "lang": LANG, "since": iso(since), "until": iso(until), "limit": 100,
                  "sort": "latest"}
        if cursor:
            params["cursor"] = cursor
        t0 = time.time()
        try:
            res = safe_call(client, client.app.bsky.feed.search_posts, params, f"{stream} {query} {iso(since)}")
        except (PermanentError, RuntimeError) as error:
            status = f"error: {str(error)[:120]}"
            break
        secs += time.time() - t0
        requests += 1
        pages += 1
        for post in res.posts:
            save_post(db, post, "search", stream, query, category, day)
            t = getattr(post.record, "created_at", "") or ""
            early = min(early, t) if early else t
            late = max(late, t) if late else t
        found += len(res.posts)
        cursor = res.cursor
        finished = not cursor or not res.posts
        if finished:
            status = "complete"
        elif pages >= max_pages:
            status = "one page (by design)" if stream == "ai" else "safety page limit reached"
        db.execute("INSERT OR REPLACE INTO search_progress VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                   (*key, cursor, pages, found, int(finished or pages >= max_pages), status, early, late, secs))
        db.commit()
        if finished:
            break
    if status.startswith("error"):
        db.execute("INSERT OR REPLACE INTO search_progress VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                   (*key, cursor, pages, found, 1, status, early, late, secs))
        db.commit()
    return pages, found, status, requests


def connect():
    load_dotenv(os.path.join(os.getcwd(), ".env"))
    client = Client()
    login(client)
    return client


def stage_pause(client, db):
    total_q = len(PAUSE_QUERIES)
    log(f"PAUSE STREAM: {total_q} queries (A-E + F + G) x {len(COLLECT_DAYS)} days, all pages")
    t_start, reqs = time.time(), 0
    for i, day in enumerate(COLLECT_DAYS, 1):
        since = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
        n_day = 0
        for query, cat in PAUSE_QUERIES.items():
            _, found, status, r = search_slice(client, db, "pause", query, cat, since, since + timedelta(days=1),
                                               SAFETY_PAGES, day.isoformat())
            reqs += r
            n_day += found
            if status != "complete":
                log(f"  {day} {query}: {status}")
        rate = (time.time() - t_start) / reqs if reqs else 0
        log(f"  {day} ({DAYS[day][0]} {DAYS[day][1]:+d}) done: {n_day} hits | day {i}/{len(COLLECT_DAYS)} | "
            f"{reqs} requests this run, {rate:.2f}s per request")


def seconds_per_request(db):
    row = db.execute("SELECT SUM(seconds), SUM(pages) FROM search_progress WHERE stream = 'pause' AND pages > 0") \
        .fetchone()
    return (row[0] / row[1]) if row and row[1] else 0.8


def stage_ai(client, db):
    slices = [datetime(day.year, day.month, day.day, h, tzinfo=timezone.utc) for day in COLLECT_DAYS for h in range(24)]
    todo = len(slices) * len(AI_QUERIES) - db.execute(
        "SELECT COUNT(*) FROM search_progress WHERE stream = 'ai' AND done = 1").fetchone()[0]
    spr = seconds_per_request(db) * 1.1      # measured time already includes collector.PAUSE; +10% for saving
    hours = todo * spr / 3600
    log(f"AI SAMPLE: {len(AI_QUERIES)} queries x {len(slices)} one-hour slices = {todo} requests to go, "
        f"~{spr:.2f}s each -> ~{hours:.1f} h")
    if hours > AI_MAX_HOURS and "--ai-ok" not in sys.argv:
        log(f"  estimate is over {AI_MAX_HOURS} h - not started. Run again with --ai-ok to go ahead.")
        return
    for i, since in enumerate(slices, 1):
        for query in AI_QUERIES:
            search_slice(client, db, "ai", query, "", since, since + timedelta(hours=1), 1, since.date().isoformat())
        if i % 24 == 0:
            log(f"  {since.date()} done ({i // 24}/{len(COLLECT_DAYS)} days)")


def day_of(ts):
    try:
        return pd.Timestamp(ts).tz_convert("UTC").date() if pd.Timestamp(ts).tzinfo else pd.Timestamp(ts).date()
    except (ValueError, TypeError):
        return None


def stage_crawl(client, db):
    """Conversations whose FIRST post is pause-relevant and falls in a window (by its own date)."""
    log("CRAWL: screening conversations")
    roots = {r[0] for r in db.execute("SELECT root_uri FROM posts WHERE in_pause_search = 1 OR in_ai_sample = 1")}
    have = {r[0] for r in db.execute("SELECT root_uri FROM conversations")}
    todo = sorted(roots - have)
    known = {r[0]: r[1:] for r in db.execute("SELECT uri, created_at, text, link_text FROM posts")}
    missing = [u for u in todo if u not in known]
    for i in range(0, len(missing), 25):
        try:
            res = safe_call(client, client.app.bsky.feed.get_posts, {"uris": missing[i:i + 25]}, "get root posts")
            for p in res.posts:
                known[p.uri] = (getattr(p.record, "created_at", ""), getattr(p.record, "text", "") or "",
                                link_text(p.record))
        except (PermanentError, RuntimeError) as error:
            log(f"  could not fetch {len(missing[i:i + 25])} root posts ({error})")
    for uri in todo:
        if uri not in known:
            status, created = "root missing", ""
        else:
            created, text, link = known[uri]
            day = day_of(created)
            if not is_pause_relevant(text, link):
                status = "root not relevant"
            elif day not in DAYS or day > COLLECT_UNTIL:
                status = "root outside windows"
            else:
                status = "pending"
        db.execute("INSERT OR IGNORE INTO conversations (root_uri, root_created_at, status) VALUES (?,?,?)",
                   (uri, created, status))
    db.commit()
    counts = dict(db.execute("SELECT status, COUNT(*) FROM conversations GROUP BY status").fetchall())
    log(f"  conversations: {counts}")

    pending = [r[0] for r in db.execute("SELECT root_uri FROM conversations WHERE status = 'pending'")]
    log(f"CRAWL: {len(pending)} reply trees to fetch")
    for i, root in enumerate(pending, 1):
        try:
            res = safe_call(client, client.app.bsky.feed.get_post_thread, {"uri": root, "depth": 100}, "thread")
            links, stack = 0, [res.thread]
            while stack:
                node = stack.pop()
                if not hasattr(node, "post"):
                    continue
                save_post(db, node.post, "thread")
                for child in (getattr(node, "replies", None) or []):
                    if not hasattr(child, "post"):
                        continue
                    src, tgt = child.post.author.did, node.post.author.did
                    db.execute("INSERT OR IGNORE INTO edges VALUES (?,?,?,?,?,?)",
                               (child.post.uri, src, tgt, root, getattr(child.post.record, "created_at", ""),
                                int(src == tgt)))
                    links += 1
                    stack.append(child)
            db.execute("UPDATE conversations SET status = 'done', reply_links = ? WHERE root_uri = ?", (links, root))
        except (PermanentError, RuntimeError) as error:
            db.execute("UPDATE conversations SET status = 'failed', error = ? WHERE root_uri = ?",
                       (str(error)[:200], root))
        db.commit()
        if i % 50 == 0 or i == len(pending):
            log(f"  {i}/{len(pending)} conversations crawled")


def cats(value):
    """'A | F' -> {'A', 'F'}"""
    return {c.strip() for c in str(value).split("|") if c.strip()}


def place(day):
    """Window fields for a day, or blanks when the day is outside every window."""
    return DAYS.get(day, ("", None, "", 0))


def stage_clean(db):
    """Export with window fields, run bot_detection.py on the new data, flag duplicates, write the gap list."""
    p = pd.read_sql("SELECT * FROM posts", db)
    own_day = p["created_at"].map(day_of)
    found_day = p["search_day"].map(lambda s: d(s) if s else None)
    # search posts are placed by the day slice they were found in (= their date in the search index);
    # replies by their own date
    p["day"] = [f if f is not None else o for f, o in zip(found_day, own_day)]
    p[["window_id", "day_offset", "phase", "breach_day"]] = pd.DataFrame(
        [place(x) for x in p["day"]], index=p.index)
    p["day_offset"] = pd.to_numeric(p["day_offset"]).astype("Int64")         # 8, not 8.0
    p["breach_day"] = pd.to_numeric(p["breach_day"]).astype("Int64")
    p["stream"] = [("both" if a and b else "pause_search" if a else "ai_sample" if b else "reply")
                   for a, b in zip(p["in_pause_search"], p["in_ai_sample"])]
    p = p.rename(columns={"search_category": "query_category"})
    p["found_by_general"] = p["query_category"].fillna("").map(lambda c: int(bool(cats(c) & GENERAL)))
    conv = pd.read_sql("SELECT * FROM conversations", db)
    conv["root_day"] = conv["root_created_at"].map(day_of)
    conv[["conv_window_id", "conv_day_offset", "conv_phase", "conv_breach_day"]] = pd.DataFrame(
        [place(x) for x in conv["root_day"]], index=conv.index)
    for c in ["conv_day_offset", "conv_breach_day"]:
        conv[c] = pd.to_numeric(conv[c]).astype("Int64")
    done = conv[conv["status"] == "done"].set_index("root_uri")
    p["conv_window_id"] = p["root_uri"].map(done["conv_window_id"]).fillna("")
    p["conv_phase"] = p["root_uri"].map(done["conv_phase"]).fillna("")
    p.drop(columns=["day"]).to_csv(f"{OUT}/posts.csv", index=False, encoding="utf-8-sig")
    conv.drop(columns=["root_day"]).to_csv(f"{OUT}/conversations.csv", index=False, encoding="utf-8-sig")
    pd.read_sql("SELECT * FROM edges", db).to_csv(f"{OUT}/edges.csv", index=False, encoding="utf-8-sig")
    db.commit()

    # bot_detection.py, unchanged, pointed at the new database and folder
    src = open("bot_detection.py", encoding="utf-8").read()
    old_db, old_data = 'DB = "bluesky_pause_2026-06-01_2026-11-01.db"', 'DATA = "output_pause_2026-06-01_2026-11-01"'
    assert old_db in src and old_data in src, "bot_detection.py settings changed - update collect_events.py"
    src = src.replace(old_db, f'DB = "{DB}"').replace(old_data, f'DATA = "{OUT}"')
    argv, sys.argv = sys.argv, ["bot_detection.py"]                     # never a dry run here
    log("BOT DETECTION (bot_detection.py on the new data):")
    exec(compile(src, "bot_detection.py", "exec"), {"__name__": "bot_detection_events"})
    sys.argv = argv

    # duplicates: same author + same text (after lower-case and spaces), keep the earliest
    p = pd.read_csv(f"{OUT}/posts.csv", dtype=str, keep_default_na=False)
    norm = p["text"].str.lower().str.split().str.join(" ")
    key = p["author_did"] + "\t" + norm
    order = p.assign(k=key, ok=norm.str.len() >= 20).sort_values("created_at")
    dup = order["ok"] & order.duplicated("k") & (order["is_bot_like"] != "1")
    p["is_duplicate"] = dup.reindex(p.index).astype(int)
    p.to_csv(f"{OUT}/posts.csv", index=False, encoding="utf-8-sig")
    log(f"DUPLICATES: {int(p['is_duplicate'].sum())} posts flagged (same author, same text; earliest kept)")

    # removed per window
    rows = []
    for wid, *_ in WINDOWS:
        w = p[p["window_id"] == wid]
        b = w[w["is_bot_like"] == "1"]
        rows.append({"window_id": wid, "bot_posts_removed": len(b), "bot_accounts": b["author_handle"].nunique(),
                     "duplicates_removed": int(w["is_duplicate"].sum())})
    pd.DataFrame(rows).to_csv(f"{OUT}/bots_removed.csv", index=False, encoding="utf-8-sig")

    # gaps: searches that did not finish, plus days not (fully) collectable yet
    sp = pd.read_sql("SELECT * FROM search_progress", db)
    gaps = sp[~sp["status"].isin(["complete", "one page (by design)"])].copy()
    gaps["day"] = gaps["slice"].str[:10]
    gaps["window_id"] = gaps["day"].map(lambda s: place(d(s))[0])
    gaps = gaps[["window_id", "day", "stream", "query", "slice", "pages", "posts", "status"]]
    extra = []
    for day, (wid, off, _, _) in sorted(DAYS.items()):
        if day > COLLECT_UNTIL:
            extra.append({"window_id": wid, "day": day.isoformat(), "stream": "all", "query": "all",
                          "status": "not collected yet (future day) - top up after 6 December"})
        elif day == COLLECT_UNTIL:
            extra.append({"window_id": wid, "day": day.isoformat(), "stream": "all", "query": "all",
                          "status": "partial day (collected while the day was still running) - top up"})
    gaps = pd.concat([gaps, pd.DataFrame(extra)], ignore_index=True)
    gaps.to_csv(f"{OUT}/collection_gaps.csv", index=False, encoding="utf-8-sig")

    ai = sp[sp["stream"] == "ai"].copy()
    ai["minutes_covered"] = (pd.to_datetime(ai["latest"], utc=True, format="ISO8601", errors="coerce")
                             - pd.to_datetime(ai["earliest"], utc=True, format="ISO8601", errors="coerce")) \
        .dt.total_seconds().div(60).round(1)
    ai[["query", "slice", "posts", "earliest", "latest", "minutes_covered", "status"]] \
        .to_csv(f"{OUT}/ai_sample_slices.csv", index=False, encoding="utf-8-sig")
    log(f"Saved posts.csv, edges.csv, conversations.csv, bot_accounts.csv, bots_removed.csv, "
        f"collection_gaps.csv ({len(gaps)} rows), ai_sample_slices.csv ({len(ai)} slices)")


def stage_summary(db):
    p = pd.read_csv(f"{OUT}/posts.csv", dtype=str, keep_default_na=False)
    for c in ["in_pause_search", "in_ai_sample", "is_pause_relevant", "is_bot_like", "is_duplicate",
              "found_by_general"]:
        p[c] = pd.to_numeric(p[c], errors="coerce").fillna(0).astype(int)
    clean = p[(p["is_bot_like"] == 0) & (p["is_duplicate"] == 0)]
    bad = set(p.loc[(p["is_bot_like"] == 1) | (p["is_duplicate"] == 1), "uri"])
    conv = pd.read_csv(f"{OUT}/conversations.csv", dtype=str, keep_default_na=False)
    conv = conv[(conv["status"] == "done") & ~conv["root_uri"].isin(bad)]     # roots by bots / duplicates out
    edges = pd.read_csv(f"{OUT}/edges.csv", dtype=str, keep_default_na=False)
    parent_of = dict(zip(p["uri"], p["parent_uri"]))
    edges = edges[(edges["is_self"] == "0") & ~edges["reply_uri"].isin(bad)
                  & ~edges["reply_uri"].map(parent_of).isin(bad)]
    rows = []
    for wid, kind, *_ in WINDOWS:
        phases = ["baseline"] if kind == "baseline" else \
            (["pre_window"] if wid == "E3" else []) + ["before", "event", "after"]
        for ph in phases:
            w = clean[(clean["window_id"] == wid) & (clean["phase"] == ph)]
            ai, ps = w[w["in_ai_sample"] == 1], w[w["in_pause_search"] == 1]
            rel = ps[ps["is_pause_relevant"] == 1]
            gen = ps["found_by_general"] == 1
            only_f = ps["query_category"].map(lambda c: cats(c) == {"F"})
            cv = conv[(conv["conv_window_id"] == wid) & (conv["conv_phase"] == ph)]
            days = sum(1 for x, v in DAYS.items() if v[0] == wid and v[2] == ph and x <= COLLECT_UNTIL)
            rows.append({
                "window_id": wid, "phase": ph, "days_collected": days,
                "ai_sample_posts": len(ai), "ai_sample_pause_relevant": int(ai["is_pause_relevant"].sum()),
                "ai_share": round(ai["is_pause_relevant"].mean(), 4) if len(ai) else 0,
                "pause_stream_posts": len(ps), "pause_relevant_posts": len(rel),
                "unique_authors": rel["author_did"].nunique(),
                "conversations": len(cv), "replies": int(edges["root_uri"].isin(set(cv["root_uri"])).sum()),
                "bot_posts_removed": int(((p["window_id"] == wid) & (p["phase"] == ph) & (p["is_bot_like"] == 1)).sum()),
                "posts_found_by_general": int(gen.sum()), "posts_only_by_F": int(only_f.sum()),
                "relevant_found_by_general": int((gen & (ps["is_pause_relevant"] == 1)).sum()),
                "relevant_only_by_F": int((only_f & (ps["is_pause_relevant"] == 1)).sum()),
            })
    s = pd.DataFrame(rows)
    s.to_csv(f"{OUT}/summary.csv", index=False, encoding="utf-8-sig")
    print(s.to_string(index=False))

    # categories F and G: what did they add?
    ps = clean[clean["in_pause_search"] == 1]
    sets = ps["query_category"].map(cats)
    for cat in ["F", "G"]:
        rows = []
        for wid, *_ in WINDOWS:
            in_w = ps["window_id"] == wid
            has, only = in_w & sets.map(lambda c: cat in c), in_w & (sets.map(lambda c: c == {cat}))
            rows.append({"window_id": wid, f"posts_found_by_{cat}": int(has.sum()),
                         f"posts_only_found_by_{cat}": int(only.sum()),
                         f"only_{cat}_pause_relevant": int(ps.loc[only, "is_pause_relevant"].sum()),
                         f"all_{cat}_pause_relevant": int(ps.loc[has, "is_pause_relevant"].sum())})
        t = pd.DataFrame(rows)
        t.to_csv(f"{OUT}/category_{cat}_added.csv", index=False, encoding="utf-8-sig")
        print("\n" + t.to_string(index=False))
    # per query, all windows (clean pause-stream posts)
    mq = ps["matched_queries"].fillna("").map(lambda m: {x.strip() for x in m.split(" | ")})
    rows = []
    for q in F_QUERIES + G_QUERIES:
        hit = mq.map(lambda s: q in s)
        e1 = hit & (ps["window_id"] == "E1")
        rows.append({"query": q, "category": PAUSE_QUERIES[q], "posts": int(hit.sum()),
                     "pause_relevant": int(ps.loc[hit, "is_pause_relevant"].sum()),
                     "only_this_category": int((hit & sets.map(lambda c: c == {PAUSE_QUERIES[q]})).sum()),
                     "E1_posts": int(e1.sum()), "E1_pause_relevant": int(ps.loc[e1, "is_pause_relevant"].sum())})
    t = pd.DataFrame(rows)
    t.to_csv(f"{OUT}/queries_F_G.csv", index=False, encoding="utf-8-sig")
    print("\n" + t.to_string(index=False))


if __name__ == "__main__":
    stage = sys.argv[1] if len(sys.argv) > 1 else ""
    db = open_db()
    pd.DataFrame([dict(zip(["window_id", "kind", "day0", "label", "first_day", "last_day", "breach_day"], w))
                  for w in WINDOWS]).to_csv(f"{OUT}/event_windows.csv", index=False, encoding="utf-8-sig")
    if stage in ("pause", "ai", "crawl"):
        client = connect()
        try:
            {"pause": stage_pause, "ai": stage_ai, "crawl": stage_crawl}[stage](client, db)
        except KeyboardInterrupt:
            log("Stopped. Progress is saved - run the same command again to continue.")
        finally:
            db.commit()
    elif stage == "clean":
        stage_clean(db)
    elif stage == "summary":
        stage_summary(db)
    elif stage not in ("windows",):
        print(__doc__)
