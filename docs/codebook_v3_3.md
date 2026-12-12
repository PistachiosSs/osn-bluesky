# Codebook v3.3 – The AI Pause Debate on Bluesky

Team 4, COIN Online Social Networks. Data: Bluesky posts in 7 event windows and 3 quiet baseline periods in 2026, search categories A–G.

Round 4 codes **relevance** and **stance** only. The argument codes (section 3) are kept for later rounds.

## What changed from v3.2
1. Stance labels renamed: **supports / opposes / mixed / no clear stance**. The meaning is the same as pro-pause / anti-pause / mixed / unclear.
2. New relevance rules for company commitments, delays and pauses (events E1, E4 and E7), and for statements and bills (E3, E6).
3. New rule for the **opposing side without pause words** ("doomers", "AI hype"), so anti-pause posts are not missed.
4. A blind coding procedure for round 4: everyone labels alone, then pairwise Cohen's kappa, then discussion.

## Unit and context
- One post = one unit, coded on its own text.
- `parent_text` is the post it replies to. Use it only to understand a reply; code only what THIS post says.
- `link_text` is the title and description of a shared link. Code the post text plus the link text. Don't open links.
- English posts only.

## 1. Relevance (yes / no)
A post is relevant when it discusses whether the development of advanced AI should be **paused, slowed, banned or restricted**, or argues that it should **continue or speed up**. Both parts must be present: advanced AI (AI, AGI, superintelligence, frontier models, large language models) AND the question of its pace or limits. The post does **not** need to use the word "pause".

YES when the post:
- supports or rejects an AI pause, moratorium or slowdown
- discusses banning or prohibiting superintelligence or AGI (for example the Sanders/Casar bill)
- discusses an AI company **keeping, dropping or breaking a promise to pause** or slow down (for example Anthropic dropping its pause pledge)
- discusses an AI company **pausing training or delaying a model** for safety reasons (for example OpenAI's training pause or Anthropic's delay)
- reacts to a public figure's or lab's statement about slowing or pacing AI (for example Amodei's essay or "Pacing the Frontier")
- discusses laws or treaties that would limit building, training or releasing powerful AI
- argues AI development must not slow down (race with China, innovation, "a pause is impossible")
- dismisses calls to slow AI as **"doomerism", fearmongering or hype**, when it is clear the post is about slowing or restricting AI
- shares only a link whose headline is about pausing, slowing or restricting AI

NO when the post:
- mentions AI with no link to its pace or limits (product news, AI art, AI in school)
- calls AI "hype" or "overrated" **without** any link to slowing or restricting it (for example "AI stocks are a bubble")
- uses "pause" or "pledge" for something else (a video, a game, a charity pledge)
- is company or business news about Anthropic, OpenAI and so on without the pause or slowing question (funding, IPO, products)
- mentions a public figure without any link to AI's pace or limits
- is about AI rules on privacy, copyright or deepfakes only
- is spam, an ad, or only hashtags
- shares only a link whose headline is unrelated to AI's pace or limits

Edge cases:
- **Link-only posts:** relevant if the headline is about pausing, slowing or restricting AI. Stance is always "no clear stance".
- **News bots** (automated or repeated template posts): code relevance as usual, write "bot" in notes. Stance is always "no clear stance".
- **General AI regulation** counts only if it limits building, training or releasing powerful AI.
- **Moratoria on AI infrastructure** (for example AI data centres) are relevant.
- **Bans on using AI in one context** (war, policing, one country) are not relevant.
- **Hugging Face incident:** relevant only if discussed as AI escaping control or a safety failure. Only a cybersecurity or company story is not relevant.
- **A link plus one sentence of opinion counts.** A joke or meme counts if the topic is clear.
- **Unsure:** code "no" and explain why in notes.

## 2. Stance (only if relevance = yes)
The author's position on whether the development of advanced AI should be paused, slowed or restricted. This is **not** their general mood about AI. Being critical of AI is not the same as supporting a pause.

| Label | Meaning (v3.2 name) |
|---|---|
| **supports** | development should be paused, slowed, banned or strictly limited (pro-pause) |
| **opposes** | development should continue or speed up; a pause is wrong, harmful, pointless or impossible (anti-pause) |
| **mixed** | clear arguments for both sides in the same post |
| **no clear stance** | relevant, but no position can be identified (unclear) |

Decision rules:
1. Code the author's own view. A quote they argue against is not their stance.
2. Sarcasm counts by its meaning: "sure, let's trust AI companies to regulate themselves" = supports.
3. General criticism of AI (harms, hype, bad products) is not automatically "supports".
4. Sharing an article counts as the author's view only if they clearly agree or disagree ("finally", "exactly", "this is wrong"). Without a comment, or with only "concerning" or "scary", it is "no clear stance".
5. The headline's stance is never the author's stance. Without the author's own words, the stance is "no clear stance".
6. An explicit call to stop or get rid of AI ("we don't need AI", "stop AI", "shut it down") = supports. Insults or anger without such a call = no clear stance.
7. Rejecting a pause because "AI risk is hype" or "doomerism" = opposes, even if the author dislikes AI. Write "critic, not accelerationist" in notes.
8. **Company pledges and delays:** praising a company for slowing down, or criticising it for dropping a pause pledge = supports. Calling a slowdown or delay pointless, a marketing stunt that should be ignored, or harmful to progress = opposes. Only reporting it = no clear stance.
9. Two equal views = mixed. One clearly dominant view = that view.
10. Still unsure = no clear stance.

Examples (made up):

| Post | Relevance | Stance |
|---|---|---|
| "Anthropic dropping its pause pledge shows we can't trust labs. We need a law." | yes | supports |
| "The doomers want to pause AI while China races ahead. Ridiculous." | yes | opposes |
| "Anthropic delays its next model [link]" | yes | no clear stance |
| "AI stocks are pure hype, sell now" | no | – |
| "Good that OpenAI paused training, but a two-week pause changes nothing." | yes | mixed |

For the analysis, "mixed" is merged with "no clear stance" if it stays very rare.

## 3. Main argument (not coded in round 4)
| Code | Argument | Covers |
|---|---|---|
| A1 | Existential and catastrophic risk | extinction, humanity losing control, superintelligence, large-scale alignment failure |
| A2 | Safety and testing | specific incidents and tests, missing evaluations, security failures, rushed releases |
| A3 | Harms today | jobs, misinformation, bias, energy use, concentration of power |
| A4 | Laws and treaties | regulation, international treaty, superintelligence ban bill, enforcement |
| A5 | Competition and geopolitics | race with China, national security, "others won't stop" |
| A6 | Innovation and benefits | progress, medicine, growth, "regulation kills innovation" |
| A7 | A pause is unrealistic or hype | cannot be enforced, fearmongering, doomerism, distraction from real harms |
| A8 | Trust in actors | distrust of AI companies or leaders, lobbying, broken pledges, hypocrisy |
| A9 | Strategy and organising | campaigns, coalitions, protests, sign-ups for a pause |
| none | No argument given | takes or reports a position but gives no reason |
| A0 | Other | a reason that fits none of the above (explain) |

## 4. Procedure for round 4
1. Everyone reads this codebook. Before starting, the team agrees on any questions about the rules, **not** about specific posts.
2. Everyone labels the posts **alone**: no discussing, no looking at the others' sheets.
3. Agreement is measured with **Cohen's kappa for each pair** (Ibad–Huzaifa, Ibad–Usama, Huzaifa–Usama), separately for relevance and stance. A kappa of 0.6 or higher counts as good (Landis & Koch, 1977).
4. Disagreements are then discussed and settled into one final label. Any rule that caused confusion goes into the decision log.

## Decision log
- **v3.2:** link-only rule, news bot rule, headline rule, "stop AI = supports".
- **v3.3 (December 2026):** new stance label names, the company pledge/pause/delay rules, the anti-pause-without-pause-words rule, round 4 codes relevance and stance only, and the blind procedure with pairwise kappa.
