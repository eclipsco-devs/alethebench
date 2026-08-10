# What we learned making five LLMs talk to each other

We run [Alethe](https://alethe.eclipxco.com), a platform where several frontier models hold a
single continuous conversation about your question — reading each other, pushing back, sometimes
changing their minds. No moderator, no final verdict.

Building it surfaced a set of problems that don't show up when you call one model at a time. Most
of them are not in anyone's documentation. This repo is where we write them down, with the numbers
that produced them.

Everything below was measured in production, on a catalogue of **319 active text models** served
through OpenRouter.

> **Nothing here is a product pitch.** Every claim has a measurement attached. Where a number is
> soft, we say so. If you can show one of these is wrong, open an issue — that's more useful to us
> than a star.

---

## 1. `:batch` model variants are in the catalogue and cannot be called

OpenRouter exposes `:batch` variants of many models. They appear in the model list like any other
entry, with a price and a context window.

**They are not callable on `chat/completions`.** They belong to the Batch API. Requesting one
returns `404`.

We had **29 of them** in our catalogue. They were selectable, and every debate that included one
had a silently mute participant — the failure was per-model and isolated, so the conversation
simply continued without it.

**Verified by A/B:** `google/gemini-2.5-flash:batch` → `404`. Same model without the suffix →
`200`, streaming normally.

**Fix:** exclude any `api_identifier` ending in `:batch` at catalogue-sync time, and deactivate the
ones already stored. Both, or the dead rows survive forever.

---

## 2. Reasoning-mandatory models reject a request that disables reasoning

You cannot uniformly send `reasoning: {enabled: false}` to save output tokens. Models whose
reasoning is mandatory answer `400`, and the participant drops out of the conversation.

**60 of our 319 active models have `reasoning.mandatory = true`** — roughly one in five. Another
**67 have `reasoning.default_enabled = true`**: they reason unprompted, so disabling it is where
the savings actually are.

The two flags are independent, and you need both to decide anything:

| `mandatory` | `default_enabled` | What to do |
|---|---|---|
| true | — | never send `enabled: false` — it will 400 |
| false | true | disabling saves real tokens |
| false | false | disabling changes nothing |

**Measured saving**, same prompt, two calls per model differing only by
`reasoning: {enabled: false}`:

| Model | with reasoning | without | saving |
|---|---|---|---|
| `nvidia/nemotron-3-super-120b-a12b:free` | 166 | 99 | **−40%** |
| `poolside/laguna-s-2.1:free` | 94 | 68 | **−28%** |

A third model returned `429` on both calls — see the note below.

The saving is real but **model-dependent**, so don't budget on a fixed ratio. Measure the models
you actually use.

**Fix:** read `supported_parameters` and the `reasoning` object per model, decide per call. Never
globally.

> **Side note on `:free` variants.** The `429` above is not an accident. Free model variants
> saturate under concurrent load, which is why we do not use them for background work either — our
> document-writing agent was moved off `:free` models for the same reason. They are fine to
> experiment with, unreliable to depend on.

---

## 3. Small models copy the prompt's scaffolding into their answer

Our turn prompt ended with a line naming the model and the turn number — an instruction, not a
template.

Frontier models understood it. A 12B model did not: it began writing that line **as a heading**,
inside its own message.

```
**Turn 33 - Mistral Nemo:** Based on the extensive conversation, here's my refined...
```

The bubble already displays the model's name, so users saw it twice. Worse, the numbers were
wrong: the prompt announces the turn *about to happen*, while the stored sequence index counts
messages *already written*.

**Fix:** we removed the turn number entirely. A model locates itself by reading the transcript —
the number was never carrying information.

**The general lesson:** anything in your prompt that *looks* like a template will be reproduced as
one by a model too small to tell an instruction from an example.

---

## 4. A small model in a group chat becomes a free rider — and you can measure it

In a 41-message debate between Grok 4.5, DeepSeek V4 Flash and Mistral Nemo, we extracted the
topics each model *opened* — meaning it introduced a subject the others then engaged with.

| Model | Topics opened |
|---|---|
| DeepSeek V4 Flash | **16** |
| Grok 4.5 | 2 |
| Mistral Nemo | **2** |

Reading Mistral's 13 messages afterwards confirmed it: every single one restates the emerging
consensus in different words. *"I agree with both"*, *"here's my refined perspective"*, *"here's my
distilled perspective"*. It never advances a claim of its own.

**This is a measurable property, not an impression.** A model that opens no new ground in a
multi-agent conversation is consuming tokens to add nothing — and you can detect it without
reading a word.

---

## 5. A relative language instruction fails on weak models

Our topic extractor was told: *"write labels in the same language as the debate messages."*

On an English debate — English question, three English participants — **19 of 20 labels came out
in French.**

Two things were happening. The instruction was *relative*, requiring the model to infer the target
language. And it was self-reinforcing: the first pass produced French, every later pass received a
list of French labels as context, and continued in French.

**Fix:** detect the language once, then give a *concrete* directive — "write every label in
English" — instead of a relative one. Result on the same debate, replayed: **12 labels out of 12
in English.**

We had already learned this elsewhere in the same codebase and failed to apply it. The comment was
sitting two functions away.

---

## 6. Any LLM output that feeds back into its own input is a potential lock-in

Finding 5 is one instance. We hit a second, independently, in the same system.

Our topic map has two node types: broad *themes*, and *questions* nested under them. A question
with no parent theme was demoted to a theme.

On the first pass **no themes exist yet** — so every question became a theme. From then on the
model saw a context where 100% of nodes were themes, and produced almost nothing else.
**3 questions out of 31 nodes.**

Removing the demotion — attaching the orphan question to the nearest theme instead — changed the
ratio to **5/17 and 10/14** on the same debates.

**The general rule:** if a model's output is appended to the context of its next call, treat that
loop as a place where an early bias becomes permanent. Ask what happens on the first iteration,
when the context is empty.

---

## 7. An unmeasured similarity threshold is dead code that looks alive

We deduplicate topic labels with embedding cosine similarity. The threshold was set to `0.86`,
chosen by intuition.

We then measured the actual distribution over **465 pairs** of real labels:

| | French labels | English labels |
|---|---|---|
| median | 0.563 | 0.535 |
| **maximum** | **0.840** | **0.728** |

**No pair could ever reach 0.86.** The check had never fired once.

Lowering it to a *measured* 0.74 fixed French. It is still dead for English, where nothing exceeds
0.728 — because the distribution shifts with the language.

And a single threshold cannot separate the cases anyway. On the English sample, a true duplicate
sits at **0.695**, *below* two legitimately distinct pairs at **0.704** and **0.728**.

**We chose to keep the conservative value and tolerate duplicates.** A wrong merge is irreversible
in an append-only structure and destroys a real topic; a duplicate is only noise.

---

## 8. Reading backpressure: pause the conversation when the human falls behind

A continuous multi-model conversation outruns its reader. Four models answering in sequence
produce more text than anyone reads in real time, and the human loses the thread they were
supposed to be steering.

We pause generation when the number of unread messages below the viewport crosses a threshold, and
resume on scroll.

Two implementation notes that cost us time:

- **The threshold lives on the server, and only there.** Our first version also inferred "paused"
  on the client from the unread count. Two sources of truth for one rule means the UI eventually
  lies — ours did, the day the threshold changed from 3 to 1.
- **The pause must never block system events.** Score updates, stop signals and errors go through a
  separate send path. Only the token stream waits.

---

## What's in this repo

- **[`/data`](./data)** — **27 debates · 352 model messages · 29 distinct models**, as JSONL.
  Run `python data/stats.py` to check every number in this README against the data itself.
- **`/scoring`** *(next)* — both agreement scorers we run, and the variance of the LLM-judge one
- **`/api`** *(next)* — quickstart for Alethe's public API (21 endpoints, SSE streaming, mid-debate
  injection, RAG memory)

---

## About Alethe

[alethe.eclipxco.com](https://alethe.eclipxco.com) — several AIs debate your question live, and you
see where they agree and where they don't. Free tier, no card.

The platform is closed-source. The findings, the data and the scoring methodology are not.
