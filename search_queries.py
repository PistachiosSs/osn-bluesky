"""
Search queries for the AI pause debate collection (shared by all groups).

Bluesky search does NOT support OR, brackets, wildcards (*) or proximity (~5):
such queries return 0 results. So we run many simple queries (plain words and
"exact phrases") and apply the full Boolean logic afterwards in relevance_filter.py.

Each category maps to a list of queries, written exactly as they are sent to
the Bluesky search API. All searches are English only (lang = "en").
"""

CATEGORIES = {
    # A. Direct pause debate: find explicit arguments
    "A": [
        '"AI pause"',
        '"pause AI"',
        'PauseAI',
        '"pause on AI"',
        '"global pause" AI',
        '"AI moratorium"',
        '"moratorium on AI"',
        '"Pause Giant AI Experiments"',
        '"pause in AI development"',
        '"six-month pause" AI',
        '"six month pause" AI',
        '"Statement on Superintelligence"',
    ],
    # B. Broader restrictions: posts without the phrase "AI pause"
    "B": [
        '"AI slowdown"',
        '"slow down AI"',
        '"slowdown in AI"',
        '"slow the pace" AI',
        '"ban superintelligence"',
        '"superintelligence ban"',
        '"ban on superintelligence"',
        '"ban artificial superintelligence"',
        '"pause development" AI',
        '"pause training" AI',
        '"halt development" AI',
        '"halt training" AI',
        '"AI development" restrictions',
        # removed after the test run (almost only noise): "frontier AI"
    ],
    # C. Important figures: reactions to public figures
    "C": [
        '"Sam Altman" pause',
        'Altman "AI safety"',
        '"Elon Musk" AI slowdown',
        'Musk Amodei',
        '"Dario Amodei" AI',
        '"Bernie Sanders" superintelligence',
        '"Greg Casar" AI',
        'Trump "AI regulation"',
        '"David Sacks" "AI pause"',
    ],
    # D. Events and documents
    "D": [
        # removed after the test run (almost only noise): "Pacing the Frontier", "Pace the Frontier"
        '"Ban Artificial Superintelligence Act"',
        '"Hugging Face" hack',
        '"Hugging Face" breach',
        '"Hugging Face" attack',
    ],
    # E. Community discussions: discover communities
    "E": [
        '"AI governance"',
        '"AI alignment"',
        '"AI regulation"',
        '"AI acceleration"',
    ],
}

CATEGORY_NAMES = {
    "A": "Direct pause debate",
    "B": "Broader restrictions",
    "C": "Important figures",
    "D": "Events and documents",
    "E": "Community discussions",
}

# Pages per query per month (1 page = up to 100 posts).
# A, B, D: 20 pages = effectively everything. C, E: 3 pages (very high volume).
MAX_PAGES = {"A": 20, "B": 20, "C": 3, "D": 20, "E": 3}

# Conversations started by a search hit from these categories are always crawled.
# For all other conversations the first post must pass the relevance filter.
TRUSTED_CATEGORIES = {"A", "B", "D"}
