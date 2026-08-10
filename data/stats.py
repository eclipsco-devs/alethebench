#!/usr/bin/env python3
"""Corpus statistics for debates.jsonl — no dependencies, no API key, no network.

    python data/stats.py

Run this before trusting anything else in this repo. If the numbers here don't
match what the README claims, the README is wrong — open an issue.
"""
import json
import os
import sys
from collections import Counter

PATH = os.path.join(os.path.dirname(__file__), "debates.jsonl")


def main() -> int:
    if not os.path.exists(PATH):
        print(f"missing: {PATH}", file=sys.stderr)
        return 1

    debates = [json.loads(line) for line in open(PATH, encoding="utf-8") if line.strip()]

    msgs = [m for d in debates for m in d["messages"]]
    ai = [m for m in msgs if m["role"] == "model"]
    user = [m for m in msgs if m["role"] == "user"]

    by_model = Counter(m["model"] for m in ai)
    chars_by_model: dict[str, int] = {}
    for m in ai:
        chars_by_model[m["model"]] = chars_by_model.get(m["model"], 0) + len(m["text"] or "")

    scored = [d for d in debates if d.get("agreement_score") is not None]
    sizes = sorted(len([m for m in d["messages"] if m["role"] == "model"]) for d in debates)

    print(f"debates              {len(debates)}")
    print(f"model messages       {len(ai)}")
    print(f"user messages        {len(user)}")
    print(f"distinct models      {len(by_model)}")
    print(f"total characters     {sum(chars_by_model.values()):,}")
    print(f"with agreement score {len(scored)} / {len(debates)}")
    print()
    print(f"messages per debate  min {sizes[0]}  median {sizes[len(sizes)//2]}  max {sizes[-1]}")
    print()
    print("per model (messages · avg length)")
    for model, n in by_model.most_common():
        print(f"  {n:4d}  {chars_by_model[model]//n:5d} chars   {model}")

    # Un participant MUET est un modèle inscrit au débat qui n'a jamais parlé.
    # C'est la trace des variantes `:batch` du constat n°1 — elles étaient
    # sélectionnables et renvoyaient 404 à chaque tour, en silence.
    mute = 0
    for d in debates:
        spoke = {m["model"] for m in d["messages"] if m["role"] == "model"}
        mute += sum(1 for p in d["participants"] if p["model"] not in spoke)
    print()
    print(f"silent participants  {mute}   (joined a debate, never produced a message)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
