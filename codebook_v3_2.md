# Codebook v3.2 – The AI Pause Debate on Bluesky

Team 4, COIN Online Social Networks. Data: Bluesky posts, 1 June – 31 October 2026, search categories A–E.

Every post gets three codes: **relevance**, **stance** and **argument**.

## Unit and context
- One post = one unit, coded on its own text.
- `parent_text` is the post it replies to: use it only to understand a reply; code only what THIS post says.
- `link_text` is the title/description of a shared link: code the post text plus the link text. Do not open links.
- English posts only.

## 1. Relevance (yes / no)
A post is relevant when it discusses whether the development of advanced AI should be **paused, slowed, banned or restricted**, or argues that it should **continue or speed up**. Both parts must be present: advanced AI (AI, AGI, superintelligence, frontier models, large language models) AND the question of its pace or limits.

YES when the post:
- supports or rejects an AI pause, moratorium or slowdown
- discusses banning or prohibiting superintelligence or AGI
- reacts to a public figure's statement on AI safety, slowing down or speeding up
- discusses laws or treaties that would limit building, training or releasing powerful AI
- argues AI development must not slow down (race with China, innovation, "a pause is impossible")
- shares only a link whose headline is about pausing, slowing or restricting AI

NO when the post:
- mentions AI with no link to its pace or limits (product news, AI art, AI in school)
- uses "pause" for something else (a video, a game, a pause in talks)
- mentions a public figure without any link to AI's pace or limits
- is about AI rules on privacy, copyright or deepfakes only
- is spam or an ad, or only hashtags
- shares only a link whose headline is unrelated to AI's pace or limits

Edge cases:
- Link-only posts: relevant if the link headline is about pausing, slowing or restricting AI; stance is always unclear.
- News bots (automated posts such as "->Source | More on ... at BigEarthData.ai", or the same template posted many times): code relevance as usual, write "bot" in notes; stance is always unclear; excluded from stance analysis.
- General AI regulation counts only if it limits building, training or releasing powerful AI.
- Moratoria on AI infrastructure (e.g. AI data centres) = relevant; code the argument by the motive given.
- Bans on using AI in one context (war, policing, one country) = not relevant.
- A public figure's statement counts only if it is about AI's pace or limits.
- Hugging Face incident (an OpenAI agent breached Hugging Face during a security test): relevant if discussed as AI escaping control or a safety failure (usually A2); only a cybersecurity or company story = not relevant.
- A link plus one sentence of opinion counts. A joke or meme counts if the topic is clear.
- Unsure = no, and explain why.

## 2. Stance (only if relevance = yes)
The author's position on whether the development of advanced AI should be paused or restricted, not their general mood about AI. Being critical of AI is not the same as supporting a pause.

| Code | Definition |
|---|---|
| pro-pause | development should be paused, slowed, banned or strictly limited |
| anti-pause | development should continue or speed up; a pause is wrong, harmful or impossible |
| mixed | clear arguments for both sides in the same post |
| unclear | relevant, but no position can be identified |

Decision rules:
1. Code the author's own view; a quote they argue against is not their stance.
2. Sarcasm counts by its meaning ("sure, let's trust AI companies to regulate themselves" = pro-pause).
3. General criticism of AI (harms, hype, bad products) is not automatically pro-pause.
4. Sharing an article counts as the author's view only if they clearly agree or disagree ("finally", "exactly", "this is wrong"). Without comment, or only "concerning"/"scary" = unclear.
5. The headline's stance is never the author's stance. Without the author's own words, stance = unclear.
6. An explicit call to get rid of or stop AI ("we don't need AI", "stop AI", "shut it down") = pro-pause. Insults or anger without such a call = unclear.
7. Rejecting a pause because "AI risk is hype" = anti-pause, even if the author dislikes AI; note "critic, not accelerationist".
8. Two equal views = mixed; one clearly dominant view = that view.
9. Still unsure = unclear.

## 3. Main argument (only if relevance = yes; pick ONE)
| Code | Argument | Covers |
|---|---|---|
| A1 | Existential and catastrophic risk | extinction, humanity losing control, superintelligence, large-scale alignment failure |
| A2 | Safety and testing | specific incidents and tests, missing evaluations, security failures, rushed releases (incl. Hugging Face incident) |
| A3 | Harms today | jobs, misinformation, bias, energy use, concentration of power |
| A4 | Laws and treaties | regulation, international treaty, Ban ASI Act, enforcement |
| A5 | Competition and geopolitics | race with China, national security, "others won't stop" |
| A6 | Innovation and benefits | progress, medicine, growth, "regulation kills innovation" |
| A7 | A pause is unrealistic or hype | cannot be enforced, fearmongering, distraction from real harms |
| A8 | Trust in actors | distrust of AI companies or leaders, lobbying, hypocrisy |
| A9 | Strategy and organising | how to achieve or build support for a pause: campaigns, coalitions, protests, sign-ups |
| none | No argument given | the post takes or reports a position but gives no reason |
| A0 | Other | a reason that fits none of the above (explain) |

- A1 vs A2: A1 = what happens to humanity if AI gets out of control; A2 = a concrete incident, test or safety failure.
- Reason vs means: "critical for our survival, call your senators" = A1 (the reason), not A4 (the means), unless the law itself is the main point.
