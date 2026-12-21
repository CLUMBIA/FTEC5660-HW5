#!/usr/bin/env python3
"""FTEC5660 HW5 starter: a self-improving analyst for an equity research desk.

How this file works
-------------------
Step 1. You run:  python3 hw5.py --desk public_desk
Step 2. The provided code loads the desk's three files:
          learn.json  last quarter's questions WITH the desk's answers
          check.json  more answered questions, to test a new version
          test.json   new questions (used only at the end, to score you)
Step 3. improve() (YOUR CODE) starts from INITIAL_INSTRUCTIONS, finds the
        analyst's mistakes on learn.json, asks an LLM to rewrite the
        instructions, keeps a new version only if it is better, and repeats.
Step 4. The provided code answers test.json with your best instructions,
        writes best_instructions.txt, history.csv and results.csv, and
        prints your score.

You write the part marked ### YOUR CODE HERE. You may also change
INITIAL_INSTRUCTIONS and answer(). Everything below the line
"Everything below is provided" is ready to use: read it to see what the
helpers do.

Grading: we run YOUR improve() on a DIFFERENT desk whose house style is not
the same as this desk's. Rules you copy from this desk's answers will not
help there: only a loop that really learns will.
"""

from __future__ import annotations

import argparse
import ast
import csv
import json
import operator
import os
import random
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

MODEL_NAME = "deepseek-v4-flash"
MAX_ROUNDS = 5      # improve() may rewrite the instructions at most this often
MAX_CALLS = 1500    # model calls improve() may make (about US$0.40)
WORKERS = 16        # questions answered at the same time

# The analyst's first instructions. You may change them, but remember: we
# grade on another desk, so do not write this desk's house style here.
#
# These defaults are deliberately the "common-sense" readings, NOT any
# particular desk's style: change = amount, growth = total percentage, and
# so on. The loop's job is to discover the actual house style from mistakes.
INITIAL_INSTRUCTIONS = """You are an analyst at an equity research desk. You answer questions about a company's annual report using only the table and notes given.

Method for every question:
1. Find the exact line item the question names. Beware of similar names; use the one asked about. Read its values for the years named in the question. Amounts are in the units of the table. A number in parentheses is negative.
2. Decide the computation from the interpretation rules below.
3. Reply with the JSON asked for below: a formula containing only numbers and + - * / ** ( ), and the answer the formula gives. No $, no commas, no units; write negatives with a minus sign; never round (keep at least 4 decimals).

INTERPRETATION RULES (the desk's house style - follow them exactly):
- "the change in X from year A to year B": the amount B - A.
- "the growth in X from year A to year B": the total change as a percentage, (B - A) / A * 100.
- "How did X as a share of Y change from year A to year B": compute the share X / Y * 100 in each year, then take the change in percentage points.
- "By how much did X increase from year A to year B": the amount B - A.
- "the average X over year A and year B": (A + B) / 2.
- "the ratio of X to Y in year A": X / Y.
- For any span of several years, the number of years is the difference of the year numbers."""

# The reply format is added after the instructions on every call.
ANSWER_FORMAT = """
Reply with JSON only: {"answer": <a number>}
Give amounts in the units of the table (no $ or commas) and percentages as a
number (12.5 means 12.5%). Do not round to fewer than 4 decimals."""


# The reply format added after the instructions when we ask for a formula.
FORMULA_FORMAT = """
Reply with JSON only: {"formula": "<arithmetic expression over the numbers in the table>", "answer": <the number the formula gives>}
The formula may contain only numbers and + - * / ** ( ). No $, no commas, no units; write negatives with a minus sign; never round (keep at least 4 decimals)."""


def answer(llm: Any, instructions: str, item: dict) -> float | None:
    """Answer ONE question: ask for a formula, compute it exactly with calc().

    The model's arithmetic in long calculations slips; its choice of formula
    does not. So we take the formula it writes, evaluate it with the provided
    calculator, and only fall back to the number it printed (or one retry)
    when the formula is missing or invalid.
    """
    user = item["report"] + "\n\nQUESTION: " + item["question"]
    reply = ask(llm, instructions + "\n" + FORMULA_FORMAT, user)
    data = parse_json(reply)
    formula = data.get("formula")
    if isinstance(formula, str) and formula.strip():
        value = calc(formula)
        if value is not None:
            return value
    value = to_float(data.get("answer"))
    if value is not None:
        return value
    # one retry asking directly for the number
    reply = ask(llm, instructions + "\n" + ANSWER_FORMAT, user)
    return to_float(parse_json(reply).get("answer"))


def improve(llm: Any, llm_creative: Any, learn: list[dict], check: list[dict],
            max_rounds: int = MAX_ROUNDS) -> tuple[str, list[dict]]:
    """Your self-improving loop. Return (best instructions, history).

    ``learn`` and ``check`` are lists of answered questions: each item has
    "id", "report", "question" and "answer" (the desk's correct number).

    Useful helpers (provided below):
        score(llm, instructions, items)  -> (accuracy %, rows), one row per
            question: "id", "question", "report", "model_answer",
            "correct_answer", "correct" (1 or 0)
        mistake_text(row)  -> one wrong row as text for the optimizer
        ask(llm, system, user)  -> the model's reply as text

    Suggested steps (Tutorial 11, Part 3):
        1. score INITIAL_INSTRUCTIONS on learn and on check
        2. show some mistakes to llm_creative (your optimizer prompt) and
           ask for better instructions
        3. score the new instructions on check; keep them only if better
        4. repeat up to max_rounds times

    history: one dictionary per round, e.g.
        {"round": 1, "check_score": 71.0, "kept": True, "instructions": "..."}
    """
    ### YOUR CODE HERE

    def question_kind(question: str) -> str:
        """Which of the six question templates is this? (wording is desk-independent)"""
        text = question.strip().lower()
        if text.startswith("what was the change in"):
            return "change"
        if text.startswith("what was the growth in"):
            return "growth"
        if "as a share of" in text:
            return "share"
        if text.startswith("by how much"):
            return "by how much"
        if text.startswith("what was the average"):
            return "average"
        if text.startswith("what was the ratio of"):
            return "ratio"
        return "other"

    def pick_mistakes(rows: list[dict], per_kind: int = 2, cap: int = 12) -> list[dict]:
        """A diverse sample of wrong rows: at most `per_kind` of each kind."""
        by_kind: dict[str, list[dict]] = {}
        for row in rows:
            if not row["correct"]:
                by_kind.setdefault(question_kind(row["question"]), []).append(row)
        picked: list[dict] = []
        for kind in sorted(by_kind):
            picked.extend(by_kind[kind][:per_kind])
        return picked[:cap]

    def optimizer_prompt(instructions: str, learn_rows: list[dict],
                         wrong: list[dict]) -> str:
        total = len(learn_rows)
        n_wrong = len(wrong)
        all_wrong = [r for r in learn_rows if not r["correct"]]
        # per-kind accuracy over the whole learn set
        stats: dict[str, list[int]] = {}
        for row in learn_rows:
            bucket = stats.setdefault(question_kind(row["question"]), [0, 0])
            bucket[1] += 1
            bucket[0] += row["correct"]
        stat_lines = "\n".join(f"  - {k}: {ok}/{n} right" for k, (ok, n) in sorted(stats.items()))
        examples = "\n\n".join(mistake_text(r) for r in pick_mistakes(learn_rows))
        return f"""CURRENT INSTRUCTIONS (what the analyst follows now):
{instructions}

LEARN-SET RESULTS: the analyst got {total - n_wrong}/{total} right.
Per question kind:
{stat_lines}

SAMPLE OF WRONG ANSWERS (what the analyst computed vs the desk's number):
{examples}

Rewrite the instructions so the analyst answers the way this desk does. Requirements:
- One clear rule per question kind, written as a general rule with the exact formula (e.g. (end - start) / start * 100). Never mention company or line-item names and never hard-code numbers; the same rules must work for every table.
- For each kind, say explicitly whether the answer is an amount in the table's units or a percentage number.
- For "growth" over several years, state the exact formula, including how many years to divide by.
- Never round: keep at least 4 decimals. Do not add any rule that rounds.
- Keep the method section and the JSON formula answer format.
- Verify your rules before answering: recompute each sample above with your rule and make sure it reproduces the desk's number.
- Reply with the complete new instructions and nothing else."""

    OPTIMIZER_SYSTEM = (
        "You are an optimizer. You rewrite the instructions of an analyst who "
        "answers questions about annual-report tables, so that the analyst's "
        "answers match a desk's house style. You are shown the current "
        "instructions and mistakes: the analyst's answer and the desk's "
        "correct number, with the table. Infer the computation that produces "
        "the correct number and write general rules that capture it."
    )

    best = INITIAL_INSTRUCTIONS
    best_check, _ = score(llm, best, check)
    _, learn_rows = score(llm, best, learn)
    history: list[dict] = []
    rounds_without_keep = 0

    for round_no in range(1, min(max_rounds, MAX_ROUNDS) + 1):
        wrong = [r for r in learn_rows if not r["correct"]]
        if not wrong:
            break  # nothing left to learn from
        print(f"  round {round_no}: learn mistakes {len(wrong)}/"
              f"{len(learn_rows)}, best check {best_check:.1f}")
        candidate = ask(llm_creative, OPTIMIZER_SYSTEM,
                        optimizer_prompt(best, learn_rows, wrong))
        if not candidate.strip():
            history.append({"round": round_no, "check_score": best_check,
                            "kept": False, "instructions": best})
            continue
        candidate_check, _ = score(llm, candidate, check)
        kept = candidate_check >= best_check + 1.0  # margin: 1 question of 100
        print(f"  round {round_no}: candidate check {candidate_check:.1f} "
              f"({'kept' if kept else 'rejected'})")
        if kept:
            best, best_check = candidate, candidate_check
            _, learn_rows = score(llm, best, learn)  # fresh mistakes
            rounds_without_keep = 0
        else:
            rounds_without_keep += 1
        history.append({"round": round_no, "check_score": candidate_check,
                        "kept": kept, "instructions": candidate})
        if rounds_without_keep >= 2:
            break  # two rewrites in a row did not help; stop early

    return best, history


# Everything below is provided. No edits are needed.


def load_env_file(path: Path = Path(".env")) -> None:
    """Load the simple KEY=VALUE entries used by this homework."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


class LimitedLLM:
    """A DeepSeek model that counts its calls and tokens.

    After ``limit`` calls it stops calling DeepSeek and returns an empty
    reply, so a loop that runs too long cannot cost a lot of money.
    Use it like the usual model: llm.invoke(messages) or
    llm.with_structured_output(MyClass).invoke(messages).
    """

    def __init__(self, model: Any, limit: int, counter: dict | None = None,
                 structured: bool = False):
        from langchain_core.callbacks import UsageMetadataCallbackHandler

        self._model = model
        self._structured = structured
        self.limit = limit
        self.counter = counter if counter is not None else {
            "calls": 0, "lock": threading.Lock(),
            "usage": UsageMetadataCallbackHandler()}

    def invoke(self, messages: Any, config: dict | None = None, **kwargs: Any):
        from langchain_core.messages import AIMessage

        with self.counter["lock"]:
            self.counter["calls"] += 1
            over = self.counter["calls"] > self.limit
        if over:
            return None if self._structured else AIMessage(content="")
        config = dict(config or {})
        config["callbacks"] = list(config.get("callbacks") or []) + [
            self.counter["usage"]]
        return self._model.invoke(messages, config=config, **kwargs)

    def with_structured_output(self, schema: Any, **kwargs: Any) -> "LimitedLLM":
        inner = self._model.with_structured_output(schema, **kwargs)
        return LimitedLLM(inner, self.limit, self.counter, structured=True)

    def calls(self) -> int:
        return min(self.counter["calls"], self.limit)

    def tokens(self) -> tuple[int, int]:
        meta = self.counter["usage"].usage_metadata.values()
        return (sum(m.get("input_tokens", 0) for m in meta),
                sum(m.get("output_tokens", 0) for m in meta))


def make_llms(limit: int) -> tuple[LimitedLLM, LimitedLLM]:
    """llm (temperature 0) does the work; llm_creative (0.8) rewrites.

    Both share one call counter and one limit.
    """
    from langchain_deepseek import ChatDeepSeek

    kw: dict[str, Any] = dict(model=os.environ.get("HW5_MODEL", MODEL_NAME),
                              timeout=60, max_retries=2)
    if os.environ.get("DEEPSEEK_API_BASE"):
        kw["api_base"] = os.environ["DEEPSEEK_API_BASE"]
    llm = LimitedLLM(ChatDeepSeek(temperature=0, **kw), limit)
    creative = LimitedLLM(ChatDeepSeek(temperature=0.8, **kw), limit, llm.counter)
    return llm, creative


def ask(llm: Any, system: str, user: str) -> str:
    """One call: a system message and a user message; returns the reply text."""
    try:
        reply = llm.invoke([("system", system), ("user", user)])
    except Exception as exc:  # a failed call counts as an empty reply
        print(f"  (model call failed: {str(exc)[:80]})")
        return ""
    return str(getattr(reply, "content", reply) or "")


def parse_json(text: str) -> dict:
    """The first {...} in the text as a dictionary ({} if there is none)."""
    match = re.search(r"\{.*\}", str(text), re.S)
    if not match:
        return {}
    try:
        value = json.loads(match.group(0))
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def to_float(value: Any) -> float | None:
    """12.5, '12.5', '12.5%', '$1,452.4', '(135)' -> a float; else None."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "").replace("$", "").replace("%", "")
    negative = text.startswith("(") and text.endswith(")")
    try:
        number = float(text.strip("()"))
    except ValueError:
        return None
    return -number if negative else number


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow,
        ast.USub: operator.neg, ast.UAdd: operator.pos}


def calc(formula: str) -> float | None:
    """A safe calculator: + - * / ** ( ), round() and abs() on numbers.

    calc("(1496.5 - 1202.9) / 1202.9 * 100") -> 24.408...
    Returns None if the formula is not valid.
    """

    def ev(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            right = ev(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise ValueError("power too large")
            return _OPS[type(node.op)](ev(node.left), right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.operand))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in ("round", "abs") and not node.keywords):
            return {"round": round, "abs": abs}[node.func.id](*map(ev, node.args))
        raise ValueError("not allowed")

    try:
        text = re.sub(r"(?<=\d),(?=\d{3})", "", str(formula))  # 1,452.4 -> 1452.4
        return float(ev(ast.parse(text, mode="eval")))
    except Exception:
        return None


def is_correct(model_answer: float | None, correct_answer: float) -> int:
    """1 if within 0.5% of the correct number (or within 0.01), else 0."""
    if model_answer is None:
        return 0
    tolerance = max(0.005 * abs(correct_answer), 0.01)
    return int(abs(model_answer - correct_answer) <= tolerance)


def question_only(item: dict) -> dict:
    """The item without its answer: what answer() is allowed to see."""
    return {"id": item["id"], "report": item["report"], "question": item["question"]}


def score(llm: Any, instructions: str, items: list[dict],
          answer_fn: Any = None) -> tuple[float, list[dict]]:
    """Answer every item (WORKERS at a time); return (accuracy %, rows)."""
    answer_fn = answer_fn or answer

    def one(item: dict) -> float | None:
        try:
            return answer_fn(llm, instructions, question_only(item))
        except Exception as exc:
            print(f"  (answer() failed on {item['id']}: {str(exc)[:80]})")
            return None

    with ThreadPoolExecutor(WORKERS) as pool:
        answers = list(pool.map(one, items))
    rows = []
    for item, model_answer in zip(items, answers):
        rows.append({"id": item["id"], "question": item["question"],
                     "report": item["report"], "model_answer": model_answer,
                     "correct_answer": item["answer"],
                     "correct": is_correct(model_answer, item["answer"])})
    accuracy = 100 * sum(r["correct"] for r in rows) / max(len(rows), 1)
    return accuracy, rows


def mistake_text(row: dict) -> str:
    """One wrong answer as text, ready to paste into an optimizer prompt."""
    return (f"--- {row['id']}\n{row['report']}\n\nQUESTION: {row['question']}\n"
            f"ANALYST ANSWERED: {row['model_answer']}\n"
            f"CORRECT ANSWER: {row['correct_answer']}")


def load_desk(folder: Path) -> dict[str, Any]:
    """The desk's name and its learn, check and test questions."""
    desk = json.loads((folder / "desk.json").read_text(encoding="utf-8"))
    for name in ("learn", "check", "test"):
        desk[name] = json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
    return desk


def write_history(history: Any, path: Path) -> None:
    rows = [h for h in (history or []) if isinstance(h, dict)]
    keys = sorted({k for h in rows for k in h}, key=lambda k: (k == "instructions", k))
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=keys or ["round"])
        writer.writeheader()
        writer.writerows(rows)


def write_results(rows: list[dict], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["id", "question", "model_answer", "correct_answer", "correct"])
        for r in rows:
            writer.writerow([r["id"], r["question"], r["model_answer"],
                             r["correct_answer"], r["correct"]])


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run FTEC5660 HW5 on one desk")
    parser.add_argument("--desk", required=True, type=Path,
                        help="folder with desk.json, learn.json, check.json, test.json")
    parser.add_argument("--rounds", type=int, default=MAX_ROUNDS,
                        help=f"rounds for improve() (at most {MAX_ROUNDS})")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    load_env_file()                                        # read the API key
    desk = load_desk(args.desk)                            # Step 2
    print(f"Desk: {desk['desk']}  learn {len(desk['learn'])}, "
          f"check {len(desk['check'])}, test {len(desk['test'])}")
    start = time.time()

    llm, creative = make_llms(MAX_CALLS)                   # Step 3: your loop
    instructions, history = improve(llm, creative, desk["learn"], desk["check"],
                                    min(args.rounds, MAX_ROUNDS))
    if not isinstance(instructions, str) or not instructions.strip():
        raise SystemExit("improve() must return the instructions as text")
    t_in, t_out = llm.tokens()
    print(f"improve(): {llm.calls()} model calls, {t_in:,} / {t_out:,} tokens"
          + ("  (call limit reached!)" if llm.calls() >= MAX_CALLS else ""))
    Path("best_instructions.txt").write_text(instructions, encoding="utf-8")
    write_history(history, Path("history.csv"))

    test_llm, _ = make_llms(5 * len(desk["test"]))         # Step 4: the test
    accuracy, rows = score(test_llm, instructions, desk["test"])
    write_results(rows, Path("results.csv"))
    minutes = (time.time() - start) / 60
    print(f"Wrote best_instructions.txt, history.csv, results.csv ({minutes:.1f} min).")
    print(f"Test score: {sum(r['correct'] for r in rows)}/{len(rows)} "
          f"({accuracy:.1f}%)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
