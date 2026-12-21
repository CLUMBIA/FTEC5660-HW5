# Task 3 Reflection: my guidelines for working with AI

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
