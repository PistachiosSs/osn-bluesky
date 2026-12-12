"""
Make the Round 3 coding sheets (inter-coder agreement): 20 NEW posts, coded by all three coders.

Input : <DATA>/posts.csv (the "pause" run, with is_bot_like from bot_detection.py),
        coding/sample_key.csv (training posts) and coding/round2/round2_key.csv (round 2 posts),
        codebook_v3_2.md (shown in the Instructions sheet)
Output: coding/round3/round3_ibad.xlsx, round3_huzaifa.xlsx, round3_usama.xlsx  (same 20 posts,
        different order for every coder)
        coding/round3/round3_key.csv    answer key, for us only (NOT for the coders)
        coding/round3/round3_notes.txt  every change made because a cell had too few posts

Pool: search hits, English, >= 30 characters, duplicate texts removed, no bot-like posts, and no
post (or same text) used in training or round 2. The old, never-coded validation posts may be drawn.
Spread evenly over the categories A-E and the months June-October 2026, about 80%
is_pause_relevant = 1 and 20% = 0. Round 2 used up the relevant posts that are ONLY in category E, so
E is filled with relevant posts that also matched an E query (see round3_notes.txt).

Run:  python make_round3_sheets.py
The output folder contains other people's posts: never commit it.
"""
import os
import re
from collections import Counter

import numpy as np
import pandas as pd
from atproto import Client
from dotenv import load_dotenv
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

# ======================= SETTINGS =======================
DATA = "output_pause_2026-06-01_2026-11-01"   # folder of the full "pause" run
USED_KEYS = {"coding/sample_key.csv": "training",          # file: which "set" values are excluded
             "coding/round2/round2_key.csv": None}          # None = every post in the file
CODEBOOK = "codebook_v3_2.md"
OUT = "coding/round3"
SEED = 43
MIN_CHARS = 30
CATEGORIES = ["A", "B", "C", "D", "E"]
MONTHS = ["2026-06", "2026-07", "2026-08", "2026-09", "2026-10"]
CODERS = ["ibad", "huzaifa", "usama"]
SHARED = 20                      # posts coded by everyone
NOT_RELEVANT_SHARE = 0.20        # share of is_pause_relevant = 0
ID_PREFIX = "T"                  # T001-T020 (round 2 used R, training/validation P)
# ========================================================
SEP = " | "
rng = np.random.default_rng(SEED)
notes = []


def note(msg):
    notes.append(msg)
    print("  NOTE:", msg)


# ---------- 1. Pool ----------
all_posts = pd.read_csv(f"{DATA}/posts.csv", dtype={"langs": str, "parent_uri": str})
if "is_bot_like" not in all_posts.columns:
    raise SystemExit("posts.csv has no is_bot_like column: run bot_detection.py first")
all_posts["link_text"] = all_posts["link_text"].fillna("")
posts = all_posts[all_posts["source"] == "search"].copy()
posts["text"] = posts["text"].fillna("")
is_english = posts["langs"].fillna("").apply(lambda s: any(x.strip().startswith("en") for x in s.split(",")))
posts = posts[is_english & (posts["text"].str.strip().str.len() >= MIN_CHARS)]
posts = posts.sort_values("uri").drop_duplicates("text", keep="first")
posts["sample_category"] = posts["search_category"].str.split(SEP, regex=False).apply(lambda c: sorted(c)[0])
posts["sample_month"] = posts["search_month"].str.split(SEP, regex=False).apply(lambda m: sorted(m)[0])

used_uris = set()
for path, set_name in USED_KEYS.items():
    k = pd.read_csv(path)
    used_uris |= set(k["uri"] if set_name is None else k.loc[k["set"] == set_name, "uri"])
used_texts = set(all_posts.loc[all_posts["uri"].isin(used_uris), "text"].fillna(""))
before = len(posts)
posts = posts[~posts["uri"].isin(used_uris) & ~posts["text"].isin(used_texts)]
n_used = before - len(posts)
n_bots = int((posts["is_bot_like"] == 1).sum())
posts = posts[posts["is_bot_like"] != 1]
pool = posts.reset_index(drop=True)
print(f"Pool: {len(pool)} posts ({n_used} used in training/round 2 and {n_bots} bot-like posts excluded)")


def pick(frame, n):
    n = min(n, len(frame))
    return frame.sample(n=n, random_state=rng) if n else frame.iloc[0:0]


# ---------- 2. Plan: how many posts per (category, month, relevant) ----------
def plan(n, set_no):
    """Even spread over categories and months; set_no rotates which cells get the extra posts."""
    k, m = len(CATEGORIES), len(MONTHS)
    per_cat = n // k
    cells = {}
    for i, cat in enumerate(CATEGORIES):
        for j, month in enumerate(MONTHS):
            size = per_cat // m + (1 if (j - i - set_no) % m < per_cat % m else 0)
            if size:
                cells[(cat, month)] = size
    n_not = round(n * NOT_RELEVANT_SHARE)
    not_per_cat = [n_not // k + (1 if (i - set_no) % k < n_not % k else 0) for i in range(k)]
    not_rel, month_count = Counter(), Counter()
    for i, cat in enumerate(CATEGORIES):
        for _ in range(not_per_cat[i]):
            options = [mo for (c, mo) in cells if c == cat and not_rel[(cat, mo)] < cells[(cat, mo)]]
            options = list(rng.permutation(options))
            month = min(options, key=lambda mo: month_count[mo])
            not_rel[(cat, month)] += 1
            month_count[month] += 1
    targets = {}
    for (cat, month), size in cells.items():
        targets[(cat, month, 1)] = size - not_rel[(cat, month)]
        targets[(cat, month, 0)] = not_rel[(cat, month)]
    return targets


# ---------- 3. Draw the set ----------
def draw_set(name, n, set_no):
    global pool
    chosen, missing = [], []
    for (cat, month, rel), target in plan(n, set_no).items():
        if not target:
            continue
        got = pick(pool[(pool["sample_category"] == cat) & (pool["sample_month"] == month)
                        & (pool["is_pause_relevant"] == rel)], target)
        chosen.append(got)
        pool = pool.drop(got.index)
        if len(got) < target:
            missing += [(cat, rel)] * (target - len(got))
            note(f"{name} {cat}: {month}, relevant={rel}: only {len(got)} of {target} posts")
    # fill one post at a time: same category + same relevance, then a post that ALSO matched this
    # category (e.g. an "A | E" post for E), then same category + other relevance, then another category;
    # always from the month with the fewest posts so far
    filled = Counter()
    also = pool["search_category"].str.split(SEP, regex=False)
    for cat, rel in missing:
        have = pd.concat(chosen)
        others = sorted((c for c in CATEGORIES if c != cat),
                        key=lambda c: -len(pool[(pool["sample_category"] == c) & (pool["is_pause_relevant"] == rel)]))
        for want_cat, want_rel in [(cat, rel), ("also " + cat, rel), (cat, 1 - rel)] + [(c, rel) for c in others]:
            if want_cat.startswith("also "):
                in_cat = also.loc[pool.index].apply(lambda cs: cat in cs) & (pool["sample_category"] != cat)
            else:
                in_cat = pool["sample_category"] == want_cat
            cand = pool[in_cat & (pool["is_pause_relevant"] == want_rel)]
            if len(cand):
                counts = have["sample_month"].value_counts()
                month = sorted(cand["sample_month"].unique(), key=lambda mo: (counts.get(mo, 0), mo))[0]
                got = pick(cand[cand["sample_month"] == month], 1)
                pool = pool.drop(got.index)
                if want_cat.startswith("also "):
                    got = got.assign(sample_category=cat)     # drawn for this category
                chosen.append(got)
                filled[(cat, rel, want_cat, want_rel, month)] += 1
                break
        else:
            note(f"{name}: no post left to fill category {cat}, relevant={rel}")
    for (cat, rel, want_cat, want_rel, month), k in sorted(filled.items()):
        how = []
        if want_cat == "also " + cat:
            how.append(f"a post that also matched category {cat} (search_category shows all its categories)")
        elif want_cat != cat:
            how.append(f"category {want_cat} instead of {cat}")
        if want_rel != rel:
            how.append(f"relevant={want_rel} instead of relevant={rel}")
        note(f"{name} {cat}: filled {k} post(s) from {month} ({', '.join(how) or 'same category and relevance'})")
    result = pd.concat(chosen).copy()
    result["set"] = "shared"
    result["assigned_to"] = "all"
    return result


sample = draw_set("shared", SHARED, 0)
assert sample["uri"].is_unique and not sample["uri"].isin(used_uris).any()
order = rng.permutation(len(sample))                 # ids in random order, not in draw order
sample["post_id"] = [f"{ID_PREFIX}{i + 1:03d}" for i in order]


# ---------- 4. Parent text for replies ----------
def fetch_parents(uris):
    load_dotenv()
    client = Client()
    client.login(os.getenv("BSKY_HANDLE"), os.getenv("BSKY_APP_PASSWORD"))
    found = {}
    for i in range(0, len(uris), 25):
        res = client.app.bsky.feed.get_posts(params={"uris": uris[i:i + 25]})
        for p in res.posts:
            found[p.uri] = getattr(p.record, "text", "") or ""
    return found


known = all_posts.set_index("uri")["text"].fillna("").to_dict()
parents = sample["parent_uri"].fillna("")
to_fetch = sorted({u for u in parents if u and u not in known})
fetched = fetch_parents(to_fetch) if to_fetch else {}
print(f"Replies in sample: {(parents != '').sum()}  (parents in our data: "
      f"{sum(1 for u in parents if u and u in known)}, fetched: {len(fetched)}, "
      f"deleted: {len(to_fetch) - len(fetched)})")
sample["parent_text"] = ["" if not u else known.get(u, fetched.get(u, "[parent deleted]")) for u in parents]

# ---------- 5. Excel sheets ----------
COLUMNS = [("post_id", 10), ("parent_text", 50), ("link_text", 45), ("text", 70), ("relevance", 12),
           ("stance", 14), ("argument", 11), ("notes", 40), ("confidence", 13)]
CHOICES = {"relevance": ["yes", "no"],
           "stance": ["pro-pause", "anti-pause", "mixed", "unclear"],
           "argument": [f"A{i}" for i in range(10)] + ["none"],
           "confidence": ["high", "medium", "low"]}
EXTRA_LINES = ["",
               "confidence: how sure you are about your coding of this post (high / medium / low)."]


def codebook_lines(path):
    """Markdown codebook -> (line, bold) rows for the Instructions sheet."""
    rows = []
    for raw in open(path, encoding="utf-8").read().splitlines():
        line = raw.strip()
        if re.fullmatch(r"\|?[\s:|-]+\|?", line) and "-" in line:      # table separator |---|---|
            continue
        line = line.replace("**", "").replace("`", "")
        if line.startswith("#"):
            if rows and rows[-1][0]:
                rows.append(("", False))
            rows.append((line.lstrip("#").strip(), True))
        elif line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if cells[0] in ("Code",):                                    # table header row
                continue
            rows.append((f"{cells[0]}  {cells[1]}" + (f": {cells[2]}" if len(cells) > 2 else ""), False))
        else:
            rows.append((line, False))
    return rows


INSTRUCTIONS = codebook_lines(CODEBOOK) + [(l, False) for l in EXTRA_LINES]


def clean(value):
    return ILLEGAL_CHARACTERS_RE.sub("", str(value)) if isinstance(value, str) else value


def write_sheet(rows, path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Coding"
    head_fill = PatternFill("solid", fgColor="DDDDDD")
    for col, (name, width) in enumerate(COLUMNS, 1):
        cell = ws.cell(row=1, column=col, value=name)
        cell.font, cell.fill = Font(bold=True), head_fill
        ws.column_dimensions[cell.column_letter].width = width
    wrap = Alignment(wrap_text=True, vertical="top")
    for r, row in enumerate(rows.itertuples(), 2):
        for col, value in enumerate([row.post_id, row.parent_text, row.link_text, row.text], 1):
            cell = ws.cell(row=r, column=col, value=clean(value))
            cell.data_type = "s"          # never treat a post starting with "=" as a formula
            cell.alignment = wrap
        for col in range(5, len(COLUMNS) + 1):
            ws.cell(row=r, column=col).alignment = wrap
    last = len(rows) + 1
    for col, (name, _) in enumerate(COLUMNS, 1):
        if name in CHOICES:
            dv = DataValidation(type="list", formula1='"' + ",".join(CHOICES[name]) + '"', allow_blank=True)
            dv.error, dv.errorTitle = f"Choose one of: {', '.join(CHOICES[name])}", "Invalid value"
            ws.add_data_validation(dv)
            letter = ws.cell(row=1, column=col).column_letter
            dv.add(f"{letter}2:{letter}{last}")
    ws.freeze_panes = "A2"

    info = wb.create_sheet("Instructions")
    info.column_dimensions["A"].width = 110
    for r, (line, bold) in enumerate(INSTRUCTIONS, 1):
        cell = info.cell(row=r, column=1, value=clean(line))
        cell.data_type = "s"
        cell.font = Font(bold=bold)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    wb.save(path)


os.makedirs(OUT, exist_ok=True)
orders = []
for coder in CODERS:
    rows = sample.sample(frac=1, random_state=rng)        # different order for every coder
    while list(rows["post_id"]) in orders:
        rows = sample.sample(frac=1, random_state=rng)
    orders.append(list(rows["post_id"]))
    write_sheet(rows, f"{OUT}/round3_{coder}.xlsx")

# ---------- 6. Answer key and notes ----------
sample.sort_values("post_id")[["post_id", "uri", "set", "search_category", "search_month",
                               "is_pause_relevant", "is_bot_like", "sample_category", "sample_month"]] \
    .to_csv(f"{OUT}/round3_key.csv", index=False, encoding="utf-8-sig")
with open(f"{OUT}/round3_notes.txt", "w", encoding="utf-8") as f:
    f.write(f"Data: {DATA}/posts.csv, excluded: {', '.join(USED_KEYS)} and is_bot_like = 1, seed {SEED}\n")
    f.write("\n".join(notes) + "\n" if notes else "No changes: every category / month cell had enough posts.\n")

# ---------- 7. Overview ----------
t = pd.crosstab(sample["sample_category"], sample["sample_month"], margins=True, margins_name="total")
t = t.reindex(columns=MONTHS + ["total"], fill_value=0)
t["relevant=1"] = sample.groupby("sample_category")["is_pause_relevant"].sum()
t.loc["total", "relevant=1"] = sample["is_pause_relevant"].sum()
t["relevant=0"] = t["total"] - t["relevant=1"]
print(f"\nROUND 3 SAMPLE ({len(sample)} shared posts)\n" + t.fillna(0).astype(int).to_string())
print(f"\nSaved in {OUT}/")
