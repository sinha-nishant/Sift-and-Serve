"""Technique spans (spec-reader-chat §4, §7.2; CONTEXT.md "Technique span"): groups of whole Steps
of a Method ("3": the Step's own text and all its Sub-steps) that together carry out one technique,
each with
a free-text name, how it is done, and every tool or appliance it relies on, the ones the recipe
never lists as Equipment included (a saucepan, a heat-proof bowl, the stove), each with its job in
this technique ("heat-proof bowl": "sits over simmering water"). The same tool may have another
job in another technique. Only the chat's model reads the jobs, never the Reader.

Recipe chat reads them so that a change to how a technique is done reaches every place of it
(`chat_checks`' coverage and stale-words checks), not only the places the model thought of.

- **Whole Steps** (`whole_steps`): a span's places are Steps ("3"), never Sub-steps, so the
  chat rewrites a technique's Step as one unit (`chat_edits`' `step` op) and may drop, add or
  reorder its Sub-steps. Code makes them so wherever spans come in: the pass's answer
  (`valid_spans`) and spans stored or labelled before (`spans_at`, `whole_step_spans`): any
  "3.x" is "3", deduped, in document order. So older labels need no new pass.
- **The pass** (`label_techniques`): one structured-output call on a Method, with a short prompt
  and a few examples, no fixed list of techniques. `places` is an enum of the Method's Steps.
  Code then checks the answer (`valid_spans`): places made whole Steps, unknown ones dropped,
  places and tools deduped (a tool by name), spans in document order, ids `t1`, `t2`... It never
  raises: a failed call answers no spans and says why (`Labelled.problem`).
- **Model and effort** are parameters, with one constant each to change (`TECHNIQUE_MODEL`, Sonnet;
  `TECHNIQUE_EFFORT`, low). The model is the client's: `technique_client(env, model)`. The call
  asks for at most TECHNIQUE_MAX_TOKENS (an answer is about 500-900 tokens), so OpenRouter
  reserves little credit for it.
- **Where they are kept**: in the Version's own JSON (`recipe_versions.content["techniques"]`),
  by Level, each with the hash of the Method it was labelled from (`method_hash`), so the chat
  reads the spans of the Version it shows and no table changes. A Level whose Method matches one
  already labelled (an earlier Version's, or another Level's) reuses those spans with no call.
  The hash covers the spans' shape too (`SPANS_SHAPE`): spans stored in an older shape (tools
  without jobs) match no Method, so they count as missing and are labelled again.
- **When**: after each Publish is saved (`TechniqueLabeller.after_publish`, in the background, so
  a Publish never waits for it or fails with it); lazily when a chat opens on a Version without
  them (`TechniqueLabeller.ensure`); and by hand for published Versions from before:
  `uv run python -m recipes_api.techniques backfill` from `api/` (`--dry-run` lists them).
  A Version whose pass failed simply has no spans; its chat turns then have no coverage check.
"""

import argparse
import hashlib
import json
import logging
import os
import sys
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from psycopg.types.json import Jsonb

from recipes_api import ai_usage
from recipes_api.ai import EXPERT_MODEL, AIClient, AIError, AIResult, Effort, OpenRouterClient
from recipes_api.chat_edits import LEVELS, original_method, places_of
from recipes_api.db import Database
from recipes_api.recipe_view import reference_labels, render_text

logger = logging.getLogger("uvicorn.error")

# The eval decides these; each is the one place to change.
TECHNIQUE_MODEL = EXPERT_MODEL
TECHNIQUE_EFFORT: Effort = "low"
# An answer is about 500-900 tokens (thinking included, at low effort); OpenRouter reserves
# credit for the whole of max_tokens, so this call asks for little.
TECHNIQUE_MAX_TOKENS = 4000
# Part of `method_hash`: spans stored in an older shape match no Method and are labelled again.
# 2: `relies_on` is [{tool, job}] (1 was plain tool names).
SPANS_SHAPE = 2
# A Method rarely carries more; anything past it is dropped.
MAX_SPANS = 20
# How long a Version whose pass failed waits before `ensure` tries it again.
RETRY_AFTER_SECONDS = 600.0

Method = Sequence[Mapping[str, Any]]
Span = dict[str, Any]

SYSTEM = """You read the Method of a recipe and mark its techniques, so that someone who has to do a technique another way (because they lack a tool) can find every place that must change.

A technique is one job done one way: "melt chocolate over a water bath", "whip cream with a hand mixer", "sift the dry ingredients", "proof the dough in a warm oven". Mark each technique that relies on a tool, vessel or appliance, or that runs over more than one Step. Places are whole Steps: "3" is Step 3 with all its Sub-steps (3.1, 3.2...), so a technique in any of a Step's Sub-steps takes the whole Step.

For each technique:
- name: a few words saying what is done and how.
- how: one short sentence on how this Method does it.
- places: every Step that carries it out, including the Steps that set up, watch or finish it. Leave out Steps that only use its result.
- relies_on: every tool, vessel and appliance it needs, including ones the recipe never lists as Equipment (a pot, a heat-proof bowl, the stove, the oven). For each, tool: its plain name; job: a few words on what it does in this technique ("sits over simmering water", "holds the dry ingredients"). The same tool may do a different job in another technique.

Examples, from other recipes:
- "4: Make the custard. 4.1: Whisk the yolks and sugar in a heat-proof bowl. 4.2: Set the bowl over a pot of barely simmering water. 4.3: Stir until it coats a spoon, then lift it off the heat." One technique: "cook custard over a water bath", places 4, relies_on pot (holds the simmering water), heat-proof bowl (sits over the simmering water), stove (heats the water), whisk (mixes the yolks and sugar).
- "2: Beat the butter and sugar with a stand mixer until pale, about 4 minutes." One technique: "cream butter and sugar with a stand mixer", places 2, relies_on stand mixer (beats the butter and sugar).
- "6: Toast the walnuts in a dry skillet over medium heat, then chop them. 7: Fold them into the batter." One technique: "toast nuts in a skillet", places 6, relies_on skillet (holds the nuts over the heat), stove (heats the skillet), knife (chops the toasted nuts). Step 7 only uses the nuts.

A Step may belong to two techniques. Give no technique for a Step that needs nothing but the ingredients and a bowl or spoon to stir."""


# ---------- the Method as the model reads it ----------


def method_hash(method: Method) -> str:
    """A Method's fingerprint: its texts and Sub-steps, stripped, and the spans' shape
    (`SPANS_SHAPE`). Spans are kept with it, so a Method edited since they were labelled, or
    spans of an older shape, are labelled again."""
    canonical = [{"text": str(s["text"]).strip(), "substeps": [str(x).strip() for x in s["substeps"]]} for s in method]
    shaped = {"spans_shape": SPANS_SHAPE, "method": canonical}
    return hashlib.sha256(json.dumps(shaped, ensure_ascii=False).encode()).hexdigest()


def _labels(recipe: Mapping[str, Any], added_refs: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, str]]:
    return reference_labels({**recipe, "refs": [*recipe["refs"], *added_refs]})


def step_of(place: str) -> str:
    """The Step a place is in: "3" for "3", "3.2" or "3.2.1"."""
    return str(place).strip().partition(".")[0]


def whole_steps(places: Iterable[Any]) -> list[str]:
    """Places as whole Steps: each "3.x" is "3", deduped, in the order first given."""
    return list(dict.fromkeys(step_of(p) for p in places if isinstance(p, str) and step_of(p)))


def step_places(method: Method) -> list[str]:
    """A Method's Steps, as span places: "1", "2"..."""
    return [str(n) for n in range(1, len(method) + 1)]


def whole_step_spans(spans: Iterable[Mapping[str, Any]], method: Method | None = None) -> list[Span]:
    """Stored spans with whole-Step places (`whole_steps`), in document order; with `method`,
    Steps it doesn't have dropped, and a span left with none dropped. Ids, names and tools stay
    as they were (a chat's answers name spans by id)."""
    known = set(step_places(method)) if method is not None else None
    out = []
    for span in spans:
        places = sorted(whole_steps(span.get("places") or []), key=lambda p: int(p) if p.isdigit() else 0)
        if known is not None:
            places = [p for p in places if p in known]
        if places:
            out.append({**span, "places": places})
    return out


def method_lines(method: Method, labels: Mapping[str, Mapping[str, str]]) -> list[str]:
    """The Method with its places, placeholders written as their words: "3: ...", "3.1: ..."."""
    out = []
    for n, step in enumerate(method, 1):
        out.append(f"{n}: {render_text(str(step['text']), dict(labels))}")  # type: ignore[arg-type]
        out += [f"{n}.{k}: {render_text(str(t), dict(labels))}" for k, t in enumerate(step["substeps"], 1)]  # type: ignore[arg-type]
    return out


def user_message(recipe: Mapping[str, Any], method: Method, added_refs: Sequence[Mapping[str, Any]] = ()) -> str:
    """The recipe's title, its Equipment list and its Method with places, in plain words."""
    labels = _labels(recipe, added_refs)
    equipment = ", ".join(str(e["name"]) for e in recipe.get("equipment", [])) or "none listed"
    return "\n".join(
        [f"Recipe: {recipe.get('title', '')}", f"Equipment the recipe lists: {equipment}", "", "Method:", *method_lines(method, labels)]
    )


def schema(method: Method) -> dict[str, Any]:
    """The answer's strict schema: `places` an enum of this Method's places."""
    text = {"type": "string"}

    def obj(properties: dict[str, Any]) -> dict[str, Any]:
        return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}

    span = obj(
        {
            "name": text,
            "how": text,
            "places": {"type": "array", "items": {"type": "string", "enum": step_places(method)}},
            "relies_on": {"type": "array", "items": obj({"tool": text, "job": text})},
        }
    )
    return obj({"techniques": {"type": "array", "items": span}})


# ---------- checking the answer ----------


def _clean(text: Any) -> str:
    return " ".join(str(text).split()) if isinstance(text, str) else ""


def _add_tools(tools: list[dict[str, str]], raw_tools: Any) -> None:
    """Each {tool, job} not in `tools` yet (by tool name, any case), blanks dropped. A job left
    blank stays blank; a tool named twice keeps its first job, or the first one given."""
    for raw in raw_tools if isinstance(raw_tools, list) else []:
        if not isinstance(raw, Mapping):
            continue
        tool, job = _clean(raw.get("tool")), _clean(raw.get("job"))
        if not tool:
            continue
        same = next((t for t in tools if t["tool"].lower() == tool.lower()), None)
        if same is None:
            tools.append({"tool": tool, "job": job})
        elif not same["job"]:
            same["job"] = job


def tool_names(span: Mapping[str, Any]) -> list[str]:
    """A span's tools by name."""
    raw = span.get("relies_on")
    return [str(t["tool"]) for t in raw if isinstance(t, Mapping) and t.get("tool")] if isinstance(raw, list) else []


def valid_spans(raw: Any, method: Method) -> list[Span]:
    """The model's techniques as spans, checked in code: places made whole Steps ("3.1" is
    "3", `whole_steps`), Steps that aren't the Method's dropped and the rest deduped and put in
    document order; tools deduped by name (any case) and
    blanks dropped; a span with no name or no place left is dropped, and one with the same places
    as an earlier one joins it (its tools added). Spans are in document order (by first place,
    then last), at most MAX_SPANS, with ids t1, t2..."""
    order = {place: i for i, place in enumerate(step_places(method))}
    items = raw.get("techniques") if isinstance(raw, Mapping) else None
    spans: list[Span] = []
    by_places: dict[tuple[str, ...], Span] = {}
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, Mapping):
            continue
        name = _clean(item.get("name"))
        raw_places = item.get("places")
        places = sorted(
            {p for p in whole_steps(raw_places) if p in order} if isinstance(raw_places, list) else set(),
            key=order.__getitem__,
        )
        if not name or not places:
            continue
        key = tuple(places)
        if key in by_places:
            _add_tools(by_places[key]["relies_on"], item.get("relies_on"))
            continue
        tools: list[dict[str, str]] = []
        _add_tools(tools, item.get("relies_on"))
        span: Span = {"name": name, "how": _clean(item.get("how")), "places": places, "relies_on": tools}
        by_places[key] = span
        spans.append(span)
    spans.sort(key=lambda s: (order[s["places"][0]], order[s["places"][-1]]))
    return [{"id": f"t{n}", **s} for n, s in enumerate(spans[:MAX_SPANS], 1)]


# ---------- the pass ----------


@dataclass
class Labelled:
    """One pass's spans, the hash of the Method they belong to, and the call (None if it never
    answered). `problem` says why there are no spans when the pass failed."""

    spans: list[Span]
    method_hash: str
    effort: Effort
    result: AIResult | None = None
    problem: str | None = None

    @property
    def model(self) -> str:
        return self.result.model if self.result is not None else ""

    @property
    def ok(self) -> bool:
        return self.problem is None

    def stored(self) -> dict[str, Any]:
        """As a Version keeps it, under its Level."""
        return {"method_hash": self.method_hash, "model": self.model, "effort": self.effort, "spans": self.spans}


def _ignore(_: Any) -> None:
    pass


def label_techniques(
    ai: AIClient,
    recipe: Mapping[str, Any],
    *,
    method: Method | None = None,
    added_refs: Sequence[Mapping[str, Any]] = (),
    effort: Effort = TECHNIQUE_EFFORT,
) -> Labelled:
    """Mark the technique spans of `method` (the recipe's own Hobbyist `method` by default) in
    one call to `ai` at `effort`; the model is `ai`'s (`technique_client`). `recipe` is a parsed
    Recipe or a Version's `content["recipe"]`: its References give the placeholders their words,
    with a Revision's own `added_refs`. Never raises: a failed call or an unreadable answer
    answers no spans, with its `problem`."""
    method = recipe["method"] if method is None else method
    digest = method_hash(method)
    if not places_of(method):
        return Labelled([], digest, effort)
    started = time.monotonic()
    try:
        with ai_usage.scope(kind="techniques"):
            result = ai.stream_json(
                system=SYSTEM,
                user=user_message(recipe, method, added_refs),
                schema=schema(method),
                on_thinking=_ignore,
                on_text=_ignore,
                effort=effort,
                max_tokens=TECHNIQUE_MAX_TOKENS,
            )
    except AIError as exc:
        return Labelled([], digest, effort, problem=exc.message)
    except Exception as exc:  # never into a Publish
        logger.exception("Technique pass failed")
        return Labelled([], digest, effort, problem=type(exc).__name__)
    logger.info(
        "Technique pass: %.0f s, %d in / %d out tokens, about $%.4f, stop_reason %s",
        time.monotonic() - started,
        result.input_tokens,
        result.output_tokens,
        result.cost,
        result.stop_reason,
    )
    if result.stop_reason != "end_turn":
        return Labelled([], digest, effort, result, problem=f"stopped: {result.stop_reason}")
    try:
        raw = json.loads(result.text)
    except json.JSONDecodeError:
        return Labelled([], digest, effort, result, problem="the answer isn't valid JSON")
    return Labelled(valid_spans(raw, method), digest, effort, result)


def technique_client(env: Mapping[str, str], model: str = TECHNIQUE_MODEL) -> OpenRouterClient | None:
    """The client the pass runs on (None without OPENROUTER_KEY)."""
    return OpenRouterClient.from_env(env, model)


# ---------- reading a Version's spans ----------


def level_method(content: Mapping[str, Any], level: str) -> list[dict[str, Any]]:
    """The Method at `level` as the chat shows it (Hobbyist's when there is no Revision)."""
    return list(original_method(content, level))


def _added_refs(content: Mapping[str, Any], level: str) -> list[Mapping[str, Any]]:
    revision = content.get("revisions", {}).get(level) if level != "hobbyist" else None
    return list(revision.get("new_refs", [])) if revision else []


def spans_at(content: Mapping[str, Any], level: str) -> list[Span]:
    """The Version's spans at `level`, their places whole Steps (`whole_step_spans`: spans
    labelled before by Sub-step read the same), or [] when it has none for that Level's Method
    (never labelled, the pass failed, or labelled from another Method)."""
    method = level_method(content, level)
    stored = (content.get("techniques") or {}).get(level)
    if not isinstance(stored, Mapping) or stored.get("method_hash") != method_hash(method):
        return []
    spans = stored.get("spans")
    return whole_step_spans([s for s in spans if isinstance(s, Mapping)], method) if isinstance(spans, list) else []


def missing_levels(content: Mapping[str, Any]) -> list[str]:
    """The Levels whose Method has no spans labelled from it yet."""
    stored = content.get("techniques") or {}
    out = []
    for level in LEVELS:
        if level != "hobbyist" and level not in content.get("revisions", {}):
            continue
        entry = stored.get(level)
        if not isinstance(entry, Mapping) or entry.get("method_hash") != method_hash(level_method(content, level)):
            out.append(level)
    return out


def known_labels(contents: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Every stored labelling by its Method's hash, from Versions' `techniques`."""
    found: dict[str, dict[str, Any]] = {}
    for content in contents:
        for entry in (content.get("techniques") or {}).values():
            if isinstance(entry, Mapping) and isinstance(entry.get("method_hash"), str):
                found.setdefault(entry["method_hash"], dict(entry))
    return found


def label_content(
    ai: AIClient, content: Mapping[str, Any], known: Mapping[str, Mapping[str, Any]] | None = None, effort: Effort = TECHNIQUE_EFFORT
) -> tuple[dict[str, dict[str, Any]], list[Labelled]]:
    """The labelling of each Level `missing_levels` names: reused from `known` (by Method hash)
    or another Level of this Version when its Method is the same, else one pass each. Answers
    what to store by Level (a failed pass stores nothing, so it is tried again later) and the
    passes run."""
    known = dict(known or {})
    out: dict[str, dict[str, Any]] = {}
    runs: list[Labelled] = []
    for level in missing_levels(content):
        method = level_method(content, level)
        digest = method_hash(method)
        if digest in known:
            out[level] = dict(known[digest])
            continue
        labelled = label_techniques(ai, content["recipe"], method=method, added_refs=_added_refs(content, level), effort=effort)
        runs.append(labelled)
        if labelled.ok:
            out[level] = labelled.stored()
            known[digest] = out[level]
        else:
            logger.warning("Technique pass for the %s Method failed: %s", level, labelled.problem)
    return out, runs


# ---------- storing them with a Version ----------


def _contents(conn: Any, sql: str, params: tuple[Any, ...]) -> list[Mapping[str, Any]]:
    return [row[0] for row in conn.execute(sql, params).fetchall()]


def store(conn: Any, version_id: int, by_level: Mapping[str, Mapping[str, Any]]) -> None:
    """Adds the Levels' spans to the Version's `techniques`, keeping the other Levels'."""
    if not by_level:
        return
    conn.execute(
        "update recipe_versions set content = jsonb_set(content, '{techniques}',"
        " coalesce(content -> 'techniques', '{}'::jsonb) || %s::jsonb) where id = %s",
        (Jsonb(dict(by_level)), version_id),
    )


def label_version(conn_factory: Callable[[], Any], ai: AIClient, version_id: int, effort: Effort = TECHNIQUE_EFFORT) -> int:
    """Labels the Version's Levels that have no spans for their Method, reusing the Recipe's
    earlier labellings, and stores them. The AI calls run with no transaction open. Returns how
    many Levels it stored."""
    with conn_factory() as conn:
        row = conn.execute("select recipe_id, content from recipe_versions where id = %s", (version_id,)).fetchone()
        if row is None:
            return 0
        recipe_id, content = row
        if not missing_levels(content):
            return 0
        known = known_labels(
            _contents(
                conn,
                "select content from recipe_versions where recipe_id = %s and content ? 'techniques' order by number desc",
                (recipe_id,),
            )
        )
    with ai_usage.scope(recipe_id=recipe_id, version_id=version_id):
        by_level, _ = label_content(ai, content, known, effort)
    with conn_factory() as conn:
        store(conn, version_id, by_level)
    return len(by_level)


def versions_to_backfill(conn: Any) -> list[int]:
    """Published Versions that lack spans for a Level: each published Recipe's latest Version,
    and any Version an open signed-in chat is on."""
    rows = conn.execute(
        "select v.id, v.content from recipe_versions v join recipes r on r.id = v.recipe_id"
        " where r.state = 'published' and (v.number = (select max(number) from recipe_versions w where w.recipe_id = v.recipe_id)"
        " or exists (select 1 from recipe_chats c where c.version_id = v.id and c.cleared_at is null))"
        " order by v.id",
    ).fetchall()
    return [version_id for version_id, content in rows if missing_levels(content)]


# ---------- in the app ----------


@dataclass
class TechniqueLabeller:
    """Runs the pass in the background for the app: after a Publish, and lazily for a chat on a
    Version without spans. Never raises; one run per Version at a time, and a Version whose pass
    failed waits RETRY_AFTER_SECONDS before `ensure` tries it again."""

    database: Database
    ai: AIClient | None
    effort: Effort = TECHNIQUE_EFFORT
    submit: Callable[[Callable[[], None]], object] | None = None
    clock: Callable[[], float] = time.monotonic
    _running: set[int] = field(default_factory=set)
    _tried: dict[int, float] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _executor: ThreadPoolExecutor | None = None

    def __post_init__(self) -> None:
        if self.submit is None:
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="techniques")
            self.submit = self._executor.submit

    def shutdown(self) -> None:
        if self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)

    def after_publish(self, recipe_id: int, by: str | None = None) -> None:
        """After a Publish is saved: label the Recipe's latest Version. Never raises."""
        del by
        self._start(lambda: self._latest(recipe_id), None)

    def ensure(self, version_id: int, content: Mapping[str, Any]) -> None:
        """A chat is on this Version: label it in the background if a Level lacks spans. Never
        raises, and never makes the chat wait."""
        try:
            if not missing_levels(content):
                return
        except Exception:
            logger.exception("Couldn't read the techniques of Version %s", version_id)
            return
        with self._lock:
            tried = self._tried.get(version_id)
            if tried is not None and self.clock() - tried < RETRY_AFTER_SECONDS:
                return
        self._start(lambda: version_id, version_id)

    def _latest(self, recipe_id: int) -> int | None:
        with self.database.connection() as conn:
            row = conn.execute(
                "select id from recipe_versions where recipe_id = %s order by number desc limit 1", (recipe_id,)
            ).fetchone()
        return None if row is None else int(row[0])

    def _start(self, which: Callable[[], int | None], version_id: int | None) -> None:
        if self.ai is None or self.submit is None:
            return
        if version_id is not None:
            with self._lock:
                if version_id in self._running:
                    return
                self._running.add(version_id)
                self._tried[version_id] = self.clock()
        try:
            self.submit(lambda: self._run(which, version_id))
        except Exception:
            logger.exception("Technique pass not queued")
            self._done(version_id)

    def _done(self, version_id: int | None) -> None:
        if version_id is not None:
            with self._lock:
                self._running.discard(version_id)

    def _run(self, which: Callable[[], int | None], claimed: int | None) -> None:
        try:
            version_id = which()
            if version_id is None or self.ai is None:
                return
            stored = label_version(self.database.connection, self.ai, version_id, self.effort)
            if stored:
                logger.info("Technique spans stored for %d Level(s) of Version %s", stored, version_id)
        except Exception:
            logger.exception("Technique pass failed")
        finally:
            self._done(claimed)


# ---------- the backfill, by hand ----------


def backfill(database: Database, ai: AIClient | None, *, dry_run: bool = False, effort: Effort = TECHNIQUE_EFFORT) -> list[int]:
    """Labels every Version `versions_to_backfill` finds, one at a time (only lists them with
    `dry_run`, or with no AI client). Returns their ids."""
    with database.connection() as conn:
        found = versions_to_backfill(conn)
    if dry_run or ai is None:
        return found
    for version_id in found:
        stored = label_version(database.connection, ai, version_id, effort)
        logger.info("Version %s: %d Level(s) labelled", version_id, stored)
    return found


def _env() -> dict[str, str]:
    try:
        from dotenv import dotenv_values
    except ImportError:  # a dev dependency: on the server the environment has them
        return dict(os.environ)
    repo_env = Path(__file__).resolve().parents[3] / ".env"
    return {**{k: v for k, v in dotenv_values(repo_env).items() if v}, **os.environ}


def main(argv: Sequence[str] | None = None) -> int:
    """`python -m recipes_api.techniques backfill [--dry-run]`: the database URL and
    OPENROUTER_KEY from the environment, else from the repo's `.env` (as the evals read them)."""
    parser = argparse.ArgumentParser(prog="python -m recipes_api.techniques")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("backfill", help="label published Versions that have no technique spans")
    run.add_argument("--dry-run", action="store_true", help="list the Versions, call nothing")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    env = _env()
    ai = technique_client(env)
    if ai is None and not args.dry_run:
        print("Set OPENROUTER_KEY first.", file=sys.stderr)
        return 1
    database = Database.from_env(env)
    database.open()
    # Each pass's usage as an `ai_calls` row, as in the app (`ai_usage`).
    recorder = ai_usage.Recorder(ai_usage.database_writer(database))
    ai_usage.install(recorder)
    try:
        found = backfill(database, ai, dry_run=args.dry_run)
    finally:
        ai_usage.uninstall()  # writes what is queued, for at most 2 s
        database.close()
    listed = ", ".join(map(str, found)) or "none"
    print(f"{'Would label' if args.dry_run else 'Labelled'} {len(found)} Version(s): {listed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
