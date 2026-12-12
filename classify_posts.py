"""
Label posts with an LLM (Anthropic API), following a codebook: relevance, stance, argument, confidence.

Input : <DATA>/posts.csv (the "pause" run), a codebook file (Markdown), ANTHROPIC_API_KEY in .env
        (BSKY_HANDLE / BSKY_APP_PASSWORD are used to fetch parent posts that are not in our data)
Output: llm_labels.db  cache of every answer (resumable: a post already labelled with the same model
                       and codebook is never sent again; errors are retried on the next run)
        <OUT>/llm_<set>_<model>_<codebook>.csv   the labels of this run
Run   : python classify_posts.py --test1          Test 1: the 110 round-2 posts with Haiku, then Sonnet,
                                                  compared with coding/round2/human_labels.csv
        python classify_posts.py --set round2 --model claude-sonnet-5-5 --compare coding/round2/human_labels.csv
        python classify_posts.py --set round3 --codebook codebook_v3_2.md
        python classify_posts.py --estimate       cost / time of the full sets, no API calls
        python classify_posts.py --set relevant --full-run [--batch-api]    all pause-relevant posts
        python classify_posts.py --set crawled  --full-run [--batch-api]    all posts in crawled conversations
Options: --model, --limit N (first N posts only), --dry-run (show the prompt, no API calls),
         --batch-api (Message Batches API: half price, results within 24 h; run the same command again
         to collect the results if it was stopped)

The full sets need --full-run on purpose: sending post text to the API must first be cleared
with our professor. Never commit llm_labels.db or the CSV files (they contain other people's posts).
"""
import argparse
import hashlib
import json
import os
import random
import re
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import pandas as pd
from dotenv import load_dotenv

# ======================= SETTINGS =======================
MODEL = "claude-haiku-5-5"     # one of MODELS below; change with --model
TEST1_MODELS = ["claude-haiku-5-5", "claude-sonnet-5-5"]   # Opus only when we decide to
CODEBOOK = "codebook_v3_1.md"
EFFORT = "low"                 # classification: low effort is usually enough
MAX_TOKENS = 4000              # room for thinking + the short JSON answer
BATCH_SIZE = 20                # posts per batch (direct calls); the cache is saved after every batch
WORKERS = 4                    # parallel requests inside a batch
MAX_RETRIES = 6                # our own retries on rate limits / overload (on top of the SDK's)
BATCH_API_CHUNK = 10_000       # posts per Message Batch (limit: 100,000 requests / 256 MB)
BATCH_API_POLL = 60            # seconds between status checks of a Message Batch
# $ per million tokens (Anthropic pricing table, Nov 2026): input, output, cache read.
# Cache writes cost 1.25x input; the Batch API costs half of everything.
MODELS = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
}
DATA = "output_pause_2026-06-01_2026-11-01"
DB = "bluesky_pause_2026-06-01_2026-11-01.db"   # to find posts in crawled conversations
CACHE = "llm_labels.db"
HUMAN_LABELS = "coding/round2/human_labels.csv"
SET_FILES = {"round2": "coding/round2/round2_key.csv", "round3": "coding/round3/round3_key.csv"}
OUT = {"round2": "coding/round2", "round3": "coding/round3"}   # other sets: DATA
FULL_SETS = {"relevant", "crawled"}
# ========================================================
STANCES = ["pro-pause", "anti-pause", "mixed", "unclear"]
NA = "n/a"
FINISHED = ("ok", "refused")   # never sent again; "error" is retried on the next run

INSTRUCTIONS = """You label Bluesky posts for a university research project on the AI pause debate.
Follow the codebook below exactly. Code only what the post itself says.

Each request contains one post:
- text: the post itself (this is what you code)
- link_text: title and description of a link the post shares (read it together with the text)
- parent_text: the post this one replies to (context only, never code it)

Answer with JSON only:
- relevance: "yes" or "no"
- stance: one of the stance codes if relevance is "yes", otherwise "n/a"
- argument: one argument code if relevance is "yes", otherwise "n/a"
- confidence: how sure you are about your coding of this post ("high", "medium" or "low")

CODEBOOK
"""


def argument_codes(codebook_text):
    """A0, A1, ... (and 'none' if the codebook has it), read from the codebook itself."""
    codes = sorted(set(re.findall(r"\bA\d\b", codebook_text)), key=lambda c: int(c[1:]))
    if re.search(r"^\|\s*none\s*\|", codebook_text, re.MULTILINE) or re.search(r"^-?\s*none\s{2}", codebook_text, re.MULTILINE):
        codes.append("none")
    return codes


def schema(arguments):
    return {
        "type": "object",
        "properties": {
            "relevance": {"type": "string", "enum": ["yes", "no"]},
            "stance": {"type": "string", "enum": STANCES + [NA]},
            "argument": {"type": "string", "enum": arguments + [NA]},
            "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        },
        "required": ["relevance", "stance", "argument", "confidence"],
        "additionalProperties": False,
    }


def post_message(row):
    return (f"<post>\n<parent_text>{row['parent_text']}</parent_text>\n"
            f"<link_text>{row['link_text']}</link_text>\n<text>{row['text']}</text>\n</post>")


class Prompt:
    """Everything that is the same for every post: model, system prompt (codebook), JSON schema."""
    def __init__(self, model, codebook_path):
        if model not in MODELS:
            raise SystemExit(f"unknown model {model}; choose one of {list(MODELS)}")
        self.model, self.codebook = model, codebook_path
        text = open(codebook_path, encoding="utf-8").read()
        self.sha = hashlib.sha256(text.encode()).hexdigest()[:12]
        self.arguments = argument_codes(text)
        self.system = [{"type": "text", "text": INSTRUCTIONS + text, "cache_control": {"type": "ephemeral"}}]
        self.fmt = {"type": "json_schema", "schema": schema(self.arguments)}

    def params(self, row):
        return dict(model=self.model, max_tokens=MAX_TOKENS, system=self.system,
                    messages=[{"role": "user", "content": post_message(row)}],
                    output_config={"effort": EFFORT, "format": self.fmt})


# ---------- posts ----------
def load_posts(set_name):
    posts = pd.read_csv(f"{DATA}/posts.csv", dtype=str, keep_default_na=False)
    if set_name in SET_FILES:
        key = pd.read_csv(SET_FILES[set_name], dtype=str)
        chosen = posts.set_index("uri").loc[key["uri"]].reset_index()
        chosen.insert(0, "post_id", key["post_id"].values)
        chosen["sample_set"] = key["set"].values
    elif set_name == "relevant":
        chosen = posts[posts["is_pause_relevant"] == "1"].copy()
    elif set_name == "crawled":
        with sqlite3.connect(DB) as db:
            roots = {r[0] for r in db.execute("SELECT root_uri FROM conversations WHERE status = 'done'")}
        chosen = posts[posts["root_uri"].isin(roots)].copy()
    else:
        raise SystemExit(f"unknown set {set_name}")
    known = posts.set_index("uri")["text"].to_dict()
    return chosen.reset_index(drop=True), known


def add_parent_text(chosen, known, cache, fetch=True):
    """parent_text from our data, else from the cache, else fetched from Bluesky (and cached)."""
    cached = dict(cache.execute("SELECT uri, text FROM parents").fetchall())
    need = sorted({u for u in chosen["parent_uri"] if u and u not in known and u not in cached})
    if need and fetch:
        from atproto import Client
        load_dotenv()
        client = Client()
        client.login(os.getenv("BSKY_HANDLE"), os.getenv("BSKY_APP_PASSWORD"))
        for i in range(0, len(need), 25):
            res = client.app.bsky.feed.get_posts(params={"uris": need[i:i + 25]})
            found = {p.uri: getattr(p.record, "text", "") or "" for p in res.posts}
            cache.executemany("INSERT OR REPLACE INTO parents VALUES (?, ?)",
                              [(u, found.get(u, "[parent deleted]")) for u in need[i:i + 25]])
        cache.commit()
        cached = dict(cache.execute("SELECT uri, text FROM parents").fetchall())
    chosen["parent_text"] = [known.get(u, cached.get(u, "")) if u else "" for u in chosen["parent_uri"]]
    return chosen


# ---------- cache ----------
LABEL_COLUMNS = ["uri", "model", "codebook", "codebook_sha", "relevance", "stance", "argument", "confidence",
                 "served_by", "status", "error", "input_tokens", "output_tokens", "cache_read_tokens",
                 "created_at", "cache_write_tokens", "via"]


def open_cache():
    cache = sqlite3.connect(CACHE, check_same_thread=False)
    cache.executescript("""
        CREATE TABLE IF NOT EXISTS labels (
            uri TEXT, model TEXT, codebook TEXT, codebook_sha TEXT, relevance TEXT, stance TEXT,
            argument TEXT, confidence TEXT, served_by TEXT, status TEXT, error TEXT,
            input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER, created_at TEXT,
            PRIMARY KEY (uri, model, codebook_sha));
        CREATE TABLE IF NOT EXISTS parents (uri TEXT PRIMARY KEY, text TEXT);
        CREATE TABLE IF NOT EXISTS batches (batch_id TEXT PRIMARY KEY, model TEXT, codebook TEXT,
            codebook_sha TEXT, status TEXT, created_at TEXT);
        CREATE TABLE IF NOT EXISTS batch_items (batch_id TEXT, custom_id TEXT, uri TEXT,
            PRIMARY KEY (batch_id, custom_id));""")
    existing = [r[1] for r in cache.execute("PRAGMA table_info(labels)")]
    for col, kind in [("cache_write_tokens", "INTEGER"), ("via", "TEXT")]:
        if col not in existing:
            cache.execute(f"ALTER TABLE labels ADD COLUMN {col} {kind}")
    return cache


def save_labels(cache, prompt, uris, results, via):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = []
    for uri, r in zip(uris, results):
        rows.append((uri, prompt.model, prompt.codebook, prompt.sha, r.get("relevance", ""), r.get("stance", ""),
                     r.get("argument", ""), r.get("confidence", ""), r.get("served_by", ""), r["status"],
                     r.get("error", ""), r.get("input_tokens", 0), r.get("output_tokens", 0),
                     r.get("cache_read_tokens", 0), now, r.get("cache_write_tokens", 0), via))
    cache.executemany(f"INSERT OR REPLACE INTO labels ({', '.join(LABEL_COLUMNS)}) "
                      f"VALUES ({', '.join('?' * len(LABEL_COLUMNS))})", rows)
    cache.commit()


# ---------- API ----------
def parse_response(resp):
    """Message -> dict with labels, or status 'refused' / 'error'."""
    usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens,
             "cache_read_tokens": getattr(resp.usage, "cache_read_input_tokens", 0) or 0,
             "cache_write_tokens": getattr(resp.usage, "cache_creation_input_tokens", 0) or 0,
             "served_by": resp.model}
    if resp.stop_reason == "refusal":
        details = getattr(resp, "stop_details", None)
        return {**usage, "status": "refused", "error": str(getattr(details, "category", "") or "")[:200]}
    if resp.stop_reason == "max_tokens":
        return {**usage, "status": "error", "error": "max_tokens reached"}
    try:
        data = json.loads(next(b.text for b in resp.content if b.type == "text"))
    except (StopIteration, json.JSONDecodeError) as e:
        return {**usage, "status": "error", "error": f"bad JSON: {e}"}
    if data["relevance"] == "no":
        data["stance"] = data["argument"] = ""
    else:
        data = {k: ("" if v == NA else v) for k, v in data.items()}
    return {**usage, **data, "status": "ok", "error": ""}


def classify_one(client, prompt, row):
    """One post, one direct API call. Retries rate limits, overload and connection errors."""
    import anthropic
    for attempt in range(MAX_RETRIES):
        try:
            return parse_response(client.messages.create(**prompt.params(row)))
        except anthropic.RateLimitError as e:
            wait = float(e.response.headers.get("retry-after", 0) or 0) or min(60, 2 ** attempt + random.random())
        except anthropic.APIStatusError as e:
            if e.status_code < 500:
                return {"status": "error", "error": f"HTTP {e.status_code}: {str(e.message)[:200]}"}
            wait = min(60, 2 ** attempt + random.random())
        except anthropic.APIConnectionError:
            wait = min(60, 2 ** attempt + random.random())
        time.sleep(wait)
    return {"status": "error", "error": "gave up after retries"}


def get_client():
    import anthropic
    load_dotenv()
    if not os.getenv("ANTHROPIC_API_KEY"):
        raise SystemExit("ANTHROPIC_API_KEY is missing in .env")
    return anthropic.Anthropic(max_retries=2)


def run_direct(client, cache, prompt, todo):
    started, n_done = time.time(), 0
    for start in range(0, len(todo), BATCH_SIZE):
        batch = todo.iloc[start:start + BATCH_SIZE]
        with ThreadPoolExecutor(WORKERS) as pool:
            results = list(pool.map(lambda r: classify_one(client, prompt, r), [r for _, r in batch.iterrows()]))
        save_labels(cache, prompt, batch["uri"], results, "api")
        n_done += len(batch)
        bad = [r for r in results if r["status"] == "error"]
        print(f"  {n_done}/{len(todo)} labelled ({len(bad)} errors, "
              f"{sum(r['status'] == 'refused' for r in results)} refused in this batch), {time.time() - started:.0f}s")
        if start == 0 and len(bad) == len(results) and bad[0]["error"].startswith("HTTP 4"):
            raise SystemExit(f"Every request of the first batch failed: {bad[0]['error']}")


def run_batch_api(client, cache, prompt, todo):
    """Message Batches API: half price. Submits new batches, then waits for and collects all open ones."""
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for start in range(0, len(todo), BATCH_API_CHUNK):
        chunk = todo.iloc[start:start + BATCH_API_CHUNK]
        ids = {"p" + hashlib.sha1(u.encode()).hexdigest()[:30]: u for u in chunk["uri"]}
        requests = [Request(custom_id=cid, params=MessageCreateParamsNonStreaming(**prompt.params(row)))
                    for cid, (_, row) in zip(ids, chunk.iterrows())]
        batch = client.messages.batches.create(requests=requests)
        cache.execute("INSERT INTO batches VALUES (?,?,?,?,?,?)",
                      (batch.id, prompt.model, prompt.codebook, prompt.sha, "submitted", now))
        cache.executemany("INSERT INTO batch_items VALUES (?,?,?)", [(batch.id, c, u) for c, u in ids.items()])
        cache.commit()
        print(f"  submitted batch {batch.id} with {len(requests)} posts")
    open_batches = [r[0] for r in cache.execute(
        "SELECT batch_id FROM batches WHERE model = ? AND codebook_sha = ? AND status = 'submitted'",
        (prompt.model, prompt.sha))]
    for batch_id in open_batches:
        while True:
            b = client.messages.batches.retrieve(batch_id)
            if b.processing_status == "ended":
                break
            print(f"  {batch_id}: {b.request_counts.processing} still processing, "
                  f"{b.request_counts.succeeded} done (checking again in {BATCH_API_POLL}s; Ctrl+C is safe, "
                  f"run the same command later to collect)")
            time.sleep(BATCH_API_POLL)
        uri_of = dict(cache.execute("SELECT custom_id, uri FROM batch_items WHERE batch_id = ?", (batch_id,)))
        uris, results = [], []
        for res in client.messages.batches.results(batch_id):
            kind = res.result.type
            if kind == "succeeded":
                results.append(parse_response(res.result.message))
            elif kind == "errored":
                results.append({"status": "error", "error": f"batch: {res.result.error.type}"[:200]})
            else:
                results.append({"status": "error", "error": f"batch: {kind}"})
            uris.append(uri_of[res.custom_id])
        save_labels(cache, prompt, uris, results, "batch")
        cache.execute("UPDATE batches SET status = 'collected' WHERE batch_id = ?", (batch_id,))
        cache.commit()
        print(f"  collected {batch_id}: {pd.Series([r['status'] for r in results]).value_counts().to_dict()}")


def run(chosen, prompt, limit=None, dry_run=False, batch_api=False):
    cache = open_cache()
    done = {r[0] for r in cache.execute(
        f"SELECT uri FROM labels WHERE model = ? AND codebook_sha = ? AND status IN {FINISHED}",
        (prompt.model, prompt.sha))}
    waiting = {r[0] for r in cache.execute(
        "SELECT i.uri FROM batch_items i JOIN batches b USING (batch_id) "
        "WHERE b.model = ? AND b.codebook_sha = ? AND b.status = 'submitted'", (prompt.model, prompt.sha))}
    todo = chosen[~chosen["uri"].isin(done | waiting)]
    if limit:
        todo = todo.head(limit)
    print(f"\nModel {prompt.model}, codebook {prompt.codebook} ({prompt.sha}), argument codes {prompt.arguments}")
    print(f"{len(chosen)} posts: {len(done & set(chosen['uri']))} already labelled, "
          f"{len(waiting & set(chosen['uri']))} waiting in a Message Batch, {len(todo)} to send")
    if dry_run:
        print("\n--- system prompt ---\n" + prompt.system[0]["text"] + "\n--- first post ---\n"
              + (post_message(todo.iloc[0]) if len(todo) else "(nothing to do)"))
        print("\n--- JSON schema ---\n" + json.dumps(prompt.fmt["schema"], indent=1))
        return
    if len(todo) or (batch_api and waiting):
        client = get_client()
        if batch_api:
            run_batch_api(client, cache, prompt, todo)
        else:
            run_direct(client, cache, prompt, todo)


def results_for(chosen, prompt):
    """Labels of these posts from the cache + a short summary (status counts, tokens, cost)."""
    cache = open_cache()
    labels = pd.read_sql("SELECT * FROM labels WHERE model = ? AND codebook_sha = ?", cache,
                         params=(prompt.model, prompt.sha))
    out = chosen.merge(labels.drop(columns=["model", "codebook", "codebook_sha"]), on="uri", how="left")
    inp, outp, cread = MODELS[prompt.model]
    tok = out[["input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"]].fillna(0)
    half = out["via"].eq("batch").map({True: 0.5, False: 1.0})
    cost = float(((tok["input_tokens"] * inp + tok["cache_write_tokens"] * inp * 1.25
                   + tok["cache_read_tokens"] * cread + tok["output_tokens"] * outp) * half).sum() / 1e6)
    status = out["status"].fillna("not labelled")
    summary = {"posts": len(out), "ok": int((status == "ok").sum()), "refused": int((status == "refused").sum()),
               "errors": int((status == "error").sum()), "not labelled": int((status == "not labelled").sum()),
               "input tokens": int(tok["input_tokens"].sum() + tok["cache_read_tokens"].sum()
                                   + tok["cache_write_tokens"].sum()),
               "output tokens": int(tok["output_tokens"].sum()), "cost $": round(cost, 3)}
    print("Result: " + ", ".join(f"{k} {v}" for k, v in summary.items()))
    return out, summary


def save_results(out, set_name, prompt):
    folder = OUT.get(set_name, DATA)
    name = f"{folder}/llm_{set_name}_{prompt.model}_{os.path.splitext(os.path.basename(prompt.codebook))[0]}"
    keep = [c for c in ["post_id", "uri", "sample_set", "relevance", "stance", "argument", "confidence",
                        "served_by", "status", "error"] if c in out.columns]
    out[keep].to_csv(f"{name}.csv", index=False, encoding="utf-8-sig")
    print(f"Saved {name}.csv")
    return name


# ---------- comparison with human labels ----------
def kappa(a, b):
    a, b = pd.Series(list(a)), pd.Series(list(b))
    if len(a) == 0:
        return float("nan")
    po = (a == b).mean()
    pa, pb = a.value_counts(normalize=True), b.value_counts(normalize=True)
    pe = sum(pa.get(k, 0) * pb.get(k, 0) for k in set(pa.index) | set(pb.index))
    return (po - pe) / (1 - pe) if pe < 1 else float("nan")


def compare(df, title=""):
    """df has human_relevance/_stance/_argument and llm_...; returns (report text, metrics)."""
    h_rel, l_rel = df["human_relevance"], df["llm_relevance"]
    tp = ((h_rel == "yes") & (l_rel == "yes")).sum()
    prec = tp / (l_rel == "yes").sum() if (l_rel == "yes").sum() else float("nan")
    rec = tp / (h_rel == "yes").sum() if (h_rel == "yes").sum() else float("nan")
    h_st = df["human_stance"].where(h_rel == "yes", "-").replace("", "-")   # "-" = not relevant
    l_st = df["llm_stance"].where(l_rel == "yes", "-").replace("", "-")
    both = (h_rel == "yes") & (l_rel == "yes")
    m = {"n": len(df), "relevance agreement": (h_rel == l_rel).mean(), "relevance kappa": kappa(h_rel, l_rel),
         "precision": prec, "recall": rec,
         "stance agreement": (h_st == l_st).mean(), "stance kappa": kappa(h_st, l_st),
         "stance kappa (both relevant)": kappa(h_st[both], l_st[both]),
         "argument kappa (both relevant)": kappa(df["human_argument"][both], df["llm_argument"][both])}
    lines = [f"\n=== {title} ({len(df)} posts) ===",
             f"Relevance: agreement {m['relevance agreement']:.0%}, kappa {m['relevance kappa']:.2f}, "
             f"precision {prec:.0%}, recall {rec:.0%}",
             pd.crosstab(h_rel.rename("human"), l_rel.rename("LLM"), margins=True).to_string(),
             f"Stance (all posts, '-' = not relevant): agreement {m['stance agreement']:.0%}, "
             f"kappa {m['stance kappa']:.2f}; both say relevant (n={both.sum()}): "
             f"kappa {m['stance kappa (both relevant)']:.2f}",
             pd.crosstab(h_st.rename("human"), l_st.rename("LLM"), margins=True).to_string(),
             f"Argument (both say relevant, n={both.sum()}): kappa {m['argument kappa (both relevant)']:.2f}"]
    return "\n".join(lines), m


def compare_with_humans(out, human_file):
    """Only posts the LLM answered (status ok) are compared; refusals and errors are counted separately."""
    humans = pd.read_csv(human_file, dtype=str, keep_default_na=False)
    df = out.merge(humans[["uri", "set", "human_coder", "human_relevance", "human_stance", "human_argument"]],
                   on="uri", how="inner")
    df = df[df["status"] == "ok"].rename(columns={"relevance": "llm_relevance", "stance": "llm_stance",
                                                  "argument": "llm_argument"})
    texts, metrics = [f"Human labels: {human_file}, coders: {df['human_coder'].value_counts().to_dict()}"], {}
    for name, part in [("all", df), ("shared (consensus)", df[df["set"] == "shared"]),
                       ("unique (one coder)", df[df["set"] == "unique"])]:
        text, metrics[name] = compare(part, title=name.upper())
        texts.append(text)
    return "\n".join(texts), metrics


def test1(codebook_path, models, chosen):
    """Test 1: round-2 posts, every model in turn, one comparison table."""
    rows, split, reports = [], [], []
    for model in models:
        prompt = Prompt(model, codebook_path)
        run(chosen, prompt)
        out, summary = results_for(chosen, prompt)
        name = save_results(out, "round2", prompt)
        report, metrics = compare_with_humans(out, HUMAN_LABELS)
        with open(f"{name}_vs_humans.txt", "w", encoding="utf-8") as f:
            f.write(report)
        reports.append(f"##### {model}\n{report}")
        a = metrics["all"]
        rows.append({"model": model, "posts compared": a["n"],
                     "relevance kappa": a["relevance kappa"], "precision": a["precision"], "recall": a["recall"],
                     "stance kappa": a["stance kappa"], "stance kappa (both rel.)": a["stance kappa (both relevant)"],
                     "argument kappa (both rel.)": a["argument kappa (both relevant)"],
                     "refused": summary["refused"], "errors": summary["errors"], "cost $": summary["cost $"]})
        for part in ["shared (consensus)", "unique (one coder)"]:
            p = metrics[part]
            split.append({"model": model, "posts": part, "n": p["n"], "relevance kappa": p["relevance kappa"],
                          "precision": p["precision"], "recall": p["recall"], "stance kappa": p["stance kappa"]})
    fmt = lambda df: df.to_string(index=False, float_format=lambda x: f"{x:.2f}")
    table = (f"TEST 1 - codebook {codebook_path}, {len(chosen)} round-2 posts vs human labels\n\n"
             + fmt(pd.DataFrame(rows)) + "\n\nShared vs unique posts:\n" + fmt(pd.DataFrame(split)))
    print("\n" + table)
    with open("coding/round2/test1_comparison.txt", "w", encoding="utf-8") as f:
        f.write(table + "\n\n" + "\n\n".join(reports))
    print("\nSaved coding/round2/test1_comparison.txt (table + confusion tables per model)")


# ---------- cost / time estimate ----------
def estimate(codebook_path):
    codebook_text = open(codebook_path, encoding="utf-8").read()
    chars_per_token = 3.5                  # conservative for the current tokenizer
    system_tokens = len(INSTRUCTIONS + codebook_text) / chars_per_token
    out_low, out_high = 150, 600           # thinking at low effort + JSON answer (Test 1 will measure this)
    seconds_per_post = 4.0                 # rough guess for one request; WORKERS in parallel
    print(f"Estimate for {codebook_path} (system prompt about {system_tokens:.0f} tokens, cached), "
          f"{out_low}-{out_high} output tokens per post, {WORKERS} parallel requests")
    for set_name, label in [("relevant", "(a) all pause-relevant posts"),
                            ("crawled", "(b) all posts in crawled conversations")]:
        chosen, known = load_posts(set_name)
        parent = chosen["parent_uri"].map(lambda u: len(known.get(u, "")) if u else 0)
        post_tokens = (chosen["text"].str.len() + chosen["link_text"].str.len() + parent + 80) / chars_per_token
        n, avg = len(chosen), post_tokens.mean()
        n_bots = int((chosen["is_bot_like"] == "1").sum()) if "is_bot_like" in chosen else 0
        print(f"\n{label}: {n:,} posts ({n_bots:,} bot-like), about {avg:.0f} post tokens each")
        for model, (inp, outp, cread) in MODELS.items():
            def cost(o):
                return n * (avg * inp + system_tokens * cread + o * outp) / 1e6
            print(f"  {model:18s} ${cost(out_low):7.2f} - ${cost(out_high):7.2f}   "
                  f"(--batch-api: ${cost(out_low) / 2:.2f} - ${cost(out_high) / 2:.2f})")
        print(f"  time: about {n * seconds_per_post / WORKERS / 3600:.1f} h at {WORKERS} parallel requests; "
              f"--batch-api: usually within 1 h, at most 24 h")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", choices=list(SET_FILES) + sorted(FULL_SETS))
    ap.add_argument("--model", default=MODEL, choices=list(MODELS))
    ap.add_argument("--codebook", default=CODEBOOK)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--compare", metavar="HUMAN_LABELS_CSV")
    ap.add_argument("--test1", action="store_true", help=f"round-2 test with {', '.join(TEST1_MODELS)}")
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--batch-api", action="store_true", help="Message Batches API (half price)")
    ap.add_argument("--full-run", action="store_true", help="needed for the sets 'relevant' and 'crawled'")
    args = ap.parse_args()

    if args.estimate:
        return estimate(args.codebook)
    cache = open_cache()
    if args.test1:
        chosen, known = load_posts("round2")
        return test1(args.codebook, TEST1_MODELS, add_parent_text(chosen, known, cache))
    if not args.set:
        ap.error("--set is required (or use --test1 / --estimate)")
    if args.set in FULL_SETS and not (args.full_run or args.dry_run):
        raise SystemExit(f"--set {args.set} sends thousands of posts to the API: add --full-run "
                         f"(only after the professor has confirmed this is OK)")
    prompt = Prompt(args.model, args.codebook)
    chosen, known = load_posts(args.set)
    chosen = add_parent_text(chosen, known, cache, fetch=not args.dry_run)
    run(chosen, prompt, args.limit, args.dry_run, args.batch_api)
    if args.dry_run:
        return
    out, _ = results_for(chosen, prompt)
    name = save_results(out, args.set, prompt)
    if args.compare:
        report, _ = compare_with_humans(out, args.compare)
        print(report)
        with open(f"{name}_vs_humans.txt", "w", encoding="utf-8") as f:
            f.write(report)
        print(f"Saved {name}_vs_humans.txt")


if __name__ == "__main__":
    sys.exit(main())
