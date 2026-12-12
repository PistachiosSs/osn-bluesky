"""
Label the 110 round-4 posts with a LOCAL model (Ollama, qwen3:8b). No post text leaves this laptop.

Input : coding/round4/round4_template.xlsx (id, parent_text, link_text, text) - never a coder's sheet, so the
        model never sees a human label.
Prompt: the relevance and stance rules (sections "Unit and context", 1 and 2) of docs/codebook_v3_3.md;
        fallback: the Instructions sheet of the template.
Output: coding/round4/qwen_labels.csv (id, relevant, stance, seconds); resumable (labelled ids are skipped,
        failed ones are tried again). Failures are logged in coding/round4/qwen_label.log.
Run   : python qwen_label.py            (all posts)
        python qwen_label.py --limit 5  (speed test)
"""
import json
import os
import re
import sys
import time
import urllib.request

import pandas as pd
from openpyxl import load_workbook

TEMPLATE = "coding/round4/round4_template.xlsx"
CODEBOOK = "docs/codebook_v3_3.md"
OUT = "coding/round4/qwen_labels.csv"
LOG = "coding/round4/qwen_label.log"
URL = "http://localhost:11434/api/chat"
MODEL = "qwen3:8b"
OPTIONS = {"temperature": 0, "seed": 42}
STANCES = ["supports", "opposes", "mixed", "no clear stance"]
SCHEMA = {
    "type": "object",
    "properties": {
        "relevant": {"type": "string", "enum": ["yes", "no"]},
        "stance": {"type": ["string", "null"], "enum": STANCES + [None]},
    },
    "required": ["relevant", "stance"],
}


def rules():
    """Unit/context + relevance + stance sections of the codebook (argument codes and procedure left out)."""
    if os.path.exists(CODEBOOK):
        text = open(CODEBOOK, encoding="utf-8").read()
        start, end = text.index("## Unit and context"), text.index("## 3.")
        return text[start:end].strip()
    ws = load_workbook(TEMPLATE)["Instructions"]
    return "\n".join(str(r[0].value or "") for r in ws.iter_rows())


SYSTEM = f"""You label Bluesky posts for a study of the debate about pausing or slowing AI development.
Apply these coding rules exactly:

{rules()}

How to answer:
- You get up to three parts: PARENT POST (the post being replied to, written by SOMEONE ELSE - context only),
  LINK CARD (title/description of a link the author shared) and POST TO LABEL (the author's own words).
- Label only what THIS author says (POST TO LABEL plus its LINK CARD). Never label the parent post's view.
- Answer with JSON only: {{"relevant": "yes" or "no", "stance": one of {STANCES} or null}}.
- If relevant is "no", stance must be null. If relevant is "yes", stance must be one of the four labels."""


def user_message(row):
    parts = []
    if row["parent_text"]:
        parts.append("PARENT POST (context only, written by someone else - do not label it):\n" + row["parent_text"])
    if row["link_text"]:
        parts.append("LINK CARD (title/description of a link shared by the author):\n" + row["link_text"])
    parts.append("POST TO LABEL (the author's own words):\n" + (row["text"] or "(no text, only the link card)"))
    return "\n\n".join(parts)


def ask(row):
    body = {"model": MODEL, "think": False, "stream": False, "format": SCHEMA, "options": OPTIONS,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user_message(row)}]}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as res:
        return json.loads(res.read())["message"]["content"]


def parse(content):
    """Return (relevant, stance) or raise ValueError."""
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()
    data = json.loads(content)
    rel, stance = data.get("relevant"), data.get("stance")
    if rel not in ("yes", "no"):
        raise ValueError(f"relevant = {rel!r}")
    if rel == "no":
        return rel, None                       # rule: stance must be null when not relevant
    if stance not in STANCES:
        raise ValueError(f"stance = {stance!r} for a relevant post")
    return rel, stance


def log(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S  ") + msg + "\n")


def main():
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    ws = load_workbook(TEMPLATE, read_only=True)["Coding"]
    rows = list(ws.iter_rows(values_only=True))
    head = list(rows[0])
    posts = [dict(zip(head, r)) for r in rows[1:] if r[0]]
    for p in posts:
        for k in ("parent_text", "link_text", "text"):
            p[k] = str(p[k] or "").strip()
    done = pd.read_csv(OUT, dtype=str, keep_default_na=False) if os.path.exists(OUT) else \
        pd.DataFrame(columns=["id", "relevant", "stance", "seconds"])
    ok = set(done.loc[done["relevant"] != "", "id"])
    todo = [p for p in posts if p["id"] not in ok][:limit]
    print(f"{len(ok)} already labelled, {len(todo)} to do")
    for i, p in enumerate(todo, 1):
        t0 = time.time()
        rel = stance = ""
        for attempt in (1, 2):                 # retry once on invalid JSON / invalid labels
            try:
                rel, stance = parse(ask(p))
                break
            except (ValueError, KeyError, json.JSONDecodeError) as error:
                log(f"{p['id']} attempt {attempt}: invalid answer ({type(error).__name__}: {str(error)[:80]})")
        secs = round(time.time() - t0, 2)
        if not rel:
            log(f"{p['id']} FAILED after 2 attempts")
        done = done[done["id"] != p["id"]]
        done = pd.concat([done, pd.DataFrame([{"id": p["id"], "relevant": rel, "stance": stance or "",
                                               "seconds": secs}])], ignore_index=True)
        done.sort_values("id").to_csv(OUT, index=False, encoding="utf-8-sig")   # saved after every post
        print(f"  {i}/{len(todo)} {p['id']}: {secs:.1f}s {'ok' if rel else 'FAILED'}")


if __name__ == "__main__":
    main()
