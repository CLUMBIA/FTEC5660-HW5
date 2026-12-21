# FTEC5660 Homework 5 — a self-improving analyst

## Homework 5 solution

### The loop

```
INITIAL_INSTRUCTIONS  (generic "common-sense" readings, no desk style)
        │
        ▼
score on check.json ───────────────► best_check          (keep-rule baseline)
score on learn.json ─────────────► learn_rows (mistakes)
        │
        ▼  up to 5 rounds, stop early after 2 rejected rewrites
 pick ≤12 wrong answers, ≤2 per question kind
        │   + per-kind accuracy summary of the learn set
        ▼
 optimizer (llm_creative, temp 0.8): rewrite the instructions
   - must give one general rule + exact formula per question kind
   - no company names, no hard-coded numbers
   - "recompute each shown mistake with your rule before answering"
        ▼
 score candidate on check.json
        │
 keep only if check ≥ best_check + 1.0  (a margin of one question of 100)
        │ kept → fresh learn mistakes next round
        ▼
return best instructions  →  answer test.json  →  score
```

The analyst (`answer()`) never does arithmetic in its head. It replies with
JSON `{"formula": ..., "answer": ...}`; the formula is evaluated with the
provided `calc()`, which computes exactly. If the formula is missing or
invalid, we fall back to the number the model printed, and retry once asking
just for the number (≤ 3 calls per question; usually 1). Long calculations
are where small models slip, so separating "choose the formula" from "do the
arithmetic" buys accuracy for free.

**Optimizer prompt.** The optimizer sees the current instructions, the
learn-set accuracy overall and per question kind (so it does not "fix" kinds
that are already right), and up to 12 wrong answers as `mistake_text` blocks
(report + question + analyst's answer + desk's number), at most 2 per kind so
one dominant failure mode cannot crowd out the others. It is asked for one
general rule per kind with the exact formula, told never to mention company
or line-item names, never to round, and - the line that mattered most - to
recompute each shown mistake with its proposed rule and check it reproduces
the desk's number before replying.

**Keep rule and stopping.** A candidate replaces the current best only if its
check score is at least 1.0 point (one question out of 100) better - a
rewrite that merely ties or wins by luck does not get kept. The loop stops
after two rejected rewrites in a row (nothing new was learned from the same
mistakes) or after 5 rounds. Call budget for the whole loop: 100 (check) +
80 (learn) + 5 × (100 + 80) = 1080 of the 1500 allowed calls; the actual last
run used 563 calls in 5.3 minutes.

### Scores on the public desk

![check score by round](check_score_by_round.png)

| stage | check score | kept? |
|---|---|---|
| initial instructions | 55.0 | (baseline) |
| round 1 | 100.0 | yes |
| round 2 | 92.0 | no |
| round 3 | 91.0 | no — early stop |

Test score with the best instructions: **99/100 (99.0%)**. An earlier run of
the same code scored 98/100 with a slightly different path (56 → 99 → 100 on
check), so the loop lands at 98–99% on this desk.

Rounds 2 and 3 are the interesting part: with only 2 learn mistakes left,
the optimizer kept trying to generalise from them and produced rewrites that
scored 8–9 points *worse* on check — it was about to overfit two residual
extraction slips into the rules. The keep-rule with a margin threw both away.
A loop without that guard would have handed in a worse analyst.

### What the loop learned (analysis of best_instructions.txt)

The public desk's house style, recovered from 34 wrong answers in one round:

- **change** → percentage change `(B - A) / A * 100`, signed; *not* the
  amount a plain reading suggests.
- **growth over several years** → CAGR `((B / A) ** (1/n) - 1) * 100` with
  `n = B - A` — the subtlest rule: it has to be inferred from one number,
  e.g. values 14,448 → 36,146 with answer 58.1708 rules out the total-change
  reading (150.2) and the loop found the square-root form. This is the rule
  my hand-written defaults had most wrong.
- **X as a share of Y, how did it change** → change in percentage points
  between the two years' shares.
- **by how much did X increase** → amount `B - A` (the one my defaults
  already had right).
- **average over two years** → arithmetic mean.
- **ratio of X to Y** → plain quotient, not a percentage.

Every formula is correct against the data (the optimizer verified each shown
mistake). One rule is slightly over-specified rather than wrong: the
optimizer added "if the question says decrease instead of increase, use
`A - B`" — harmless defensive wording, since the question templates in the
data always say "increase". On a different desk the same loop re-derives
whatever that desk does; nothing above is referenced anywhere in the code.

### A mistake the analyst still makes

`T013: What was the change in Professional services from 2017 to 2018?` —
the analyst answers **-6.64**, the desk says **-5.52**. The table header is
`(In thousands) | 2019 | 2018 | 2017`, and the model read the values for the
wrong years: it computed `(24,593 - 26,343) / 26,343` — a "change from 2019
to 2018", i.e. it grabbed the 2019 column instead of 2017. This is not a
style error: the learned rule is right and the formula is right for the
numbers it picked. It is a column-mapping slip on a compact table where the
year header sits on the same row as the units note, of exactly the kind the
second-round rewrites kept trying (and failing) to patch without breaking
everything else. With 100-question sets, 1–2 such slips are what remains
after the style is learned.

## Task 3 Reflection: my guidelines for working with AI

After five homework assignments of building with these models, here is the partnership I am aiming for, written as the rules I want my future self to follow.

## 1. The machine proposes, the human owns the goal

An ideal partnership is not "AI does the work" — it is "AI does the cheap iterations, the human keeps the judgement". In this homework the analyst LLM computed the answers, but I owned the thing that mattered: what feedback the optimizer got, when a new version was trusted, and what "better" meant. The model never knew why it should learn the desk's style. That why was mine. So: always know what you would do with the output before you ask for it.

## 2. Only delegate what you could check yourself

My rule of thumb: never let the AI do something you could not verify given time. Not because the AI is bad at it — this homework's model got to 98% — but because the moment you cannot check an output, you stop learning from it and start hoping. Hoping is not a workflow. The 2% it got wrong were exactly the questions where the table was ambiguous; someone who never reads tables would not even have noticed.

## 3. Give the AI verifiable feedback, not vibes

The single design decision that made this whole loop work was that the optimizer never saw "your answer felt wrong" — it saw a number, the desk's number, and the table, and it had to reverse-engineer a rule that reproduces the number. Numbers travel; opinions don't. Whether I am prompting, reviewing or teaching, feedback should be something the model can test itself against.

## 4. Use AI to skip the boring, not the thinking

There is a version of this course where I hand-label styles myself and hard-code them, and a version where I let the agent do everything and learn nothing. The good middle is what Tutorial 11 calls the loop: do the interesting design work, hand the repetitive parts over. Every time I let the model do a step, I try to ask myself: am I skipping tedium, or am I skipping the part that was the point?

## 5. Never hard-code today's answer into tomorrow's system

This homework's grading desk is deliberately different from the public one, and I think that is the most realistic thing about it. Any rule I copied by hand from Harbour's answers would actively hurt on the private desk. The same is true at work: the house style changes, the client changes, the market changes. Systems that learn beat systems that know — so build systems that learn, and keep your own knowledge in the learning design, not in the rules.

## 6. Building agents is a mirror

Designing this loop taught me more about how I learn than about LLMs: show the learner diverse mistakes, not ten of the same; test a new habit before keeping it; keep a margin for luck. That is spaced repetition, that is deliberate practice, that is the scientific method. I keep finding that every good pattern for teaching a machine is a pattern I was skipping for myself. So the honest answer to "how does building AI make you a better person" is: it makes your own habits visible, and mildly embarrassing, which is where improvement usually starts.

## Reproduce

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
echo "DEEPSEEK_API_KEY=your_key_here" > .env
python3 hw5.py --desk public_desk   # writes best_instructions.txt, history.csv, results.csv
```
