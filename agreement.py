"""
Round 4 inter-coder agreement (and, later, Qwen vs. the final labels).

Coders: Huzaifa and Usama (2 independent coders). round4_ibad.xlsx is left untouched and NOT used in this round.
Reads coding/round4/round4_huzaifa.xlsx and round4_usama.xlsx (sheet "Coding": id, relevant, stance, notes) and
writes coding/round4/agreement_report.md and coding/round4/disagreements.xlsx.

Statistics: Cohen's kappa (TWO raters: Huzaifa vs. Usama) with n, percent agreement and the Landis & Koch (1977)
band, for
  (a) relevance (yes/no) on all posts,
  (b) stance on the posts BOTH coders marked relevant,
  (c) combined label (not relevant / supports / opposes / mixed / no clear stance) on all posts.

Run   : python agreement.py            agreement + disagreements.xlsx
        python agreement.py --score    also score Qwen (qwen_labels.csv) against the final labels: agreed labels
                                       + final_relevant / final_stance filled in disagreements.xlsx
        --dir <folder>                 read/write another folder (for testing)
"""
import os
import sys

import numpy as np
import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from sklearn.metrics import accuracy_score, cohen_kappa_score, confusion_matrix, f1_score

DIR = sys.argv[sys.argv.index("--dir") + 1] if "--dir" in sys.argv else "coding/round4"
CODERS = {"Huzaifa": "round4_huzaifa.xlsx", "Usama": "round4_usama.xlsx"}     # Ibad's sheet not used
X, Y = CODERS
STANCES = ["supports", "opposes", "mixed", "no clear stance"]
COMBINED = ["not relevant"] + STANCES
REPORT = f"{DIR}/agreement_report.md"
DISAGREE = f"{DIR}/disagreements.xlsx"
TEMPLATE = f"{DIR}/round4_template.xlsx"
KEY = f"{DIR}/round4_key.csv"
QWEN = f"{DIR}/qwen_labels.csv"
md = []                                        # report lines


def band(k):
    """Landis & Koch (1977)."""
    if k is None or np.isnan(k):
        return "undefined"
    k = round(float(k), 2)                     # bands are defined on two decimals (0.40 = fair, 0.41 = moderate)
    return ("poor (< 0)" if k < 0 else "slight (0.00-0.20)" if k <= 0.20 else "fair (0.21-0.40)" if k <= 0.40
            else "moderate (0.41-0.60)" if k <= 0.60 else "substantial (0.61-0.80)" if k <= 0.80
            else "almost perfect (0.81-1.00)")


def fmt(k):
    return "undefined" if k is None or np.isnan(k) else f"{k:.3f}"


def cohen(a, b):
    """Cohen's kappa for two raters; NaN when it is undefined (both raters use one and the same category)."""
    if len(a) == 0 or (len(set(a) | set(b)) < 2):
        return float("nan")
    return cohen_kappa_score(a, b)


def table(df, cols=None):
    cols = cols or list(df.columns)
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    out += ["| " + " | ".join(str(v) for v in row) + " |" for row in df[cols].itertuples(index=False)]
    return out


def read_sheet(path):
    ws = load_workbook(path, read_only=True)["Coding"]
    rows = list(ws.iter_rows(values_only=True))
    df = pd.DataFrame(rows[1:], columns=rows[0])[["id", "relevant", "stance", "notes"]].dropna(subset=["id"])
    for c in ["relevant", "stance"]:
        df[c] = df[c].fillna("").astype(str).str.strip().str.lower()
    df["notes"] = df["notes"].fillna("").astype(str).str.strip()
    return df.set_index("id")


def combined(rel, stance):
    if rel == "no":
        return "not relevant"
    if rel == "yes":
        return stance if stance in STANCES else "STANCE MISSING"
    return ""                                  # relevance not coded


# ---------------------------------------------------------------- agreement
sheets = {c: read_sheet(f"{DIR}/{f}") for c, f in CODERS.items()}
ids = sheets[X].index
md += ["# Round 4 - inter-coder agreement", "",
       "Coders: Huzaifa and Usama (2 independent coders); Ibad's sheet not used in this round.", "",
       f"Sheets: {', '.join(CODERS.values())} ({len(ids)} posts each).", ""]

# data checks
checks = []
for c, s in sheets.items():
    checks.append({"coder": c, "relevance blank": int((s["relevant"] == "").sum()),
                   "relevance not yes/no": int((~s["relevant"].isin(["yes", "no", ""])).sum()),
                   "relevant=yes but no valid stance": int(((s["relevant"] == "yes") & ~s["stance"].isin(STANCES)).sum()),
                   "relevant=no but stance filled (ignored)": int(((s["relevant"] == "no") & (s["stance"] != "")).sum())})
md += ["## Data checks", ""] + table(pd.DataFrame(checks)) + [
    "", "Posts with a blank or invalid relevance are left out of the kappa values (n shows how many are used). "
    "A stance written next to relevant = no is ignored.", ""]

lab = pd.DataFrame(index=ids)
for c, s in sheets.items():
    s = s.reindex(ids)
    lab[f"{c}_rel"] = s["relevant"].where(s["relevant"].isin(["yes", "no"]), "")
    lab[f"{c}_stance"] = s["stance"].where(s["stance"].isin(STANCES) & (s["relevant"] == "yes"), "")
    lab[f"{c}_comb"] = [combined(r, st) for r, st in zip(lab[f"{c}_rel"], s["stance"])]
    lab[f"{c}_notes"] = s["notes"].fillna("")

both = lab[(lab[f"{X}_rel"] != "") & (lab[f"{Y}_rel"] != "")]
ra, rb = both[f"{X}_rel"], both[f"{Y}_rel"]
rel_both = both[(ra == "yes") & (rb == "yes") & (both[f"{X}_stance"] != "") & (both[f"{Y}_stance"] != "")]
sa, sb = rel_both[f"{X}_stance"], rel_both[f"{Y}_stance"]
ca, cb = both[f"{X}_comb"], both[f"{Y}_comb"]
rows = []
for task, n, agree, k in [
    ("(a) relevance (yes/no), all posts", len(both), (ra == rb).mean() if len(both) else np.nan, cohen(ra, rb)),
    ("(b) stance, posts both coders marked relevant", len(rel_both), (sa == sb).mean() if len(sa) else np.nan,
     cohen(sa, sb)),
    ("(c) combined label, all posts", len(both), (ca == cb).mean() if len(both) else np.nan, cohen(ca, cb)),
]:
    rows.append({"task": task, "n posts": n, "percent agreement": "-" if np.isnan(agree) else f"{100 * agree:.1f}%",
                 "Cohen's κ": fmt(k), "Landis & Koch band": band(k)})
md += [f"## Cohen's κ, {X} vs. {Y} (two raters)", ""] + table(pd.DataFrame(rows)) + [
    "", f"(b) uses only the {len(rel_both)} posts that both coders marked relevant (with a valid stance). "
    "Combined label = not relevant / supports / opposes / mixed / no clear stance.", "",
    "Landis & Koch (1977) bands: < 0 poor, 0.00-0.20 slight, 0.21-0.40 fair, 0.41-0.60 moderate, "
    "0.61-0.80 substantial, 0.81-1.00 almost perfect. Codebook rule: κ ≥ 0.6 = good.", ""]

# ---------------------------------------------------------------- disagreements.xlsx
differ = lab[(lab[f"{X}_rel"] != lab[f"{Y}_rel"]) | (lab[f"{X}_comb"] != lab[f"{Y}_comb"])
             | (lab[f"{X}_rel"] == "") | (lab[f"{Y}_rel"] == "")]
md += ["## Disagreements", "", f"{len(differ)} of {len(lab)} posts differ in relevance or stance (or have a blank "
       "relevance): listed in disagreements.xlsx with empty columns final_relevant and final_stance.", ""]
has_finals = False                             # never overwrite filled-in final labels
if os.path.exists(DISAGREE):
    filled = pd.read_excel(DISAGREE, dtype=str).fillna("")
    has_finals = bool((filled[["final_relevant", "final_stance"]] != "").any().any())
    if has_finals:
        print(f"{DISAGREE} already has final labels - kept as it is (rename it to rebuild).")
if not has_finals:
    tpl = load_workbook(TEMPLATE, read_only=True)["Coding"]
    trows = list(tpl.iter_rows(values_only=True))
    texts = pd.DataFrame(trows[1:], columns=trows[0]).set_index("id")
    wb = Workbook()
    ws = wb.active
    ws.title = "Disagreements"
    head = ["id", "text", "link_text", "parent_text"] + [f"{c.lower()}_{k}" for c in CODERS for k in
                                                         ("relevant", "stance", "notes")] + \
           ["final_relevant", "final_stance", "discussion_note"]
    ws.append(head)
    for i in differ.index:
        t = texts.loc[i]
        ws.append([i, t["text"], t["link_text"], t["parent_text"]]
                  + [lab.at[i, f"{c}_{k}"] for c in CODERS for k in ("rel", "stance", "notes")] + ["", "", ""])
    n = ws.max_row
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="DDDDDD")
    for row in ws.iter_rows(min_row=2, max_row=n):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for col, w in zip("ABCDEFGHIJKLM", [8, 60, 40, 45, 10, 16, 30, 10, 16, 30, 14, 18, 40]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "E2"
    for col, opts in [("K", ["yes", "no"]), ("L", STANCES)]:
        dv = DataValidation(type="list", formula1='"' + ",".join(opts) + '"', allow_blank=True)
        ws.add_data_validation(dv)
        dv.add(f"{col}2:{col}{max(n, 2)}")
    wb.save(DISAGREE)


# ---------------------------------------------------------------- Qwen vs. final labels
def metrics(true, pred, labels):
    return {"n": len(true), "accuracy": f"{accuracy_score(true, pred):.3f}",
            "macro-F1": f"{f1_score(true, pred, labels=labels, average='macro', zero_division=0):.3f}",
            "Cohen's κ (2 raters)": fmt(cohen(list(true), list(pred)))}


def score():
    agreed = lab.drop(index=differ.index)
    final = pd.DataFrame({"relevant": agreed[f"{X}_rel"], "stance": agreed[f"{X}_stance"]})
    dis = pd.read_excel(DISAGREE, dtype=str).fillna("").set_index("id")
    dis["final_relevant"] = dis["final_relevant"].str.strip().str.lower()
    dis["final_stance"] = dis["final_stance"].str.strip().str.lower()
    missing = dis[~dis["final_relevant"].isin(["yes", "no"])
                  | ((dis["final_relevant"] == "yes") & ~dis["final_stance"].isin(STANCES))]
    if len(missing):
        sys.exit(f"{len(missing)} posts in disagreements.xlsx have no valid final label yet - fill them in first.")
    final = pd.concat([final, dis[["final_relevant", "final_stance"]].set_axis(["relevant", "stance"], axis=1)])
    final.loc[final["relevant"] == "no", "stance"] = ""
    final["combined"] = [combined(r, s) for r, s in zip(final["relevant"], final["stance"])]
    final.sort_index().to_csv(f"{DIR}/final_labels.csv", encoding="utf-8-sig", index_label="id")

    q = pd.read_csv(QWEN, dtype=str, keep_default_na=False).set_index("id")
    key = pd.read_csv(KEY, dtype=str, keep_default_na=False).set_index("id")
    d = final.join(q.add_prefix("qwen_"), how="left").join(key["group"])
    failed = d["qwen_relevant"].isin(["", np.nan]) | d["qwen_relevant"].isna()
    d.loc[failed, "qwen_relevant"] = "no"                                   # a failed post counts as "no"
    d["qwen_relevant"] = d["qwen_relevant"].fillna("no")
    d["qwen_stance"] = d["qwen_stance"].fillna("")
    d["qwen_combined"] = [combined(r, s) for r, s in zip(d["qwen_relevant"], d["qwen_stance"])]
    out = ["# Round 4 - Qwen (qwen3:8b, local) vs. the final labels", "",
           f"Final labels: {len(agreed)} posts both coders agreed on + {len(dis)} settled in disagreements.xlsx "
           f"(final_labels.csv). Qwen has no label for {int(failed.sum())} posts (failed or not run; counted as "
           f"relevant = no).",
           "Cohen's κ here compares TWO raters: Qwen and the final label.", ""]
    for name, sub in [("all posts", d)] + [(f"group {g}", d[d["group"] == g]) for g in ["main", "g_check", "e1_check"]]:
        rows = []
        rel_t = sub[sub["relevant"] == "yes"]
        tasks = [
            ("relevance", sub["relevant"], sub["qwen_relevant"], ["yes", "no"]),
            ("stance (final relevant = yes; Qwen 'not relevant' counts as wrong)", rel_t["stance"],
             rel_t["qwen_combined"], STANCES),
            ("combined label", sub["combined"], sub["qwen_combined"], COMBINED),
        ]
        for task, t, p, labels in tasks:
            if len(t) == 0:
                rows.append({"task": task, "n": 0, "accuracy": "-", "macro-F1": "-", "Cohen's κ (2 raters)": "-"})
                continue
            rows.append({"task": task, **metrics(t, p, labels)})
            if task.startswith("stance") or task == "combined label":
                base = pd.Series("no clear stance", index=t.index)
                rows.append({"task": f"  baseline: always 'no clear stance' ({task.split(' (')[0]})",
                             **metrics(t, base, labels)})
        out += [f"## {name} (n = {len(sub)})", ""] + table(pd.DataFrame(rows)) + [""]
        if name == "all posts":
            for task, t, p, labels in [("relevance", sub["relevant"], sub["qwen_relevant"], ["yes", "no"]),
                                       ("combined label", sub["combined"], sub["qwen_combined"], COMBINED)]:
                cm = pd.DataFrame(confusion_matrix(t, p, labels=labels), index=labels, columns=labels)
                cm.insert(0, "final \\ Qwen", labels)
                out += [f"Confusion matrix, {task} (rows = final label, columns = Qwen):", ""] + table(cm) + [""]
    return out


if "--score" in sys.argv:
    md += [""] + score()
with open(REPORT, "w", encoding="utf-8") as f:
    f.write("\n".join(md) + "\n")
print(f"Saved {REPORT}" + ("" if has_finals else f" and {DISAGREE}"))
