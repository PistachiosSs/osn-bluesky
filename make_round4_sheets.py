"""
Round 4 hand-labelling sheets from the event collection (output_events_2026/).

110 posts, seed 44, no bot-like posts, no duplicates, no post from earlier coding rounds
(coding/sample_key.csv, coding/round2/round2_key.csv, coding/round3/round3_key.csv):
  main     (80) pause-relevant pause-stream posts, stratified by window x phase (before / event / after /
                baseline; E3 pre_window left out): at least 4 per window, the rest proportional to size;
                inside an event window: at least 1 per phase, the rest proportional.
  g_check  (15) posts found ONLY by category G that the filter marked NOT relevant: 1 per window, the rest
                proportional.
  e1_check (15) E1 posts found by "Anthropic pledge" or "safety pledge" that the filter marked NOT relevant.
Every coder labels all 110 posts, in one shuffled order, blind (no window, phase, group or filter result).
Output: coding/round4/round4_template.xlsx, round4_ibad/huzaifa/usama.xlsx, round4_key.csv, round4_notes.txt
Run   : python make_round4_sheets.py
"""
import os
import shutil
import sqlite3

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

DATA = "output_events_2026"
DB = f"{DATA}/events_2026.db"
OUT = "coding/round4"
SEED = 44
N_MAIN, N_G, N_E1 = 80, 15, 15
MIN_PER_WINDOW = 4
EARLIER = ["coding/sample_key.csv", "coding/round2/round2_key.csv", "coding/round3/round3_key.csv"]
CODERS = ["ibad", "huzaifa", "usama"]
WINDOW_ORDER = ["E1", "E2", "E3", "E4", "E5", "E6", "E7", "B1", "B2", "B3"]
MAIN_PHASES = ["before", "event", "after", "baseline"]
STANCES = ["supports", "opposes", "mixed", "no clear stance"]

rng = np.random.default_rng(SEED)
notes = []


def allocate(total, sizes, minimum):
    """Split total over groups: `minimum` each (capped by size), rest proportional (largest remainder)."""
    sizes = pd.Series(sizes)
    n = sizes.clip(upper=minimum)
    rest = total - n.sum()
    while rest > 0:
        room = sizes - n
        if room.sum() == 0:
            break
        weight = sizes.where(room > 0, 0)
        share = weight / weight.sum() * rest
        add = np.minimum(np.floor(share).astype(int), room)
        left = rest - add.sum()                # largest remainders get one more each
        order = (share - np.floor(share)).where(room - add > 0, -1).sort_values(ascending=False)
        for g in order.index[:left]:
            if room[g] - add[g] > 0:
                add[g] += 1
        n += add
        rest = total - n.sum()
    return n.astype(int)


def draw(pool, k):
    k = min(k, len(pool))
    return pool.iloc[rng.choice(len(pool), size=k, replace=False)] if k else pool.iloc[:0]


# ---------- data ----------
cols = ["uri", "text", "link_text", "parent_uri", "created_at", "stream", "in_pause_search", "is_bot_like",
        "is_duplicate", "is_pause_relevant", "window_id", "day_offset", "phase", "query_category", "matched_queries"]
p = pd.read_csv(f"{DATA}/posts.csv", dtype=str, keep_default_na=False, usecols=cols)
used = set()
for f in EARLIER:
    used |= set(pd.read_csv(f, dtype=str, keep_default_na=False)["uri"])
base = p[(p["is_bot_like"] != "1") & (p["is_duplicate"] != "1") & ~p["uri"].isin(used)
         & ((p["text"].str.strip() != "") | (p["link_text"].str.strip() != ""))]
notes.append(f"Pool: {len(p):,} posts -> {len(base):,} after removing bot-like posts, duplicates, empty posts and "
             f"{int(p['uri'].isin(used).sum())} posts from earlier coding rounds ({len(used)} uris in the old keys).")
search = base[base["in_pause_search"] == "1"]
cats = search["query_category"].map(lambda c: {x.strip() for x in c.split("|") if x.strip()})

# ---------- main (80) ----------
rel = search[(search["is_pause_relevant"] == "1") & search["phase"].isin(MAIN_PHASES)]
win_n = allocate(N_MAIN, rel.groupby("window_id").size().reindex(WINDOW_ORDER, fill_value=0), MIN_PER_WINDOW)
parts = []
for wid in WINDOW_ORDER:
    w = rel[rel["window_id"] == wid]
    phase_n = allocate(win_n[wid], w.groupby("phase").size(), 1)
    for ph, k in phase_n.items():
        parts.append(draw(w[w["phase"] == ph], k))
main = pd.concat(parts).assign(group="main")

# ---------- g_check (15) ----------
g_pool = search[(cats == {"G"}) & (search["is_pause_relevant"] == "0") & search["phase"].isin(MAIN_PHASES)]
g_n = allocate(N_G, g_pool.groupby("window_id").size().reindex(WINDOW_ORDER, fill_value=0), 1)
g_check = pd.concat([draw(g_pool[g_pool["window_id"] == wid], k) for wid, k in g_n.items()]).assign(group="g_check")

# ---------- e1_check (15) ----------
mq = search["matched_queries"].map(lambda m: {x.strip() for x in m.split(" | ")})
e1_pool = search[(search["window_id"] == "E1") & (search["is_pause_relevant"] == "0")
                 & mq.map(lambda s: bool(s & {"Anthropic pledge", '"safety pledge"'}))]
e1_check = draw(e1_pool, N_E1).assign(group="e1_check")

sample = pd.concat([main, g_check, e1_check])
assert sample["uri"].is_unique and len(sample) == N_MAIN + N_G + N_E1, len(sample)
notes.append(f"Pools: main {len(rel):,} relevant posts | g_check {len(g_pool):,} | e1_check {len(e1_pool):,}")

# ---------- parent texts (from our database; missing ones fetched from Bluesky) ----------
db = sqlite3.connect(DB)
parents = [u for u in sample["parent_uri"] if u]
known = dict(db.execute(f"SELECT uri, text FROM posts WHERE uri IN ({','.join('?' * len(parents))})", parents)
             .fetchall()) if parents else {}
missing = [u for u in parents if u not in known]
if missing:
    from dotenv import load_dotenv
    from atproto import Client
    import logging
    _fh = logging.FileHandler                 # collector.py creates a log file at import: delay it (never opened)
    logging.FileHandler = lambda *a, **k: _fh(*a, **{**k, "delay": True})
    from collector import login, safe_call
    logging.FileHandler = _fh
    load_dotenv(os.path.join(os.getcwd(), ".env"))
    client = Client()
    login(client)
    for i in range(0, len(missing), 25):
        res = safe_call(client, client.app.bsky.feed.get_posts, {"uris": missing[i:i + 25]}, "parents")
        for post in res.posts:
            known[post.uri] = getattr(post.record, "text", "") or ""
still = [u for u in parents if u not in known]
notes.append(f"Parent texts: {len(parents)} replies, {len(parents) - len(missing)} parents from our database, "
             f"{len(missing) - len(still)} fetched, {len(still)} not available (deleted) -> '[parent post not available]'")
sample["parent_text"] = sample["parent_uri"].map(lambda u: known.get(u, "[parent post not available]") if u else "")

# ---------- shuffle, ids ----------
sample = sample.iloc[rng.permutation(len(sample))].reset_index(drop=True)
sample["id"] = [f"R{i:03d}" for i in range(1, len(sample) + 1)]

os.makedirs(OUT, exist_ok=True)
key = sample.rename(columns={"uri": "post_id", "is_pause_relevant": "filter_relevant"})[
    ["id", "post_id", "group", "window_id", "phase", "day_offset", "filter_relevant", "query_category", "stream",
     "created_at"]]
key.to_csv(f"{OUT}/round4_key.csv", index=False, encoding="utf-8-sig")

# ---------- workbook ----------
INSTRUCTIONS = [
    ("Round 4 - Codebook v3.2 (short), The AI Pause Debate on Bluesky", True),
    ("Label ALL 110 posts on your own. Do not discuss posts with the others before everyone is done.", False),
    ("The order is random. You do not see when a post was written or how it was found (blind coding).", False),
    ("", False),
    ("UNIT AND CONTEXT", True),
    ("- One post = one unit, coded on its own text (column text).", False),
    ("- parent_text is the post it replies to: use it only to understand a reply; code only what THIS post says.", False),
    ("- link_text is the title/description of a shared link: code the post text plus the link text. Do not open links.", False),
    ("", False),
    ("1. RELEVANT (yes / no)", True),
    ("A post is relevant when it discusses whether the development of advanced AI should be PAUSED, SLOWED, BANNED or", False),
    ("RESTRICTED, or argues that it should CONTINUE or SPEED UP. Both parts must be present: advanced AI (AI, AGI,", False),
    ("superintelligence, frontier models, large language models) AND the question of its pace or limits.", False),
    ("YES when the post:", False),
    ("- supports or rejects an AI pause, moratorium or slowdown", False),
    ("- discusses banning or prohibiting superintelligence or AGI", False),
    ("- reacts to a public figure's or company's statement on AI safety, slowing down or speeding up", False),
    ("  (e.g. a lab dropping or keeping a safety pledge or scaling policy counts if it is about the pace or limits)", False),
    ("- discusses laws or treaties that would limit building, training or releasing powerful AI", False),
    ("- argues AI development must not slow down (race with China, innovation, 'a pause is impossible')", False),
    ("- shares only a link whose headline is about pausing, slowing or restricting AI", False),
    ("NO when the post:", False),
    ("- mentions AI with no link to its pace or limits (product news, AI art, AI in school, AI hype in general)", False),
    ("- uses 'pause' for something else (a video, a game, a pause in talks)", False),
    ("- mentions a public figure without any link to AI's pace or limits", False),
    ("- is about AI rules on privacy, copyright or deepfakes only", False),
    ("- is spam or an ad, or only hashtags", False),
    ("- shares only a link whose headline is unrelated to AI's pace or limits", False),
    ("Edge cases:", False),
    ("- Link-only posts: relevant if the link headline is about pausing, slowing or restricting AI; stance = no clear stance.", False),
    ("- News bots (automated or template posts): code relevance as usual, write 'bot' in notes; stance = no clear stance.", False),
    ("- General AI regulation counts only if it limits building, training or releasing powerful AI.", False),
    ("- Moratoria on AI infrastructure (e.g. AI data centres) = relevant.", False),
    ("- Bans on using AI in one context (war, policing, one country) = not relevant.", False),
    ("- Hugging Face incident (an OpenAI agent breached Hugging Face during a security test): relevant if discussed as", False),
    ("  AI escaping control or a safety failure; only a cybersecurity or company story = not relevant.", False),
    ("- A link plus one sentence of opinion counts. A joke or meme counts if the topic is clear.", False),
    ("- Unsure = no, and explain why in notes.", False),
    ("", False),
    ("2. STANCE (only if relevant = yes; leave empty if relevant = no)", True),
    ("Stance = the author's position on PAUSING OR SLOWING the development of advanced AI.", False),
    ("It is NOT their general mood about AI. Being critical of AI is not the same as supporting a pause.", False),
    ("  supports         development should be paused, slowed, banned or strictly limited", False),
    ("  opposes          development should continue or speed up; a pause is wrong, harmful or impossible", False),
    ("  mixed            clear arguments for both sides in the same post", False),
    ("  no clear stance  relevant, but no position on pausing/slowing can be identified", False),
    ("Decision rules:", False),
    ("1. Code the author's own view; a quote they argue against is not their stance.", False),
    ("2. Sarcasm counts by its meaning ('sure, let's trust AI companies to regulate themselves' = supports).", False),
    ("3. General criticism of AI (harms, hype, bad products) is NOT automatically supports.", False),
    ("4. Sharing an article counts as the author's view only if they clearly agree or disagree ('finally', 'exactly',", False),
    ("   'this is wrong'). Without comment, or only 'concerning'/'scary' = no clear stance.", False),
    ("5. The headline's stance is never the author's stance. Without the author's own words = no clear stance.", False),
    ("6. An explicit call to get rid of or stop AI ('we don't need AI', 'stop AI', 'shut it down') = supports.", False),
    ("   Insults or anger without such a call = no clear stance.", False),
    ("7. Rejecting a pause because 'AI risk is hype' = opposes, even if the author dislikes AI;", False),
    ("   write 'critic, not accelerationist' in notes.", False),
    ("8. Two equal views = mixed; one clearly dominant view = that view.", False),
    ("9. Still unsure = no clear stance.", False),
    ("", False),
    ("NOTES", True),
    ("Write a short reason for every unsure case, 'bot' for automated posts, and anything odd (wrong language, spam).", False),
    ("Use the dropdowns in the columns relevant and stance. Do not change the id, text or the order of the rows.", False),
]


def build(path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Coding"
    headers = ["id", "parent_text", "link_text", "text", "relevant", "stance", "notes"]
    ws.append(headers)
    for _, r in sample.iterrows():
        ws.append([r["id"], r["parent_text"], r["link_text"], r["text"], None, None, None])
    n = len(sample) + 1
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="DDDDDD")
    for row in ws.iter_rows(min_row=2, max_row=n):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for col, width in zip("ABCDEFG", [8, 50, 45, 70, 12, 18, 40]):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    for col, options in [("E", ["yes", "no"]), ("F", STANCES)]:
        dv = DataValidation(type="list", formula1='"' + ",".join(options) + '"', allow_blank=True,
                            showErrorMessage=True, errorTitle="Invalid value",
                            error="Choose a value from the list: " + ", ".join(options))
        ws.add_data_validation(dv)
        dv.add(f"{col}2:{col}{n}")
    ins = wb.create_sheet("Instructions")
    for text, bold in INSTRUCTIONS:
        ins.append([text])
        ins.cell(ins.max_row, 1).font = Font(bold=bold, size=12 if bold else 11)
    ins.column_dimensions["A"].width = 115
    wb.save(path)


template = f"{OUT}/round4_template.xlsx"
build(template)
for coder in CODERS:
    shutil.copyfile(template, f"{OUT}/round4_{coder}.xlsx")

# ---------- notes + counts ----------
counts = key.groupby(["group", "window_id", "phase"]).size().rename("posts").reset_index()
counts["w"] = counts["window_id"].map(WINDOW_ORDER.index)
counts = counts.sort_values(["group", "w", "phase"]).drop(columns="w")
with open(f"{OUT}/round4_notes.txt", "w", encoding="utf-8") as f:
    f.write(f"Round 4: made by make_round4_sheets.py, seed {SEED}, data {DATA}/posts.csv (E3 re-anchored to 07-28).\n")
    f.write("Excluded: bot-like posts, duplicates, empty posts, posts in " + ", ".join(EARLIER) + ".\n")
    f.write("\n".join(notes) + "\n\nWindow allocation (main): " + ", ".join(f"{w} {k}" for w, k in win_n.items()))
    f.write("\ng_check allocation: " + ", ".join(f"{w} {k}" for w, k in g_n.items()))
    f.write("\n\nStance codes vs. codebook v3.2: supports = pro-pause, opposes = anti-pause, mixed = mixed, "
            "no clear stance = unclear.\n\nCounts per group, window and phase:\n")
    f.write(counts.to_string(index=False) + "\n")
print("\n".join(notes))
print("main per window:", win_n.to_dict())
print("g_check per window:", g_n.to_dict())
print(key.groupby("group").size().to_dict())
print(counts.to_string(index=False))
