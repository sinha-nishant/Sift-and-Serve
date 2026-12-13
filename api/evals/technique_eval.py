"""The Technique eval: does the technique pass (`recipes_api.techniques.label_techniques`) mark
the spans Recipe chat needs, and which model and effort is the cheapest that does it well?

Run from `api/`:

    .venv/bin/python -m evals.technique_eval run [--serial] [haiku-low ...]  # each recipe x config x repeat (cached)
    .venv/bin/python -m evals.technique_eval score                # the scores, in code, against gold.json
    .venv/bin/python -m evals.technique_eval review               # the side-by-side review page

It calls the app's own `label_techniques`, so the prompt, the schema and the checks on the answer
(`valid_spans`) are exactly what ships. The inputs are the Author's recipes as Processing parsed
them (`tests/fixtures/parsed/`); the gold key (`techniques/gold.json`) was written blind, before
any labeller output was seen. Configs are the app's two Processing models at the two efforts it
already uses (`parse_split.STAGE_EFFORT`): Haiku and Sonnet, low and medium. Each recipe x config
runs REPEATS times, to see how stable the answer is. Outputs go to `evals/techniques/<version>/`;
the version is a hash of the prompt, the schema and the code that builds the message and checks
the answer, so a change to any of them gets a run of its own.

Scoring (per run, then averaged per config):
- Matching: each predicted span is matched to at most one gold technique and each gold technique
  to at most one span, greedily by the number of the technique's must_places the span covers
  (ties: fewer places outside the technique). A span covering none of a technique's must_places
  never matches it.
- place recall: of the required techniques' must_places, the share covered by the matched span.
- techniques found: required techniques with a matched span covering all their must_places.
- found via tools: the same, but the must_places may be spread over spans that each rely on one
  of the technique's must tools ("preheat the oven" 7 and "bake" 11 both on the oven). Chat's
  model names the affected spans itself from each span's tools, so such a split still works as
  long as it names every span relying on the gone tool; code doesn't enforce that.
- wrong inclusions: must_not_places inside matched spans (any technique, required or not).
- over-reach: places of a matched span named in none of its technique's lists (milder).
- tool recall: of the required techniques' must tools, the share the matched span relies on (by
  each `relies_on` entry's `tool`; its `job` isn't scored, and older runs' plain names still read). A
  predicted tool counts if, ignoring case and a plural "s"/"es", it equals the name or a synonym,
  or ends with one as a whole word ("large heat-proof bowl" counts as "heat-proof bowl"); the
  strict figure (equality only) is kept too.
- extras: spans matching no gold technique (not wrong by themselves; listed for review).
- stability: between the two repeats, the mean over the recipe's required techniques of the
  Jaccard overlap of the matched spans' places (both missing counts as 1).
"""

import hashlib
import html
import inspect
import json
import statistics
import sys
import time
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from recipes_api import techniques
from recipes_api.ai import EXPERT_MODEL, PROCESSING_MODEL, AIClient, Effort, OpenRouterClient
from recipes_api.parse_checks import ParsedRecipe
from recipes_api.recipe_view import reference_labels
from recipes_api.techniques import SYSTEM, label_techniques, method_lines

HERE = Path(__file__).parent / "techniques"
FIXTURES = Path(__file__).parents[1] / "tests" / "fixtures" / "parsed"
GOLD = HERE / "gold.json"
CONFIGS: dict[str, tuple[str, Effort]] = {
    "haiku-low": (PROCESSING_MODEL, "low"),
    "haiku-medium": (PROCESSING_MODEL, "medium"),
    "sonnet-low": (EXPERT_MODEL, "low"),
    "sonnet-medium": (EXPERT_MODEL, "medium"),
}
REPEATS = 2


def prompt_version() -> str:
    """A hash of everything the pass is told and how its answer is read."""
    code = "".join(
        inspect.getsource(f)
        for f in (techniques.user_message, techniques.method_lines, techniques.schema, techniques.valid_spans, techniques._add_tools)
    )
    return "techniques-" + hashlib.sha256((SYSTEM + code).encode()).hexdigest()[:6]


def recipes() -> dict[str, ParsedRecipe]:
    return {f.stem: json.loads(f.read_text()) for f in sorted(FIXTURES.glob("*.json"))}


def gold() -> dict[str, Any]:
    key: dict[str, Any] = json.loads(GOLD.read_text())["recipes"]
    return key


# ---------- run ----------


def run(clients: Mapping[str, AIClient], inputs: Mapping[str, ParsedRecipe], out: Path, workers: int = 6) -> list[str]:
    """The pass for every recipe x config x repeat not already in `out`, `workers` at a time
    (OpenRouter refuses Sonnet calls in parallel when credits are low: it reserves each call's
    max_tokens, so `--serial` runs one at a time)."""
    out.mkdir(parents=True, exist_ok=True)
    jobs = [
        (c, k, r)
        for k in inputs
        for c in clients
        for r in range(1, REPEATS + 1)
        if not (out / f"{k}--{c}--{r}.json").exists()
    ]

    def one(job: tuple[str, str, int]) -> str:
        config, name, rep = job
        started = time.monotonic()
        labelled = label_techniques(clients[config], inputs[name], effort=CONFIGS[config][1])
        seconds = round(time.monotonic() - started, 1)
        result = labelled.result
        saved = {
            "recipe": name,
            "config": config,
            "repeat": rep,
            "version": prompt_version(),
            "model": CONFIGS[config][0],
            "effort": CONFIGS[config][1],
            "ok": labelled.ok,
            "problem": labelled.problem,
            "spans": labelled.spans,
            "seconds": seconds,
            "input_tokens": result.input_tokens if result else 0,
            "output_tokens": result.output_tokens if result else 0,
            "cache_read_tokens": result.cache_read_tokens if result else 0,
            "cost": result.cost if result else 0.0,
            "stop_reason": result.stop_reason if result else None,
        }
        if not labelled.ok:  # keep failures out of the cache, so the next run tries again
            return f"{name} / {config} / {rep}: FAILED {labelled.problem} ({seconds} s)"
        (out / f"{name}--{config}--{rep}.json").write_text(json.dumps(saved, indent=1, ensure_ascii=False))
        return f"{name} / {config} / {rep}: {len(labelled.spans)} spans, ${saved['cost']:.4f}, {seconds:.0f} s"

    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(one, jobs))


def outputs(out: Path) -> list[dict[str, Any]]:
    return [json.loads(f.read_text()) for f in sorted(out.glob("*--*--*.json"))]


# ---------- scoring ----------


def _norm(tool: str) -> str:
    words = tool.lower().replace("-", " ").split()
    if words:
        last = words[-1]
        if last.endswith(("shes", "ches", "xes", "sses")):
            last = last[:-2]
        elif last.endswith("s") and not last.endswith("ss"):
            last = last[:-1]
        words[-1] = last
    return " ".join(words)


def tools_of(span: Mapping[str, Any]) -> list[str]:
    """A span's tool names: `relies_on` is [{tool, job}] (plain names in runs before jobs)."""
    return [str(t["tool"]) if isinstance(t, Mapping) else str(t) for t in span.get("relies_on") or []]


def tools_text(span: Mapping[str, Any]) -> str:
    """A span's tools with their jobs, for the review page."""
    return ", ".join(
        f"{t['tool']} ({t['job']})" if isinstance(t, Mapping) and t.get("job") else str(t["tool"] if isinstance(t, Mapping) else t)
        for t in span.get("relies_on") or []
    )


def tool_matches(predicted: str, gold_tool: Mapping[str, Any], strict: bool = False) -> bool:
    """A model may name alternatives in one tool ("pot or saucepan"): each counts."""
    names = [_norm(n) for n in [gold_tool["name"], *gold_tool["synonyms"]]]
    for part in predicted.replace("/", " or ").split(" or "):
        p = _norm(part)
        if any(p == g or (not strict and p.endswith(" " + g)) for g in names):
            return True
    return False


def _inside(t: Mapping[str, Any]) -> set[str]:
    return {*t["must_places"], *t["optional_places"]}


def match(spans: Sequence[Mapping[str, Any]], techs: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Gold technique id -> index of its matched span."""
    pairs = []
    for ti, t in enumerate(techs):
        must = set(t["must_places"])
        for si, s in enumerate(spans):
            overlap = len(must & set(s["places"]))
            if overlap:
                extra = len(set(s["places"]) - _inside(t))
                pairs.append((-overlap, extra, ti, si))
    pairs.sort()
    used_t: set[int] = set()
    used_s: set[int] = set()
    out: dict[str, int] = {}
    for _, _, ti, si in pairs:
        if ti in used_t or si in used_s:
            continue
        used_t.add(ti)
        used_s.add(si)
        out[techs[ti]["id"]] = si
    return out


def score_run(spans: Sequence[Mapping[str, Any]], techs: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    matched = match(spans, techs)
    must_total = must_hit = found_via_tools = tool_total = tool_hit = tool_hit_strict = found = 0
    wrong: list[str] = []
    over: list[str] = []
    per_tech: dict[str, Any] = {}
    for t in techs:
        si = matched.get(t["id"])
        span = spans[si] if si is not None else None
        places = set(span["places"]) if span else set()
        tools = tools_of(span) if span else []
        must = set(t["must_places"])
        bad = sorted(places & set(t["must_not_places"]))
        soft = sorted(places - _inside(t) - set(t["must_not_places"]))
        wrong += [f"{t['id']}:{p}" for p in bad]
        over += [f"{t['id']}:{p}" for p in soft]
        must_tools = [g for g in t["tools"] if g["must"]]
        # A technique split over spans that each name its tool ("preheat the oven" 7, "bake" 11)
        # is still reachable: chat's model can name every span relying on the gone tool.
        via_tools = set(places)
        for s in spans:
            if any(tool_matches(p, g) for p in tools_of(s) for g in must_tools):
                via_tools |= set(s["places"])
        tools_found = [g["name"] for g in must_tools if any(tool_matches(p, g) for p in tools)]
        tools_found_strict = [g["name"] for g in must_tools if any(tool_matches(p, g, True) for p in tools)]
        per_tech[t["id"]] = {
            "span": span["id"] if span else None,
            "missing_places": sorted(must - places),
            "wrong_places": bad,
            "over_places": soft,
            "missing_tools": [g["name"] for g in must_tools if g["name"] not in tools_found],
            "missing_even_via_tools": sorted(must - via_tools),
        }
        if t["required"]:
            must_total += len(must)
            must_hit += len(must & places)
            found += bool(span) and must <= places
            found_via_tools += must <= via_tools
            tool_total += len(must_tools)
            tool_hit += len(tools_found)
            tool_hit_strict += len(tools_found_strict)
    extras = [s["id"] for i, s in enumerate(spans) if i not in matched.values()]
    return {
        "required": sum(t["required"] for t in techs),
        "found": found,
        "found_via_tools": found_via_tools,
        "must_total": must_total,
        "must_hit": must_hit,
        "tool_total": tool_total,
        "tool_hit": tool_hit,
        "tool_hit_strict": tool_hit_strict,
        "wrong": wrong,
        "over": over,
        "extras": extras,
        "spans": len(spans),
        "per_tech": per_tech,
        "matched": {k: spans[v]["places"] for k, v in matched.items()},
    }


def _jaccard(a: Sequence[str] | None, b: Sequence[str] | None) -> float:
    if not a and not b:
        return 1.0
    sa, sb = set(a or []), set(b or [])
    return len(sa & sb) / len(sa | sb)


def score_all(outs: Sequence[Mapping[str, Any]], gold_key: Mapping[str, Any]) -> dict[str, Any]:
    """Per config: totals over every run, and per recipe."""
    by: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    for o in outs:
        by.setdefault((o["config"], o["recipe"]), []).append(o)
    result: dict[str, Any] = {}
    for config in CONFIGS:
        runs = [(o, score_run(o["spans"], gold_key[o["recipe"]]["techniques"])) for o in outs if o["config"] == config]
        if not runs:
            continue
        stab = []
        for name, g in gold_key.items():
            mine = sorted(by.get((config, name), []), key=lambda o: o["repeat"])
            if len(mine) < 2:
                continue
            a, b = (score_run(o["spans"], g["techniques"])["matched"] for o in mine[:2])
            req = [t["id"] for t in g["techniques"] if t["required"]]
            stab.append(statistics.mean(_jaccard(a.get(i), b.get(i)) for i in req))
        n = len(runs)
        result[config] = {
            "runs": n,
            "place_recall": sum(s["must_hit"] for _, s in runs) / sum(s["must_total"] for _, s in runs),
            "found": sum(s["found"] for _, s in runs),
            "found_via_tools": sum(s["found_via_tools"] for _, s in runs),
            "required": sum(s["required"] for _, s in runs),
            "wrong_per_run": sum(len(s["wrong"]) for _, s in runs) / n,
            "over_per_run": sum(len(s["over"]) for _, s in runs) / n,
            "tool_recall": sum(s["tool_hit"] for _, s in runs) / sum(s["tool_total"] for _, s in runs),
            "tool_recall_strict": sum(s["tool_hit_strict"] for _, s in runs) / sum(s["tool_total"] for _, s in runs),
            "extras_per_run": sum(len(s["extras"]) for _, s in runs) / n,
            "spans_per_run": sum(s["spans"] for _, s in runs) / n,
            "stability": statistics.mean(stab) if stab else None,
            "median_seconds": statistics.median(o["seconds"] for o, _ in runs),
            "cost_per_recipe": sum(o["cost"] for o, _ in runs) / n,
            "median_in": statistics.median(o["input_tokens"] for o, _ in runs),
            "median_out": statistics.median(o["output_tokens"] for o, _ in runs),
            "per_run": {f"{o['recipe']}--{o['repeat']}": {k: v for k, v in s.items() if k != "matched"} for o, s in runs},
        }
    return result


def table(scores: Mapping[str, Any]) -> str:
    head = (
        f"{'config':14} {'place rec':>9} {'found':>7} {'via tools':>9} {'wrong/run':>9} {'over/run':>8} {'tool rec':>8} "
        f"{'strict':>6} {'extras/run':>10} {'stability':>9} {'med s':>6} {'$/recipe':>8} {'med out tok':>11}"
    )
    lines = [head]
    for c, s in scores.items():
        lines.append(
            f"{c:14} {s['place_recall']:>9.0%} {str(s['found']) + '/' + str(s['required']):>7} {str(s['found_via_tools']) + '/' + str(s['required']):>9} {s['wrong_per_run']:>9.1f} "
            f"{s['over_per_run']:>8.1f} {s['tool_recall']:>8.0%} {s['tool_recall_strict']:>6.0%} {s['extras_per_run']:>10.1f} "
            f"{s['stability'] if s['stability'] is not None else float('nan'):>9.2f} {s['median_seconds']:>6.1f} "
            f"{s['cost_per_recipe']:>8.4f} {s['median_out']:>11.0f}"
        )
    return "\n".join(lines)


# ---------- the review page ----------


def _places_html(places: Sequence[str], t: Mapping[str, Any] | None) -> str:
    out = []
    for p in places:
        cls = ""
        if t is not None:
            cls = (
                "must"
                if p in t["must_places"]
                else "opt"
                if p in t["optional_places"]
                else "bad"
                if p in t["must_not_places"]
                else "over"
            )
        out.append(f'<span class="pl {cls}">{html.escape(p)}</span>')
    return " ".join(out)


def review_page(inputs: Mapping[str, ParsedRecipe], outs: Sequence[Mapping[str, Any]], version: str, scores: Mapping[str, Any]) -> str:
    gold_key = gold()
    configs = [c for c in CONFIGS if c in scores]
    summary = "".join(
        f"<tr><th>{c}</th><td>{s['place_recall']:.0%}</td><td>{s['found']}/{s['required']}</td><td>{s['found_via_tools']}/{s['required']}</td><td>{s['wrong_per_run']:.1f}</td>"
        f"<td>{s['over_per_run']:.1f}</td><td>{s['tool_recall']:.0%}</td><td>{s['extras_per_run']:.1f}</td>"
        f"<td>{s['stability']:.2f}</td><td>{s['median_seconds']:.1f} s</td><td>${s['cost_per_recipe']:.4f}</td></tr>"
        for c, s in scores.items()
    )
    sections = []
    for name, recipe in inputs.items():
        techs = gold_key[name]["techniques"]
        by_id = {t["id"]: t for t in techs}
        mine = {(o["config"], o["repeat"]): o for o in outs if o["recipe"] == name}
        cols = [(c, r) for c in configs for r in range(1, REPEATS + 1) if (c, r) in mine]
        scored = {k: score_run(o["spans"], techs) for k, o in mine.items()}
        head = "".join(f"<th>{c}<br><small>run {r}</small></th>" for c, r in cols)
        rows = []
        for t in techs:
            must_tools = ", ".join(g["name"] for g in t["tools"] if g["must"]) or "–"
            cells = []
            for k in cols:
                sc = scored[k]["per_tech"][t["id"]]
                if sc["span"] is None:
                    cells.append('<td class="miss">not found</td>')
                    continue
                span = next(s for s in mine[k]["spans"] if s["id"] == sc["span"])
                flags = []
                if sc["missing_places"]:
                    flags.append(f'<div class="warn">missing {", ".join(sc["missing_places"])}</div>')
                if sc["missing_tools"]:
                    flags.append(f'<div class="warn">no {", ".join(sc["missing_tools"])}</div>')
                cells.append(
                    f"<td><b>{html.escape(span['name'])}</b><div>{_places_html(span['places'], t)}</div>"
                    f"<div class=tools>{html.escape(tools_text(span))}</div>{''.join(flags)}</td>"
                )
            rows.append(
                f'<tr class="{"req" if t["required"] else "opt"}"><th>{t["id"]}{"" if t["required"] else " <small>(optional)</small>"}<br>'
                f"{html.escape(t['name'])}<div class=gold>must {', '.join(t['must_places'])}"
                f"{'; optional ' + ', '.join(t['optional_places']) if t['optional_places'] else ''}"
                f"{'; not ' + ', '.join(t['must_not_places']) if t['must_not_places'] else ''}<br>tools: {html.escape(must_tools)}</div></th>"
                f"{''.join(cells)}</tr>"
            )
        extra_cells = []
        for k in cols:
            ex = [s for s in mine[k]["spans"] if s["id"] in scored[k]["extras"]]
            extra_cells.append(
                "<td>"
                + "".join(
                    f"<div class=ex><b>{html.escape(s['name'])}</b> {_places_html(s['places'], None)}"
                    f"<div class=tools>{html.escape(tools_text(s))}</div></div>"
                    for s in ex
                )
                + "</td>"
            )
        rows.append(f"<tr><th>Extras<br><small>(match no gold technique)</small></th>{''.join(extra_cells)}</tr>")
        meta = "".join(
            f"<td><small>{mine[k]['seconds']} s, {mine[k]['output_tokens']} out tok, ${mine[k]['cost']:.4f}</small></td>" for k in cols
        )
        rows.append(f"<tr><th>Call</th>{meta}</tr>")
        labels = reference_labels(recipe)
        method = "".join(f"<li>{html.escape(line)}</li>" for line in method_lines(recipe["method"], labels))
        sections.append(
            f"<section><h2>{html.escape(recipe['title'])}</h2>"
            f"<details><summary>The Method with its places</summary><ul class=method>{method}</ul></details>"
            f"<div class=scroll><table class=grid><tr><th>Gold technique</th>{head}</tr>{''.join(rows)}</table></div></section>"
        )
    return (
        PAGE.replace("%VERSION%", version)
        .replace("%SUMMARY%", summary)
        .replace("%BODY%", "".join(sections))
    )


PAGE = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Technique review %VERSION%</title><style>
body{font:14px/1.5 system-ui,sans-serif;margin:0;padding:24px;color:#222;background:#fafafa}
h1{font-size:22px;margin:0}.lede{color:#555;max-width:90ch}h2{font-size:19px;border-top:2px solid #222;padding-top:12px;margin-top:32px}
table{border-collapse:collapse;background:#fff}td,th{border:1px solid #ddd;padding:6px 8px;vertical-align:top;text-align:left}
.grid th:first-child{min-width:220px;max-width:260px}.grid td{min-width:170px;max-width:220px;font-size:13px}
.scroll{overflow-x:auto}.gold{font-weight:400;font-size:12px;color:#555;margin-top:4px}tr.opt th{color:#777}
.pl{display:inline-block;border-radius:4px;padding:0 4px;margin:1px 0;font:12px ui-monospace,monospace;background:#eee}
.pl.must{background:#cfe9d3}.pl.opt{background:#e3eefb}.pl.bad{background:#f6b8ad}.pl.over{background:#fbe3c0}
.tools{color:#555;font-size:12px;margin-top:2px}.warn{color:#a3301b;font-size:12px}.miss{color:#a3301b;background:#fdf1ef}
.ex{margin-bottom:6px}.method{font-size:13px}summary{cursor:pointer}.legend .pl{margin-right:6px}</style>
<h1>Technique pass review: prompt %VERSION%</h1>
<p class=lede>Each row is a technique from the blind gold key; each column one run of one config (model and effort), two runs each.
A cell is the predicted span matched to that technique: its name, its places and the tools it relies on.
<span class=legend><span class="pl must">must</span><span class="pl opt">optional</span><span class="pl bad">must not</span><span class="pl over">outside the technique</span></span>
Scores are computed in code (<code>evals/technique_eval.py score</code>); this page is for checking them by eye.</p>
<table><tr><th>config</th><th>place recall</th><th>found (one span)</th><th>found (spans sharing its tool)</th><th>wrong / run</th><th>over-reach / run</th><th>tool recall</th><th>extras / run</th><th>stability</th><th>median latency</th><th>cost / recipe</th></tr>%SUMMARY%</table>
%BODY%"""


# ---------- command line ----------


def main(argv: Sequence[str]) -> None:
    import os

    from dotenv import dotenv_values

    command, args = (list(argv) or ["score"])[0], list(argv)[1:]
    out = HERE / prompt_version()
    if command == "run":
        workers = 1 if "--serial" in args else 6
        args = [a for a in args if a != "--serial"]
        env = {**{k: v for k, v in dotenv_values(Path(__file__).parents[2] / ".env").items() if v}, **os.environ}
        if unknown := [c for c in args if c not in CONFIGS]:
            raise SystemExit(f"Unknown config {', '.join(unknown)}: choose from {', '.join(CONFIGS)}")
        clients: dict[str, AIClient] = {}
        for c in args or list(CONFIGS):
            client = OpenRouterClient.from_env(env, CONFIGS[c][0])
            if client is None:
                raise SystemExit("No OpenRouter key: set OPENROUTER_KEY in .env")
            clients[c] = client
        for line in run(clients, recipes(), out, workers):
            print(line, flush=True)
        spent = sum(o["cost"] for o in outputs(out))
        print(f"version {out.name}: ${spent:.3f} spent on its outputs")
    elif command == "score":
        scores = score_all(outputs(out), gold())
        (out / "scores.json").write_text(json.dumps(scores, indent=1))
        print(f"version {out.name}")
        print(table(scores))
    elif command == "review":
        scores = score_all(outputs(out), gold())
        path = HERE / f"review-{out.name}.html"
        path.write_text(review_page(recipes(), outputs(out), out.name, scores))
        print("wrote", path)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
