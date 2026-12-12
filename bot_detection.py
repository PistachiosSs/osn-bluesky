"""
Flag bot-like posts in the "pause" run (adds the column is_bot_like, deletes nothing).

A post gets is_bot_like = 1 when
  1. template rule: it uses the news-aggregator template "->Source | More on ..." (e.g. BigEarthData.ai), or
  2. account rule: its author has 20+ posts in our data and at least 80% of them follow the same
     template (a recurring line, line start/end or line layout), or
  3. manual list: its author is listed in manual_bot_accounts.txt.
Accounts that reach 80% only because many posts are link-only are NOT flagged (is_bot_like = 0);
their posts get bot_review = "link-only, check" so the team can decide.

Input : the SQLite database of the pause run (from collector.py), manual_bot_accounts.txt
Output: columns is_bot_like and bot_review in the posts table AND in <DATA>/posts.csv
        <DATA>/bot_accounts.csv: accounts with 20+ posts (and all news-template and manual accounts)
Run   : python bot_detection.py            (writes the column and the files)
        python bot_detection.py --dry-run  (only shows what would be flagged)
Run it again after every new collector run: new posts are added with is_bot_like empty.
"""
import re
import sqlite3
import sys
from collections import Counter

import pandas as pd

DB = "bluesky_pause_2026-06-01_2026-11-01.db"
DATA = "output_pause_2026-06-01_2026-11-01"
MIN_POSTS = 20          # account rule: only accounts with at least this many posts in our data
MIN_SHARE = 0.80        # ... of which at least this share follow one template or are link-only
MANUAL_LIST = "manual_bot_accounts.txt"   # one handle per line; lines starting with # are comments
LINK_ONLY_REVIEW = "link-only, check"
DRY_RUN = "--dry-run" in sys.argv

# 1. Template rule: "->The Guardian | More on "..." at BigEarthData.ai"
NEWS_TEMPLATE = re.compile(r"->\s*[^|\n]{1,80}\|\s*More on\b", re.IGNORECASE)

URL = re.compile(r"https?://\S+|www\.\S+|\b[\w-]+(\.[\w-]+)+/\S*", re.IGNORECASE)
MENTION = re.compile(r"@[\w.-]+")
HASHTAG = re.compile(r"#[\w-]+")
QUOTED = re.compile(r"[\"“”][^\"“”\n]*[\"“”]")
PLACEHOLDERS = {"url", "at", "tag", "q"}


def matches_news_template(text):
    return bool(NEWS_TEMPLATE.search(text or ""))


def is_link_only(text):
    """Nothing left but links, mentions, hashtags and fewer than 3 words."""
    rest = HASHTAG.sub(" ", MENTION.sub(" ", URL.sub(" ", text or "")))
    return len(re.findall(r"[A-Za-z]{2,}", rest)) < 3


def normalise(line):
    line = URL.sub(" <url> ", line)
    line = MENTION.sub(" <at> ", line)
    line = HASHTAG.sub(" <tag> ", line)
    line = QUOTED.sub(" <q> ", line)
    line = re.sub(r"\d+", "0", line.lower())
    return " ".join(line.split())


def has_words(tokens, n=2):
    """At least n real words, so '<tag> <tag> <tag>' alone is not a template."""
    words = [re.sub(r"[^a-z]", "", t) for t in tokens if t.strip("<>") not in PLACEHOLDERS]
    return sum(1 for w in words if len(w) >= 2) >= n


def signatures(text):
    """Pieces a template post shares with the other posts of the same account."""
    lines = [normalise(l) for l in (text or "").splitlines()]
    lines = [l for l in lines if l]
    sigs = {"news template"} if matches_news_template(text) else set()
    for line in lines:
        tokens = line.split()
        if has_words(tokens):
            sigs.add("line: " + line)
        if has_words(tokens[:3]):
            sigs.add("starts: " + " ".join(tokens[:3]))
        if has_words(tokens[-3:]):
            sigs.add("ends: " + " ".join(tokens[-3:]))
    if len(lines) >= 2:   # layout: first word of every line, e.g. "feed: | by:"
        sigs.add("layout: " + " | ".join(l.split()[0] for l in lines))
    return sigs


def check_account(texts):
    """Best template of one account: (template share, template-or-link-only share, template, link-only share)."""
    n = len(texts)
    sigs = [signatures(t) for t in texts]
    link = [is_link_only(t) for t in texts]
    counts = Counter(s for post in sigs for s in post)
    best = (0.0, sum(link) / n, "", sum(link) / n)
    for sig, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:50]:   # fixed order on ties
        both = sum(1 for s, l in zip(sigs, link) if sig in s or l) / n
        if (both, c / n) > (best[1], best[0]):
            best = (c / n, both, sig, sum(link) / n)
    return best


db = sqlite3.connect(DB)
posts = pd.read_sql("SELECT uri, author_handle, text FROM posts", db)
posts["template_rule"] = posts["text"].map(matches_news_template)



def read_manual_list(path):
    """Handles from the manual list; 'name' also matches 'name.bsky.social'."""
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except FileNotFoundError:
        print(f"  NOTE: {path} not found - the manual bot list is skipped (rules 1 and 2 still run). "
              f"It is kept local (git-ignored); copy docs/manual_bot_accounts.example.txt to {path} to create it.")
        return set()
    return {l.strip().lstrip("@") for l in lines if l.strip() and not l.strip().startswith("#")}


all_handles = set(posts["author_handle"])
manual = set()
for name in sorted(read_manual_list(MANUAL_LIST)):
    match = name if name in all_handles else f"{name}.bsky.social"
    if match in all_handles:
        manual.add(match)
    else:
        print(f"  NOTE: {name} from {MANUAL_LIST} has no posts in our data")

rows = []
template_handles = set(posts.loc[posts["template_rule"], "author_handle"])
for handle, g in posts.groupby("author_handle"):
    if len(g) < MIN_POSTS and handle not in template_handles | manual:
        continue
    texts = g["text"].fillna("").tolist()
    tmpl_share, both_share, sig, link_share = check_account(texts)
    big = len(g) >= MIN_POSTS
    if handle in manual:
        decision = "bot (manual list)"
    elif big and tmpl_share >= MIN_SHARE:
        decision = "bot (template)"
    elif big and both_share >= MIN_SHARE:
        decision = LINK_ONLY_REVIEW           # only reaches 80% with the link-only posts
    elif handle in template_handles:
        decision = "template posts only"
    else:
        decision = ""
    example = g.loc[~g["text"].map(is_link_only), "text"].head(1).tolist() or texts[:1]
    rows.append({
        "handle": handle, "posts": len(g),
        "news_template_posts": int(g["template_rule"].sum()),
        "template_share": round(tmpl_share, 2), "link_only_share": round(link_share, 2),
        "template_or_link_share": round(both_share, 2),
        "decision": decision,
        "top_template": sig, "example_text": example[0][:300],
    })
order = {"bot (template)": 0, "bot (manual list)": 1, LINK_ONLY_REVIEW: 2, "template posts only": 3, "": 4}
accounts = pd.DataFrame(rows)
accounts = accounts.assign(o=accounts["decision"].map(order)).sort_values(["o", "posts"], ascending=[True, False]) \
    .drop(columns="o")
decision_of = dict(zip(accounts["handle"], accounts["decision"]))
bot_handles = {h for h, d in decision_of.items() if d.startswith("bot")}
review_handles = {h for h, d in decision_of.items() if d == LINK_ONLY_REVIEW}
posts["is_bot_like"] = (posts["template_rule"] | posts["author_handle"].isin(bot_handles)).astype(int)
posts["bot_review"] = posts["author_handle"].map(lambda h: LINK_ONLY_REVIEW if h in review_handles else "")

flagged = posts[posts["is_bot_like"] == 1]
by_rule = flagged["author_handle"].map(decision_of).fillna("")
print(f"Posts flagged (is_bot_like = 1): {len(flagged):,} of {len(posts):,} ({len(flagged) / len(posts):.1%}) "
      f"from {flagged['author_handle'].nunique()} accounts")
print(f"  news template rule: {int(posts['template_rule'].sum()):,} posts from {len(template_handles)} account(s)")
for d in ["bot (template)", "bot (manual list)"]:
    hs = {h for h in bot_handles if decision_of[h] == d}
    print(f"  {d:18s}: {int(posts['author_handle'].isin(hs).sum()):,} posts from {len(hs)} account(s)")
print(f"Not flagged, bot_review = '{LINK_ONLY_REVIEW}': {int((posts['bot_review'] != '').sum()):,} posts from "
      f"{len(review_handles)} account(s)")
print(f"(checked {int((accounts['posts'] >= MIN_POSTS).sum())} accounts with {MIN_POSTS}+ posts)\n")
top = flagged["author_handle"].value_counts().head(10).rename_axis("handle").reset_index(name="flagged_posts")
top = top.merge(accounts[["handle", "decision", "template_share", "top_template"]], on="handle", how="left")
print("Top 10 flagged accounts:")
print(top.to_string(index=False, max_colwidth=50))
print("\nLink-only accounts to check:")
print(accounts.loc[accounts["decision"] == LINK_ONLY_REVIEW, ["handle", "posts", "link_only_share"]]
      .to_string(index=False))

if DRY_RUN:
    print("\n--dry-run: nothing written")
    sys.exit()

# Write: add the columns (never drop anything), then fill them
existing = [r[1] for r in db.execute("PRAGMA table_info(posts)")]
for col, kind in [("is_bot_like", "INTEGER"), ("bot_review", "TEXT")]:
    if col not in existing:
        db.execute(f"ALTER TABLE posts ADD COLUMN {col} {kind}")
db.executemany("UPDATE posts SET is_bot_like = ?, bot_review = ? WHERE uri = ?",
               list(zip(posts["is_bot_like"].tolist(), posts["bot_review"].tolist(), posts["uri"].tolist())))
db.commit()

csv = pd.read_csv(f"{DATA}/posts.csv", dtype=str, keep_default_na=False)
for col in ["is_bot_like", "bot_review"]:
    csv[col] = csv["uri"].map(dict(zip(posts["uri"], posts[col].astype(str)))).fillna("")
csv.to_csv(f"{DATA}/posts.csv", index=False, encoding="utf-8-sig")
accounts.to_csv(f"{DATA}/bot_accounts.csv", index=False, encoding="utf-8-sig")
print(f"\nSaved is_bot_like and bot_review in {DB} (posts table) and {DATA}/posts.csv; review list: {DATA}/bot_accounts.csv")
