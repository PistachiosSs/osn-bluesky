"""
Sample findings for the status meeting: a 1,000-post sample of pause-relevant posts, labelled with LOCAL models,
plus the reply network of the pause debate only. No post text is sent to any online service.

Input : bluesky_pause_2026-06-01_2026-11-01.db, coding/round2/human_labels.csv, codebook_v3_2.md,
        presentation_data/account_types.csv
Output: findings/
Run   : python make_sample_findings.py sample     (Step 2: draw the sample, seed 42)
        python make_sample_findings.py network    (Step 5: pause-only reply network)
        python make_sample_findings.py label      (Step 3: local models; needs torch, transformers, setfit)
        python make_sample_findings.py results    (Step 4: periods.csv, overall.csv, examples_private.csv)
        python make_sample_findings.py all
Bots are left out exactly as in make_presentation_data.py: posts with is_bot_like = 1, and replies written by
or sent to such posts.
"""
import os
import re
import sqlite3
import sys
from collections import Counter

import numpy as np
import pandas as pd

DB = "bluesky_pause_2026-06-01_2026-11-01.db"
HUMAN = "coding/round2/human_labels.csv"
TYPES_FILE = "presentation_data/account_types.csv"
OUT = "findings"
SEED = 42
PER_PERIOD = 200
START, END = "2026-06-01", "2026-11-01"
PERIODS = [   # (code, name, first day, last day) - all other days are "Baseline"
    ("W1", "Anthropic pause call", "2026-06-01", "2026-06-14"),
    ("W2", "Hugging Face breach", "2026-07-20", "2026-08-02"),
    ("W3", "Amodei slow-down essay", "2026-09-07", "2026-09-20"),
    ("W4", "Sanders ban bill", "2026-09-21", "2026-10-04"),
]
BASELINE = "Baseline"
PERIOD_ORDER = [p[0] for p in PERIODS] + [BASELINE]
PERIOD_NAME = {p[0]: p[1] for p in PERIODS} | {BASELINE: "all other days"}
PUBLIC = {"organisation/media", "public figure"}
os.makedirs(OUT, exist_ok=True)

# ---------- data (same bot rule and time window as make_presentation_data.py) ----------
db = sqlite3.connect(DB)
all_posts = pd.read_sql("SELECT * FROM posts", db)
all_posts["time"] = pd.to_datetime(all_posts["created_at"], utc=True, format="ISO8601")
bot_uris = set(all_posts.loc[all_posts["is_bot_like"] == 1, "uri"])
in_window = (all_posts["time"] >= pd.Timestamp(START, tz="UTC")) & (all_posts["time"] < pd.Timestamp(END, tz="UTC"))
posts = all_posts[(all_posts["is_bot_like"] != 1) & in_window].copy()
relevant = posts[posts["is_pause_relevant"] == 1].copy()

types = pd.read_csv(TYPES_FILE)
type_of = dict(zip(types["handle"], types["account_type"]))
handle_of = all_posts.sort_values("time").drop_duplicates("author_did", keep="last") \
    .set_index("author_did")["author_handle"].to_dict()


def account_type(handle):
    return type_of.get(handle, "individual")


def period_of(ts):
    day = ts.strftime("%Y-%m-%d")
    for code, _, first, last in PERIODS:
        if first <= day <= last:
            return code
    return BASELINE


relevant["period"] = relevant["time"].map(period_of)

# ---------- text helpers (same rules as make_presentation_data.py) ----------
URL = re.compile(r"https?://\S+|www\.\S+|\b[\w-]+(\.[\w-]+)+/\S*", re.I)
MENTION = re.compile(r"@[\w.-]+")
HASHTAG = re.compile(r"#(\w*[A-Za-z]\w*)")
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


def top_hashtags(texts, n=5):
    c = Counter(h for t in texts for h in set(hashtags(t)))
    return ", ".join(f"#{h}" for h, _ in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))[:n])   # ties: a-z


def distinctive_words(groups, n=15, min_count=3):
    """Weighted log-odds with an informative Dirichlet prior (Monroe et al. 2008): each group vs all others.
    groups: {name: list of texts}. Returns {name: [(word, z), ...]}."""
    counts = {g: Counter(w for t in texts for w in words(t)) for g, texts in groups.items()}
    total = sum(counts.values(), Counter())
    a0 = sum(total.values())
    out = {}
    for g, c in counts.items():
        rest = total - c
        n_i, n_j = sum(c.values()), sum(rest.values())
        scores = []
        for w, a in total.items():
            if c[w] < min_count:
                continue
            yi, yj = c[w], rest[w]
            d = (np.log((yi + a) / (n_i + a0 - yi - a)) - np.log((yj + a) / (n_j + a0 - yj - a)))
            scores.append((w, d / np.sqrt(1 / (yi + a) + 1 / (yj + a))))
        out[g] = sorted(scores, key=lambda s: -s[1])[:n]
    return out


def model_text(row):
    """Input for the models: post text + link card text."""
    return " ".join(x for x in [row.get("text") or "", row.get("link_text") or ""] if x).strip()


# ---------- Step 2: sample ----------
def make_sample():
    human = pd.read_csv(HUMAN)
    pool = relevant[~relevant["uri"].isin(set(human["uri"]))]
    totals = relevant.groupby("period").size().reindex(PERIOD_ORDER, fill_value=0)
    pools = pool.groupby("period").size().reindex(PERIOD_ORDER, fill_value=0)
    parts = []
    for code in PERIOD_ORDER:
        g = pool[pool["period"] == code]
        parts.append(g.sample(n=min(PER_PERIOD, len(g)), random_state=SEED) if len(g) else g)
    s = pd.concat(parts).sort_values(["period", "time"])
    s = s.assign(post_id=[f"S{i:04d}" for i in range(1, len(s) + 1)],
                 period_total=s["period"].map(totals), period_pool=s["period"].map(pools))
    s[["post_id", "uri", "period", "created_at", "period_total", "period_pool"]] \
        .to_csv(f"{OUT}/sample_ids.csv", index=False, encoding="utf-8-sig")
    t = pd.DataFrame({"period": PERIOD_ORDER, "name": [PERIOD_NAME[p] for p in PERIOD_ORDER],
                      "dates": [f"{a} to {b}" for _, _, a, b in PERIODS] + ["all other days"],
                      "relevant_posts_total": totals.values, "pool_without_human_labelled": pools.values,
                      "sampled": s.groupby("period").size().reindex(PERIOD_ORDER, fill_value=0).values})
    t["weight"] = (t["relevant_posts_total"] / t["relevant_posts_total"].sum()).round(4)
    t.to_csv(f"{OUT}/period_totals.csv", index=False, encoding="utf-8-sig")
    print(t.to_string(index=False))
    print(f"\nSample: {len(s)} posts; {len(relevant):,} relevant posts, {len(relevant) - len(pool)} human-labelled left out")


# ---------- Step 5: pause-only network ----------
def make_network():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import networkx as nx

    edges = pd.read_sql("SELECT * FROM edges", db)
    parent_of = all_posts.set_index("uri")["parent_uri"].to_dict()
    edges = edges[edges["is_self"] == 0]
    edges = edges[~edges["reply_uri"].isin(bot_uris) & ~edges["reply_uri"].map(parent_of).isin(bot_uris)]
    relevant_roots = set(all_posts.loc[all_posts["is_pause_relevant"] == 1, "uri"])
    edges = edges[edges["root_uri"].isin(relevant_roots)]

    pairs = edges.apply(lambda r: tuple(sorted([r["source_did"], r["target_did"]])), axis=1)
    G = nx.Graph()
    for (a, b), w in pairs.value_counts().items():
        G.add_edge(a, b, weight=int(w))
    convs = pd.concat([edges[["source_did", "root_uri"]].rename(columns={"source_did": "did"}),
                       edges[["target_did", "root_uri"]].rename(columns={"target_did": "did"})]) \
        .drop_duplicates().groupby("did")["root_uri"].nunique()
    comms = sorted(nx.community.louvain_communities(G, weight="weight", seed=SEED), key=len, reverse=True)
    comm_of = {u: i for i, c in enumerate(comms) for u in c}
    degree = dict(G.degree())
    betweenness = nx.betweenness_centrality(G, k=min(500, G.number_of_nodes()), seed=SEED)
    giant = max(nx.connected_components(G), key=len)

    user_no = {}

    def shown(did):
        h = handle_of.get(did, "")
        if account_type(h) in PUBLIC:
            return h
        user_no.setdefault(did, f"User {len(user_no) + 1}")
        return user_no[did]

    rows = [("conversations (root post pause-relevant)", edges["root_uri"].nunique()),
            ("users", G.number_of_nodes()), ("links", G.number_of_edges()),
            ("communities", len(comms)), ("communities with 10+ users", sum(len(c) >= 10 for c in comms)),
            ("largest communities", " ".join(str(len(c)) for c in comms[:8])),
            ("modularity", round(nx.community.modularity(G, comms, weight="weight"), 3)),
            ("users in 2+ conversations", int((convs >= 2).sum())),
            ("share of users in 2+ conversations", round((convs >= 2).mean(), 3)),
            ("largest connected group", len(giant))]
    summary = pd.DataFrame(rows, columns=["measure", "value"]).assign(rank="", account="", account_type="",
                                                                        degree="", betweenness="", community="")
    top = []
    for measure, vals in [("degree", degree), ("betweenness", betweenness)]:
        for rank, d in enumerate(sorted(vals, key=lambda x: (-vals[x], x))[:10], 1):
            top.append({"measure": f"top 10 by {measure}", "value": "", "rank": rank, "account": shown(d),
                        "account_type": account_type(handle_of.get(d, "")), "degree": degree[d],
                        "betweenness": round(betweenness[d], 4), "community": comm_of[d] + 1})
    pd.concat([summary, pd.DataFrame(top)]).to_csv(f"{OUT}/network_pause_only.csv", index=False,
                                                    encoding="utf-8-sig")
    print(summary[["measure", "value"]].to_string(index=False))

    # communities: posts by members inside the pause-only conversations
    conv_roots = set(edges["root_uri"])
    conv_posts = posts[posts["root_uri"].isin(conv_roots) | posts["uri"].isin(conv_roots)].copy()
    conv_posts["community"] = conv_posts["author_did"].map(comm_of)
    sample = pd.read_csv(f"{OUT}/sample_ids.csv") if os.path.exists(f"{OUT}/sample_ids.csv") else None
    labels = pd.read_csv(f"{OUT}/sample_labels.csv") if os.path.exists(f"{OUT}/sample_labels.csv") else None
    six = list(range(min(6, len(comms))))
    dist = distinctive_words({i: conv_posts.loc[conv_posts["community"] == i, "text"].tolist() for i in six})
    crow = []
    for i in six:
        p = conv_posts[conv_posts["community"] == i]
        tops = sorted(comms[i], key=lambda d: (-degree[d], d))[:3]
        row = {"community": i + 1, "users": len(comms[i]), "posts": len(p),
               "distinctive_words": ", ".join(w for w, _ in dist[i][:15]),
               "top_hashtags": top_hashtags(p["text"]),
               "top_3_accounts": ", ".join(f"{shown(d)} ({account_type(handle_of.get(d, ''))}, degree {degree[d]})"
                                           for d in tops),
               "first_post": p["time"].min().strftime("%Y-%m-%d") if len(p) else "",
               "last_post": p["time"].max().strftime("%Y-%m-%d") if len(p) else ""}
        if sample is not None:
            in_sample = p["uri"].isin(set(sample["uri"]))
            row["sample_posts"] = int(in_sample.sum())
            row["share_in_sample"] = round(in_sample.mean(), 3) if len(p) else 0
            if labels is not None and in_sample.any():
                lab = labels.merge(sample[["post_id", "uri"]], on="post_id")
                st = lab[lab["uri"].isin(set(p["uri"]))]["stance"].value_counts(normalize=True)
                for k, v in st.items():
                    row[f"stance_{k}"] = round(v, 2)
        crow.append(row)
    crow = pd.DataFrame(crow)
    crow[[c for c in crow.columns if c.startswith("stance_")]] = crow[[c for c in crow.columns if c.startswith("stance_")]].fillna(0)
    crow.to_csv(f"{OUT}/communities_pause_only.csv", index=False, encoding="utf-8-sig")

    series = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
    sub = G.subgraph(giant)
    pos = nx.spring_layout(sub, seed=SEED, k=0.15, iterations=60)
    fig, ax = plt.subplots(figsize=(12, 12))
    nx.draw_networkx_edges(sub, pos, ax=ax, alpha=0.08, width=0.4, edge_color="#7a7974")
    grey = [u for u in sub if comm_of[u] >= 8]
    top8 = [u for u in sub if comm_of[u] < 8]
    nx.draw_networkx_nodes(sub, pos, nodelist=grey, ax=ax, node_color="#c3c2bd", alpha=0.6, linewidths=0,
                           node_size=[5 + 3 * sub.degree(u) for u in grey])
    nx.draw_networkx_nodes(sub, pos, nodelist=top8, ax=ax, node_color=[series[comm_of[u]] for u in top8],
                           node_size=[8 + 4 * sub.degree(u) for u in top8], linewidths=0)
    ax.axis("off")
    fig.savefig(f"{OUT}/network_pause_only.png", dpi=200, bbox_inches="tight", transparent=True)
    plt.close(fig)


# ---------- Step 3: label with local models ----------
NLI_MODEL = "MoritzLaurer/deberta-v3-base-zeroshot-v2.0"
SETFIT_BODY = "sentence-transformers/paraphrase-mpnet-base-v2"
EMOTION_MODEL = "j-hartmann/emotion-english-distilroberta-base"
TONE_MODEL = "cardiffnlp/twitter-roberta-base-sentiment-latest"
CACHE = f"{OUT}/cache"
STANCES = ["pro-pause", "anti-pause", "mixed", "unclear"]
STANCE_HYPOTHESES = {     # written from codebook_v3_2.md, section 2
    "pro-pause": "The author wants the development of advanced AI to be paused, slowed down, banned or strictly limited.",
    "anti-pause": "The author wants AI development to continue or speed up, or says a pause is wrong, harmful or impossible.",
    "mixed": "The author gives clear arguments both for and against pausing AI development.",
    "unclear": "The author does not state their own position on pausing AI development.",
}
ARGUMENT_HYPOTHESES = {   # codebook_v3_2.md, section 3 (A0 "other" has no positive description, so it is not a candidate)
    "A1": "This text is about existential or catastrophic risk from AI: extinction, humanity losing control, superintelligence.",
    "A2": "This text is about AI safety and testing: a specific incident, missing evaluations, a security failure or a rushed release.",
    "A3": "This text is about harms of AI today: jobs, misinformation, bias, energy use or concentration of power.",
    "A4": "This text is about laws and treaties: AI regulation, an international treaty, a ban bill or enforcement.",
    "A5": "This text is about competition and geopolitics: the AI race with China, national security, others won't stop.",
    "A6": "This text is about the innovation and benefits of AI: progress, medicine, growth, regulation kills innovation.",
    "A7": "This text says an AI pause is unrealistic, unenforceable, fearmongering or hype.",
    "A8": "This text is about distrust of AI companies or leaders: lobbying, hypocrisy, self-interest.",
    "A9": "This text is about organising for an AI pause: campaigns, coalitions, protests or sign-ups.",
    "none": "This text gives no reason at all.",
}
THREE_WAY = {"pro-pause": "pro", "anti-pause": "anti", "mixed": "no clear side", "unclear": "no clear side"}


def cached(name, uris, compute):
    """Model outputs are stored per uri in findings/cache/<name>.csv, so a rerun only scores new posts."""
    os.makedirs(CACHE, exist_ok=True)
    path = f"{CACHE}/{name}.csv"
    old = pd.read_csv(path) if os.path.exists(path) else pd.DataFrame(columns=["uri"])
    todo = [u for u in dict.fromkeys(uris) if u not in set(old["uri"])]
    if todo:
        new = compute(todo)
        old = pd.concat([old, new], ignore_index=True)
        old.to_csv(path, index=False, encoding="utf-8-sig")
    return old.set_index("uri").loc[list(uris)].reset_index()


def text_of(uris):
    t = all_posts.set_index("uri").loc[uris]
    return [model_text(r) for _, r in t.iterrows()]


def zero_shot(name, hypotheses, uris):
    def compute(todo):
        import torch
        from transformers import pipeline
        clf = pipeline("zero-shot-classification", model=NLI_MODEL, device=-1, dtype=torch.float32)
        labels = list(hypotheses.values())
        code_of = {v: k for k, v in hypotheses.items()}
        rows = []
        for u, out in zip(todo, clf(text_of(todo), candidate_labels=labels, hypothesis_template="{}",
                                    multi_label=False, batch_size=16, truncation=True)):
            rows.append({"uri": u, "label": code_of[out["labels"][0]], "score": round(out["scores"][0], 4)}
                        | {f"p_{code_of[l]}": round(s, 4) for l, s in zip(out["labels"], out["scores"])})
            if len(rows) % 100 == 0:
                print(f"    {name}: {len(rows)}/{len(todo)}", flush=True)
        return pd.DataFrame(rows)
    return cached(name, uris, compute)


def classify(name, model, uris):
    def compute(todo):
        import torch
        from transformers import pipeline
        clf = pipeline("text-classification", model=model, device=-1, top_k=1, dtype=torch.float32)
        outs = clf(text_of(todo), batch_size=32, truncation=True, max_length=512)
        return pd.DataFrame([{"uri": u, "label": o[0]["label"].lower(), "score": round(o[0]["score"], 4)}
                             for u, o in zip(todo, outs)])
    return cached(name, uris, compute)


def scores(method, task, truth, pred, labels):
    from sklearn.metrics import accuracy_score, cohen_kappa_score, confusion_matrix, f1_score
    cm = confusion_matrix(truth, pred, labels=labels)
    return {"method": method, "task": task, "n": len(truth),
            "accuracy": round(accuracy_score(truth, pred), 3),
            "macro_f1": round(f1_score(truth, pred, labels=sorted(set(truth)), average="macro", zero_division=0), 3),
            "kappa": round(cohen_kappa_score(truth, pred), 3),
            "labels": " | ".join(labels),
            "confusion_matrix (rows = human, columns = model)": " / ".join(" ".join(str(x) for x in r) for r in cm)}


def setfit_cv(texts, labels, folds=5):
    """5-fold cross-validated SetFit predictions for the human-labelled posts."""
    from sklearn.model_selection import StratifiedKFold
    pred = [None] * len(texts)
    for k, (tr, te) in enumerate(StratifiedKFold(folds, shuffle=True, random_state=SEED).split(texts, labels), 1):
        model = setfit_train([texts[i] for i in tr], [labels[i] for i in tr])
        for i, p in zip(te, model.predict([texts[i] for i in te])):
            pred[i] = str(p)
        print(f"    SetFit fold {k}/{folds} done", flush=True)
    return pred


def setfit_train(texts, labels):
    from datasets import Dataset
    from setfit import SetFitModel, Trainer, TrainingArguments
    model = SetFitModel.from_pretrained(SETFIT_BODY)
    model.model_body.max_seq_length = 256        # posts + link text are short; keeps training fast on CPU
    args = TrainingArguments(batch_size=16, num_epochs=1, num_iterations=20, seed=SEED, report_to="none")
    Trainer(model=model, args=args, train_dataset=Dataset.from_dict({"text": texts, "label": labels})).train()
    return model


def make_labels():
    import torch
    # Physical cores only: using the hyperthreads too made SetFit training ~20x slower on this CPU.
    torch.set_num_threads(max(1, (os.cpu_count() or 2) // 2))
    human = pd.read_csv(HUMAN)
    rel = human[human["human_relevance"] == "yes"].reset_index(drop=True)
    sample = pd.read_csv(f"{OUT}/sample_ids.csv")
    truth = rel["human_stance"].tolist()
    val = []

    print("Stance (a): zero-shot NLI")
    zs_val = zero_shot("stance_nli", STANCE_HYPOTHESES, rel["uri"].tolist())
    val.append(scores("zero-shot NLI (deberta-v3-base)", "stance 4-way", truth, zs_val["label"].tolist(), STANCES))

    print("Stance (b): SetFit, 5-fold cross-validation on the human labels")
    cv_path = f"{CACHE}/stance_setfit_cv.csv"
    if os.path.exists(cv_path):
        sf_pred = pd.read_csv(cv_path)["pred"].tolist()
    else:
        sf_pred = setfit_cv(text_of(rel["uri"].tolist()), truth)
        pd.DataFrame({"uri": rel["uri"], "pred": sf_pred}).to_csv(cv_path, index=False)
    val.append(scores("SetFit (5-fold CV)", "stance 4-way", truth, sf_pred, STANCES))

    three = [THREE_WAY[t] for t in truth]
    for method, pred in [("zero-shot NLI (deberta-v3-base)", zs_val["label"]), ("SetFit (5-fold CV)", sf_pred)]:
        val.append(scores(method, "stance 3-way", three, [THREE_WAY[p] for p in pred],
                          ["pro", "anti", "no clear side"]))

    # choose: best macro-F1; the 3-way version only when the 4-way is weak (< 0.5) and 3-way is clearly better
    v = pd.DataFrame(val)
    best4 = v[v["task"] == "stance 4-way"].sort_values("macro_f1", ascending=False).iloc[0]
    best3 = v[v["task"] == "stance 3-way"].sort_values("macro_f1", ascending=False).iloc[0]
    use = best3 if best4["macro_f1"] < 0.5 and best3["macro_f1"] >= best4["macro_f1"] + 0.1 else best4
    print(f"  chosen for stance: {use['method']}, {use['task']} (macro-F1 {use['macro_f1']})")

    uris = sample["uri"].tolist()
    if use["method"].startswith("SetFit"):
        print("  training SetFit on all human labels for the sample")
        model = setfit_train(text_of(rel["uri"].tolist()), truth)
        probs = model.predict_proba(text_of(uris)).numpy()
        classes = [str(c) for c in model.model_head.classes_]
        stance = [classes[i] for i in probs.argmax(1)]
        stance_score = probs.max(1).round(4)
    else:
        z = zero_shot("stance_nli", STANCE_HYPOTHESES, uris)
        stance, stance_score = z["label"].tolist(), z["score"].tolist()
    if use["task"] == "stance 3-way":
        stance = [THREE_WAY[s] for s in stance]

    print("Argument: zero-shot NLI")
    arg_val = zero_shot("argument_nli", ARGUMENT_HYPOTHESES, rel["uri"].tolist())
    arg_scores = scores("zero-shot NLI (deberta-v3-base)", "argument", rel["human_argument"].tolist(),
                        arg_val["label"].tolist(), list(ARGUMENT_HYPOTHESES) + ["A0"])
    val.append(arg_scores)
    keep_argument = arg_scores["macro_f1"] >= 0.4
    argument = zero_shot("argument_nli", ARGUMENT_HYPOTHESES, uris)["label"].tolist() if keep_argument \
        else ["(not kept)"] * len(uris)

    print("Emotion and tone")
    emotion = classify("emotion", EMOTION_MODEL, uris)
    tone = classify("tone", TONE_MODEL, uris)

    v = pd.DataFrame(val)
    v["used"] = ""
    v.loc[(v["method"] == use["method"]) & (v["task"] == use["task"]), "used"] = "yes (stance)"
    v.loc[v["task"] == "argument", "used"] = "yes" if keep_argument else "no (macro-F1 < 0.4)"
    v.to_csv(f"{OUT}/validation.csv", index=False, encoding="utf-8-sig")
    print(v[["method", "task", "n", "accuracy", "macro_f1", "kappa", "used"]].to_string(index=False))

    labels = pd.DataFrame({"post_id": sample["post_id"], "period": sample["period"], "stance": stance,
                           "stance_score": stance_score, "emotion": emotion["label"].values,
                           "emotion_score": emotion["score"].values, "tone": tone["label"].values,
                           "tone_score": tone["score"].values, "argument": argument})
    labels.to_csv(f"{OUT}/sample_labels.csv", index=False, encoding="utf-8-sig")
    print(f"Saved {OUT}/sample_labels.csv ({len(labels)} posts)")


# ---------- Step 4: results ----------
def shares(series, prefix):
    s = series.value_counts(normalize=True)
    return {f"{prefix}_{k}": round(v, 3) for k, v in s.items()}


def make_results():
    sample = pd.read_csv(f"{OUT}/sample_ids.csv")
    labels = pd.read_csv(f"{OUT}/sample_labels.csv").merge(sample[["post_id", "uri", "created_at"]], on="post_id")
    totals = pd.read_csv(f"{OUT}/period_totals.csv").set_index("period")
    keep_argument = not (labels["argument"] == "(not kept)").all()
    dist = distinctive_words({p: relevant.loc[relevant["period"] == p, "text"].tolist() for p in PERIOD_ORDER})

    rows = []
    for p in PERIOD_ORDER:
        g = labels[labels["period"] == p]
        row = {"period": p, "name": PERIOD_NAME[p], "relevant_posts_total": int(totals.loc[p, "relevant_posts_total"]),
               "n_sample": len(g)}
        row |= shares(g["stance"], "stance") | shares(g["emotion"], "emotion") | shares(g["tone"], "tone")
        row["top_3_arguments"] = ", ".join(f"{a} ({c})" for a, c in g["argument"].value_counts().head(3).items()) \
            if keep_argument else "(argument model not kept)"
        row["top_5_hashtags (all relevant posts)"] = top_hashtags(relevant.loc[relevant["period"] == p, "text"])
        row["distinctive_words (all relevant posts)"] = ", ".join(w for w, _ in dist[p])
        rows.append(row)
    per = pd.DataFrame(rows)
    lead = ["period", "name", "relevant_posts_total", "n_sample"]
    tail = ["top_3_arguments", "top_5_hashtags (all relevant posts)", "distinctive_words (all relevant posts)"]
    mid = sorted(c for c in per.columns if c not in lead + tail)
    per = per[lead + mid + tail]
    per[mid] = per[mid].fillna(0)
    per.to_csv(f"{OUT}/periods.csv", index=False, encoding="utf-8-sig")

    # overall: weighted by each period's true number of relevant posts, stratified bootstrap
    w = (totals["relevant_posts_total"] / totals["relevant_posts_total"].sum()).to_dict()
    rng = np.random.default_rng(SEED)
    by_period = {p: labels[labels["period"] == p].reset_index(drop=True) for p in PERIOD_ORDER}
    out = []
    for var in ["stance", "emotion", "tone"]:
        cats = sorted(labels[var].unique())

        def weighted(frames):
            return {c: sum(w[p] * (f[var] == c).mean() for p, f in frames.items()) for c in cats}
        point = weighted(by_period)
        boots = []
        for _ in range(1000):
            boots.append(weighted({p: f.iloc[rng.integers(0, len(f), len(f))] for p, f in by_period.items()}))
        boots = pd.DataFrame(boots)
        for c in cats:
            out.append({"variable": var, "category": c, "weighted_share": round(point[c], 3),
                        "ci95_low": round(boots[c].quantile(0.025), 3), "ci95_high": round(boots[c].quantile(0.975), 3),
                        "unweighted_share": round((labels[var] == c).mean(), 3)})
    pd.DataFrame(out).to_csv(f"{OUT}/overall.csv", index=False, encoding="utf-8-sig")

    # examples for the team only
    text = all_posts.set_index("uri")
    ex = pd.concat(labels[labels["period"] == p].sample(n=min(5, (labels["period"] == p).sum()), random_state=SEED)
                   for p in PERIOD_ORDER)
    ex = ex.assign(text=ex["uri"].map(text["text"]), link_text=ex["uri"].map(text["link_text"]))
    ex[["post_id", "period", "created_at", "stance", "stance_score", "emotion", "tone", "argument", "text",
        "link_text", "uri"]].to_csv(f"{OUT}/examples_private.csv", index=False, encoding="utf-8-sig")
    print(per[lead + [c for c in mid if c.startswith("stance")]].to_string(index=False))
    print(pd.DataFrame(out).to_string(index=False))


if __name__ == "__main__":
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"
    if stage in ("sample", "all"):
        make_sample()
    if stage in ("label", "all"):
        make_labels()
    if stage in ("results", "all"):
        make_results()
    if stage in ("network", "all"):      # after "label", so communities get the stance shares
        make_network()
