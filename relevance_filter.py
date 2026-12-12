"""
Relevance filter for the AI pause debate (shared by all groups).

Bluesky search cannot do Boolean logic, so every collected post is checked here.
All matching is case-insensitive, on the post text plus the link preview
(link card title and description), see combine().

A post is pause-relevant if it has
  (1) an AI term (PauseAI counts as one)
  AND
  (2) at least one of:
      a. a pause phrase,
      b. a proximity match: pause/paused/pausing/halt/slow at most 5 words
         away from development/training (either order),
      c. a restriction word AND a target word anywhere in the post.

is_hf_incident flags posts about the Hugging Face hack/breach/attack, so they
can be excluded later if needed.

Usage:
    from relevance_filter import is_pause_relevant, is_hf_incident
Self-test:
    python relevance_filter.py
"""
import re

FLAGS = re.IGNORECASE

# (1) AI terms. "AI" only as a whole word (so not inside "said"); "PauseAI" counts as an AI term.
#     "Pause AI" is covered by the whole word "AI".
AI_TERM = re.compile(
    r"\b(artificial\s+intelligence|generative\s+ai|frontier\s+ai|large\s+language\s+models?"
    r"|superintelligence|agi|pauseai|ai)\b", FLAGS)

# (2a) Pause phrases
PAUSE_PHRASE = re.compile(r"\b(" + "|".join([
    r"ai\s+pause",
    r"pause\s+ai",
    r"pauseai",
    r"pause\s+on\s+ai",
    r"global\s+pause",
    r"ai\s+moratorium",
    r"moratorium\s+on\s+ai",
    r"pause\s+giant\s+ai\s+experiments",
    r"pause\s+in\s+ai\s+development",
    r"statement\s+on\s+superintelligence",
    r"ai\s+slowdown",
    r"slow\s+down\s+ai",
    r"slowdown\s+in\s+ai",
    r"slow\s+the\s+pace",
    r"ban\s+artificial\s+superintelligence",   # also covers "...Superintelligence Act"
    r"ban\s+on\s+superintelligence",
    r"superintelligence\s+ban",
    r"pacing\s+the\s+frontier",                # no longer search queries, but still count here
    r"pace\s+the\s+frontier",
]) + r")\b", FLAGS)

# (2b) Proximity: a stop word and a target word with at most MAX_GAP words between them
PROX_STOP = {"pause", "paused", "pausing", "halt", "slow"}
PROX_TARGET = {"development", "training"}
MAX_GAP = 5
WORD = re.compile(r"[a-z0-9]+")

# (2c) Restriction word AND target word, anywhere in the post
RESTRICTION = re.compile(
    r"\b(pause|pausing|moratorium|halt|suspension|prohibition|ban|six[\s-]month\s+pause)\b", FLAGS)
TARGET = re.compile(r"\b(development|training|frontier\s+models?|superintelligence)\b", FLAGS)

# Hugging Face incident (any form of hack / breach / attack, e.g. "hacked", "attackers")
HF_NAME = re.compile(r"\bhugging\s*face\b", FLAGS)
HF_EVENT = re.compile(r"\b(hack|breach|attack)\w*", FLAGS)


def proximity_match(text):
    words = WORD.findall((text or "").lower())
    stops = [i for i, w in enumerate(words) if w in PROX_STOP]
    targets = [i for i, w in enumerate(words) if w in PROX_TARGET]
    return any(abs(i - j) - 1 <= MAX_GAP for i in stops for j in targets)


def explain(text):
    """Which rule parts a post meets (useful for checking the filter by hand)."""
    text = text or ""
    parts = {
        "ai_term": bool(AI_TERM.search(text)),
        "pause_phrase": bool(PAUSE_PHRASE.search(text)),
        "proximity": proximity_match(text),
        "restriction_and_target": bool(RESTRICTION.search(text) and TARGET.search(text)),
    }
    parts["relevant"] = parts["ai_term"] and (
        parts["pause_phrase"] or parts["proximity"] or parts["restriction_and_target"])
    return parts


def combine(text, link_text=""):
    """The filter reads the post text plus the link preview (title and description)."""
    return f"{text or ''}\n{link_text or ''}".strip()


def is_pause_relevant(text, link_text=""):
    return explain(combine(text, link_text))["relevant"]


def is_hf_incident(text, link_text=""):
    text = combine(text, link_text)
    return bool(HF_NAME.search(text) and HF_EVENT.search(text))


if __name__ == "__main__":
    examples = [
        ("We need an AI pause now", True),
        ("Labs should pause the development of frontier AI systems", True),
        ("AI companies must halt all new model training immediately", True),
        ("A ban on superintelligence would help, says the AI letter", True),
        ("A six-month pause on AI training runs", True),
        ("A six-month pause on giant AI experiments", False),       # no target word
        ("Join the PauseAI protest on Saturday", True),             # PauseAI = AI term and pause phrase
        ("New report on Pacing the Frontier of AI", True),
        ("Pause the game, I need a snack", False),                  # no AI term
        ("AI is great for software development", False),           # AI term, no restriction
        ("Hugging Face was hacked, AI models exposed", False),
    ]
    ok = True
    for text, expected in examples:
        got = is_pause_relevant(text)
        ok &= got == expected
        print(f"{'ok ' if got == expected else 'BAD'} relevant={int(got)} hf={int(is_hf_incident(text))}  {text}")
    print("all examples as expected" if ok else "SOME EXAMPLES FAILED")
