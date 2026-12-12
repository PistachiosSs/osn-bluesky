# CODEBOOK v3.1 (short version)

Team 4, COIN Online Social Networks. Used for the training round and round 2 (text copied unchanged from the Instructions sheet of the round-2 coding sheets).

## RELEVANCE (yes / no)
- Does the post discuss whether advanced AI development should be paused, slowed, banned or restricted, or continue or speed up? Both AI and the question of its pace or limits must be present.
- Moratoria on AI infrastructure (e.g. AI data centres) = relevant.
- Bans on using AI in one context (war, policing, one country) = not relevant.
- A public figure's statement counts only if it is about AI's pace or limits.
- Hugging Face incident posts are relevant if they discuss AI escaping control or a safety failure (usually A1/A2); only a cybersecurity or company story = not relevant.

## STANCE (pro-pause / anti-pause / mixed / unclear)
- Criticising AI is not the same as supporting a pause.
- "AI risk is hype" = anti-pause; write "critic, not accelerationist" in notes.
- Sharing an article counts for stance only if the author clearly agrees or disagrees; "concerning" alone = unclear.

## ARGUMENT (main argument)
- If a post gives a reason and a means, code the reason (e.g. A1), not the means (A4).
- A1  existential risk
- A2  safety and testing
- A3  harms today
- A4  laws and treaties
- A5  competition and geopolitics
- A6  innovation and benefits
- A7  pause unrealistic or hype
- A8  trust in actors
- A0  other

## RULES
- Code the author's own view.
- Sarcasm counts by its meaning.
- Two equal views = mixed.
- Unsure after 30 seconds = unclear.
- Fill stance and argument only if relevance = yes.
- parent_text shows the post this one replies to (context only, do not code it).
- link_text shows the title and description of a link the post shares. Read it together with the post text.
- confidence: how sure you are about your coding of this post (high / medium / low).
