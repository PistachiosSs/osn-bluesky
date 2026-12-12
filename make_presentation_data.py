"""
Numbers, tables and charts for the presentation (reads the "pause" run, changes nothing in it).

Input : bluesky_pause_2026-06-01_2026-11-01.db (posts, edges), presentation_data/account_types.csv (manual)
Output: presentation_data/ (git-ignored): CSV tables, PNG charts and README.txt
Run   : python make_presentation_data.py
Bot-like posts (is_bot_like = 1) are left out everywhere unless a file says otherwise.
The network uses the same method as step6_network.py (Louvain, seed 42, betweenness on 500 sampled users),
but without replies written by or sent to bot-like posts, so its numbers differ slightly from network_summary.txt.
"""
import os
import re
import sqlite3
from collections import Counter

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import networkx as nx
import pandas as pd

DB = "bluesky_pause_2026-06-01_2026-11-01.db"
OUT = "presentation_data"
TYPES_FILE = "presentation_data/account_types.csv"    # handle,account_type (filled by hand; unknown handles = "individual")
SEED = 42
START, END = "2026-06-01", "2026-11-01"
SEEDS_FILE = "seed_accounts.txt"                    # one handle per line; local only (git-ignored)


def read_seeds(path):
    """Seed handles from the local list; see docs/seed_accounts.example.txt for the format."""
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except FileNotFoundError:
        print(f"NOTE: {path} not found - section 6 (seed accounts) is skipped. It is kept local (git-ignored); "
              f"copy docs/seed_accounts.example.txt to {path} and add the handles.")
        return []
    return [l.strip().lstrip("@") for l in lines if l.strip() and not l.strip().startswith("#")]


SEEDS = read_seeds(SEEDS_FILE)
PUBLIC = {"organisation/media", "public figure"}
os.makedirs(OUT, exist_ok=True)

db = sqlite3.connect(DB)
all_posts = pd.read_sql("SELECT * FROM posts", db)
all_posts["time"] = pd.to_datetime(all_posts["created_at"], utc=True, format="ISO8601")
bot_uris = set(all_posts.loc[all_posts["is_bot_like"] == 1, "uri"])
posts = all_posts[all_posts["is_bot_like"] != 1].copy()
in_window = (posts["time"] >= pd.Timestamp(START, tz="UTC")) & (posts["time"] < pd.Timestamp(END, tz="UTC"))
search = posts[(posts["source"] == "search") & in_window].copy()
relevant = posts[(posts["is_pause_relevant"] == 1) & in_window].copy()
readme = {}                            # file -> list of key-number lines


def save(df, name, lines):
    df.to_csv(f"{OUT}/{name}", index=False, encoding="utf-8-sig")
    readme[name] = lines


# ---------- text helpers ----------
URL = re.compile(r"https?://\S+|www\.\S+|\b[\w-]+(\.[\w-]+)+/\S*", re.I)
MENTION = re.compile(r"@[\w.-]+")
HASHTAG = re.compile(r"#(\w*[A-Za-z]\w*)")    # needs a letter, so "#2" is not a hashtag
WORD = re.compile(r"[a-z][a-z'’-]*[a-z]|[a-z]")
STOP = set("""
a about above after again against all almost also although always am among an and another any anyone anything
are aren't around as at away back be became because become been before being below between both but by can can't
cannot could couldn't did didn't do does doesn't doing don't done down during each either else enough even ever
every everyone everything few for from further get gets getting go goes going gone got had hadn't has hasn't have
haven't having he he'd he'll he's her here here's hers herself him himself his how how's however i i'd i'll i'm
i've if in into is isn't it it's its itself just know let let's like make makes many may maybe me might mine more
most much must mustn't my myself need never new no nor not nothing now of off often oh ok okay on once one only or
other others our ours ourselves out over own per please put quite rather re really right said same say says see
seem seems shall she she'd she'll she's should shouldn't since so some someone something still such sure take than
that that's the their theirs them themselves then there there's these they they'd they'll they're they've thing
things think this those though through thus to too toward towards under until up upon us use used using very via
want wants was wasn't way we we'd we'll we're we've well were weren't what what's whatever when when's where
where's whether which while who who's whom whose why why's will with within without won't would wouldn't yeah yes
yet you you'd you'll you're you've your yours yourself yourselves s t don didn doesn isn wasn aren can't won
lol gonna wanna via amp etc us also yes yeah let's ve ll d m re rt actually already probably otherwise literally lot
""".split())


def hashtags(text):
    return [h.lower() for h in HASHTAG.findall(text or "")]


def words(text):
    text = MENTION.sub(" ", URL.sub(" ", (text or "").lower()))
    text = HASHTAG.sub(" ", text).replace("’", "'")
    return [w.strip("'-") for w in WORD.findall(text) if w.strip("'-") not in STOP and len(w.strip("'-")) >= 2]


def top_counts(series, fn, n):
    c = Counter(x for t in series for x in set(fn(t)))     # count each word once per post
    return c.most_common(n)


# ---------- account types (manual) ----------
types = pd.read_csv(TYPES_FILE) if os.path.exists(TYPES_FILE) else pd.DataFrame(columns=["handle", "account_type"])
type_of = dict(zip(types["handle"], types["account_type"]))
handle_of = all_posts.sort_values("time").drop_duplicates("author_did", keep="last") \
    .set_index("author_did")["author_handle"].to_dict()
posts_per_did = posts.groupby("author_did").size()


def account_type(handle):
    return type_of.get(handle, "individual")


# ---------- network (same method as step6_network.py) ----------
edges_all = pd.read_sql("SELECT * FROM edges", db)
parent_of = all_posts.set_index("uri")["parent_uri"].to_dict()
edges_all = edges_all[edges_all["is_self"] == 0]
edges_all = edges_all[~edges_all["reply_uri"].isin(bot_uris)
                      & ~edges_all["reply_uri"].map(parent_of).isin(bot_uris)]
hf_roots = set(all_posts.loc[all_posts["is_hf_incident"] == 1, "uri"])


def build(edges):
    pairs = edges.apply(lambda r: tuple(sorted([r["source_did"], r["target_did"]])), axis=1)
    G = nx.Graph()
    for (a, b), w in pairs.value_counts().items():
        G.add_edge(a, b, weight=int(w))
    convs = pd.concat([edges[["source_did", "root_uri"]].rename(columns={"source_did": "did"}),
                       edges[["target_did", "root_uri"]].rename(columns={"target_did": "did"})]) \
        .drop_duplicates().groupby("did")["root_uri"].nunique()
    comms = sorted(nx.community.louvain_communities(G, weight="weight", seed=SEED), key=len, reverse=True)
    comm_of = {u: i for i, c in enumerate(comms) for u in c}
    return G, comms, comm_of, convs


networks = {}
for version, edges in [("with Hugging Face", edges_all),
                       ("without Hugging Face", edges_all[~edges_all["root_uri"].isin(hf_roots)])]:
    G, comms, comm_of, convs = build(edges)
    networks[version] = dict(G=G, comms=comms, comm_of=comm_of, convs=convs, edges=edges)

INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
plt.rcParams.update({"font.size": 15, "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2,
                     "ytick.color": INK2, "font.family": "DejaVu Sans"})

# ---------- 1. Volume per week ----------
def per_week(df):
    return df.groupby(df["time"].dt.tz_localize(None).dt.to_period("W-SUN").dt.start_time).size()


weekly = pd.DataFrame({"search_posts": per_week(search),
                       "pause_relevant_posts": per_week(search[search["is_pause_relevant"] == 1])}) \
    .fillna(0).astype(int).rename_axis("week_start").reset_index()
weekly.insert(1, "week_end", (weekly["week_start"] + pd.Timedelta(days=6)).clip(upper=pd.Timestamp("2026-10-31")))
weekly["week_start"] = weekly["week_start"].dt.date
weekly["week_end"] = weekly["week_end"].dt.date
peak = weekly.loc[weekly["search_posts"].idxmax()]
peak_r = weekly.loc[weekly["pause_relevant_posts"].idxmax()]
save(weekly, "volume_per_week.csv", [
    f"{len(weekly)} weeks (Monday-Sunday; last week Oct 26-31 has 6 days)",
    f"search posts: {weekly['search_posts'].sum():,}; of which pause-relevant: {weekly['pause_relevant_posts'].sum():,}",
    f"peak week search posts: {peak['week_start']} with {peak['search_posts']:,}",
    f"peak week pause-relevant: {peak_r['week_start']} with {peak_r['pause_relevant_posts']:,}"])

fig, ax = plt.subplots(figsize=(16, 7), dpi=100)            # 1600 px wide
x = pd.to_datetime(weekly["week_start"])
for col, label, color in [("search_posts", "Search posts", SERIES[0]),
                          ("pause_relevant_posts", "Pause-relevant posts", SERIES[1])]:
    ax.plot(x, weekly[col], color=color, lw=2.5, marker="o", ms=8, mec="white", mew=1.5, label=label)
    ax.annotate(label, (x.iloc[-1], weekly[col].iloc[-1]), xytext=(12, 0), textcoords="offset points",
                va="center", color=INK, fontsize=14)
ax.set_ylabel("Posts per week")
ax.set_xlabel("Week (2026)")
ax.xaxis.set_major_locator(mdates.MonthLocator())
ax.xaxis.set_major_formatter(mdates.DateFormatter("%b"))
ax.xaxis.set_minor_locator(mdates.WeekdayLocator(byweekday=mdates.MO))
ax.set_ylim(bottom=0)
ax.yaxis.set_major_formatter(matplotlib.ticker.StrMethodFormatter("{x:,.0f}"))
ax.grid(axis="y", color=GRID, lw=1)
ax.set_axisbelow(True)
for s in ["top", "right"]:
    ax.spines[s].set_visible(False)
ax.legend(frameon=False, loc="upper left")
fig.tight_layout()
fig.subplots_adjust(right=0.84)
fig.savefig(f"{OUT}/volume_per_week.png", dpi=100)
plt.close(fig)
readme["volume_per_week.png"] = ["line chart of volume_per_week.csv, 1600 px wide, no title"]

# ---------- 2. Category x month ----------
def cat_month(df):
    d = df.assign(category=df["search_category"].str.split(r"\s*\|\s*"), month=df["time"].dt.strftime("%Y-%m")) \
        .explode("category")
    t = pd.crosstab(d["category"], d["month"])
    t.loc["all (unique posts)"] = df.groupby(df["time"].dt.strftime("%Y-%m")).size()
    t["total"] = t.sum(axis=1)
    return t.rename_axis(None, axis=1).rename_axis("category").reset_index()


from search_queries import CATEGORY_NAMES
for name, df in [("category_by_month.csv", search), ("category_by_month_hf.csv", search[search["is_hf_incident"] == 1])]:
    t = cat_month(df)
    t.insert(1, "category_name", t["category"].map(CATEGORY_NAMES).fillna(""))
    months = [c for c in t.columns if c[:4] == "2026"]
    allrow = t[t["category"] == "all (unique posts)"].iloc[0]
    top_month = max(months, key=lambda m: allrow[m])
    save(t, name, [("Hugging Face incident search posts only" if "hf" in name else "all search posts"),
                   f"unique posts: {allrow['total']:,}; busiest month {top_month} ({allrow[top_month]:,})",
                   "per category: " + ", ".join(f"{r.category} {r.total:,}" for r in t.itertuples()
                                                if r.category != "all (unique posts)"),
                   "a post found by several categories is counted in each, so the category rows add up to more"])

# ---------- 3. Network summary + pictures ----------
rows = []
for version, n in networks.items():
    G, comms = n["G"], n["comms"]
    n["degree"] = dict(G.degree())
    n["betweenness"] = nx.betweenness_centrality(G, k=min(500, G.number_of_nodes()), seed=SEED)
    giant = max(nx.connected_components(G), key=len)
    rows.append({"network": version,
                 "conversations": n["edges"]["root_uri"].nunique(),
                 "users": G.number_of_nodes(), "links": G.number_of_edges(),
                 "communities": len(comms), "communities_10plus_users": sum(len(c) >= 10 for c in comms),
                 "largest_communities": " ".join(str(len(c)) for c in comms[:8]),
                 "modularity": round(nx.community.modularity(G, comms, weight="weight"), 3),
                 "users_in_2plus_conversations": int((n["convs"] >= 2).sum()),
                 "share_in_2plus_conversations": round((n["convs"] >= 2).mean(), 3),
                 "largest_connected_group": len(giant)})

    sub = G.subgraph(giant)
    pos = nx.spring_layout(sub, seed=SEED, k=0.15, iterations=60)
    fig, ax = plt.subplots(figsize=(12, 12))
    nx.draw_networkx_edges(sub, pos, ax=ax, alpha=0.08, width=0.4, edge_color="#7a7974")
    grey = [u for u in sub if n["comm_of"][u] >= 8]          # other communities first, the 8 largest on top
    top8 = [u for u in sub if n["comm_of"][u] < 8]
    nx.draw_networkx_nodes(sub, pos, nodelist=grey, ax=ax, node_color="#c3c2bd", alpha=0.6, linewidths=0,
                           node_size=[5 + 3 * sub.degree(u) for u in grey])
    nx.draw_networkx_nodes(sub, pos, nodelist=top8, ax=ax, node_color=[SERIES[n["comm_of"][u]] for u in top8],
                           node_size=[8 + 4 * sub.degree(u) for u in top8], linewidths=0)
    ax.axis("off")
    png = "network.png" if version == "with Hugging Face" else "network_without_hf.png"
    fig.savefig(f"{OUT}/{png}", dpi=200, bbox_inches="tight", transparent=True)
    plt.close(fig)
    readme[png] = [f"{version}: largest connected group ({len(giant):,} users), colour = 8 largest communities (1 blue, 2 orange, 3 aqua, 4 yellow, 5 pink, 6 green, 7 violet, 8 red) "
                   "(grey = others), size = number of contacts; transparent, no title"]
summary = pd.DataFrame(rows)
save(summary, "network_summary.csv", [
    f"{r['network']}: {r['users']:,} users, {r['links']:,} links, {r['communities']} communities "
    f"({r['communities_10plus_users']} with 10+ users), modularity {r['modularity']}, "
    f"{r['users_in_2plus_conversations']:,} users in 2+ conversations ({r['share_in_2plus_conversations']:.0%})"
    for r in rows] + ["replies written by or sent to bot-like posts are left out"])

# ---------- 4. Key accounts (with Hugging Face) ----------
n = networks["with Hugging Face"]
user_no = {}


def shown(did):
    h = handle_of.get(did, "")
    if account_type(h) in PUBLIC:
        return h
    user_no.setdefault(did, f"User {len(user_no) + 1}")
    return user_no[did]


key = []
for measure in ["degree", "betweenness"]:
    vals = n[measure]
    for rank, did in enumerate(sorted(vals, key=lambda d: (-vals[d], d))[:15], 1):
        key.append({"ranking": f"top 15 by {measure}", "rank": rank, "account": shown(did),
                    "account_type": account_type(handle_of.get(did, "")),
                    "degree": n["degree"][did], "betweenness": round(n["betweenness"][did], 4),
                    "posts": int(posts_per_did.get(did, 0)), "community": n["comm_of"][did] + 1})
key = pd.DataFrame(key)
both = key.groupby("account")["ranking"].nunique()
save(key, "key_accounts.csv", [
    "network with Hugging Face; community 1 = largest; posts = non-bot posts in our data",
    "account types: " + ", ".join(f"{k} {v}" for k, v in key.drop_duplicates("account")["account_type"]
                                  .value_counts().items()) + f" ({key['account'].nunique()} different accounts)",
    f"in both lists: {', '.join(both[both == 2].index)}",
    "individuals are shown as User 1, User 2 ... (same number in both lists)"])

# ---------- 5. Communities ----------
member_posts = posts.assign(community=posts["author_did"].map(n["comm_of"]))
crow = []
for i, c in enumerate(n["comms"][:8]):
    p = member_posts[member_posts["community"] == i]
    public = [d for d in sorted(c, key=lambda d: -n["degree"][d]) if account_type(handle_of.get(d, "")) in PUBLIC][:3]
    crow.append({"community": i + 1, "users": len(c), "posts": len(p),
                 "hf_incident_share": round(p["is_hf_incident"].mean(), 2) if len(p) else 0,
                 "pause_relevant_share": round(p["is_pause_relevant"].mean(), 2) if len(p) else 0,
                 "top_10_words": ", ".join(w for w, _ in top_counts(p["text"], words, 10)),
                 "top_5_hashtags": ", ".join("#" + h for h, _ in top_counts(p["text"], hashtags, 5)),
                 "top_public_accounts": ", ".join(f"{handle_of[d]} ({n['degree'][d]})" for d in public)})
comm_df = pd.DataFrame(crow)
save(comm_df, "communities.csv", [
    "8 largest communities of the network with Hugging Face; words and hashtags from their members' posts",
    "sizes: " + ", ".join(str(s) for s in comm_df["users"]),
    "top_public_accounts = most connected organisation/media or public-figure accounts (degree in brackets)"])

# ---------- 6. Seed accounts ----------
edges_seed = pd.read_sql("SELECT * FROM edges WHERE is_self = 0", db)
srow = []
for s in SEEDS:
    dids = set(all_posts.loc[all_posts["author_handle"] == s, "author_did"])
    mention = re.compile(r"@" + re.escape(s) + r"\b", re.I)
    did = next(iter(dids), None)
    srow.append({"account": s, "in_data": bool(dids),
                 "posts": int(all_posts["author_did"].isin(dids).sum()),
                 "replies_received": int(edges_seed["target_did"].isin(dids).sum()),
                 "replies_written": int(edges_seed["source_did"].isin(dids).sum()),
                 "mentioned_in_posts": int(all_posts["text"].fillna("").str.contains(mention).sum()),
                 "community": (n["comm_of"][did] + 1) if did in n["comm_of"] else "not in network"})
seed_df = pd.DataFrame(srow)
save(seed_df, "seed_accounts.csv", [
    f"{r.account}: {'in data' if r.in_data else 'NOT in data'}, {r.posts} posts, {r.replies_received} replies "
    f"received, mentioned in {r.mentioned_in_posts} posts, community {r.community}" for r in seed_df.itertuples()]
    + ["counts include bot-like posts (none of these accounts is bot-like)"])

# ---------- 7. Hashtags and words in pause-relevant posts ----------
tags = pd.DataFrame(top_counts(relevant["text"], hashtags, 20), columns=["hashtag", "posts"])
tags["hashtag"] = "#" + tags["hashtag"]
save(tags, "top_hashtags_relevant.csv", [
    f"{len(relevant):,} pause-relevant posts, {(relevant['text'].map(hashtags).str.len() > 0).sum():,} with a hashtag",
    "top 5: " + ", ".join(f"{r.hashtag} {r.posts}" for r in tags.head(5).itertuples())])
wrd = pd.DataFrame(top_counts(relevant["text"], words, 30), columns=["word", "posts"])
save(wrd, "top_words_relevant.csv", [
    f"{len(relevant):,} pause-relevant posts; posts = number of posts that contain the word",
    "top 10: " + ", ".join(f"{r.word} {r.posts:,}" for r in wrd.head(10).itertuples())])

# ---------- 8. README ----------
excluded = len(all_posts) - len(posts)
lines = ["PRESENTATION DATA - Pause or Proceed? The AI pause debate on Bluesky (June-October 2026)",
         f"Made by make_presentation_data.py from {DB} on {pd.Timestamp.now():%Y-%m-%d}.",
         f"Bot-like posts left out: {excluded:,} of {len(all_posts):,} (is_bot_like = 1), unless a file says otherwise.",
         "Do not share outside the course: individual users are anonymised (User 1, User 2 ...);",
         "account types in account_types.csv were set by hand and should be checked by the team.", ""]
readme["account_types.csv"] = ["manual list of organisation/media and public-figure accounts; "
                               f"{len(types)} accounts; every other account counts as an individual"]
for f in sorted(os.listdir(OUT)):
    if f == "README.txt":
        continue
    lines.append(f)
    lines += ["    " + l for l in readme.get(f, ["(no notes)"])]
with open(f"{OUT}/README.txt", "w", encoding="utf-8") as fh:
    fh.write("\n".join(lines) + "\n")
print("\n".join(lines))
