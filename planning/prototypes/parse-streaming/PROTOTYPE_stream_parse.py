"""PROTOTYPE — throwaway. Streams the real parse call and records when each part of the JSON starts arriving,
to see what progress messages the Publishing UI could show honestly. Run: python3 -I PROTOTYPE_stream_parse.py <recipe.rtf|.md>"""
import json, re, subprocess, sys, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "revision-prompts"))
import PROTOTYPE_revision_prompts as P
src = Path(sys.argv[1])
text = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(src)], capture_output=True, text=True).stdout if src.suffix == ".rtf" else src.read_text()
body = {"model": P.MODEL, "max_tokens": 32000, "system": P.PARSE_SYSTEM, "messages": [{"role": "user", "content": text}], "stream": True,
        "thinking": {"type": "adaptive", "display": "summarized"}, "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": P.RECIPE_SCHEMA}}}
req = urllib.request.Request("https://ai-gateway.vercel.sh/v1/messages", data=json.dumps(body).encode(),
      headers={"content-type": "application/json", "x-api-key": P.KEY, "anthropic-version": "2023-06-01"})
THINK = []; t0 = time.time(); events = []; buf = ""; seen = set(); think_chars = 0
def mark(label):
    events.append((round(time.time() - t0, 1), label)); print(f"{events[-1][0]:6.1f}s  {label}", flush=True)
with urllib.request.urlopen(req, timeout=280, context=P.CTX) as r:
    mark("connected")
    for raw in r:
        line = raw.decode().strip()
        if not line.startswith("data:"): continue
        ev = json.loads(line[5:])
        if ev.get("type") == "content_block_start": mark(f"block start: {ev['content_block']['type']}")
        d = ev.get("delta", {})
        if d.get("type") == "thinking_delta":
            think_chars += len(d["thinking"]); THINK.append((round(time.time() - t0, 1), d["thinking"]))
            if "thinking" not in seen: seen.add("thinking"); mark("thinking text arriving")
        if d.get("type") == "text_delta":
            buf += d["text"]
            for key in ["title", "yield", "equipment", "groups", "refs", "method", "missing"]:
                if f'"{key}"' in buf and key not in seen: seen.add(key); mark(f"key {key}")
            n_items = len(re.findall(r'"item_plural"', buf)); n_refs = len(re.findall(r'"convection"', buf))
            m = buf.find('"method"'); n_steps = len(re.findall(r'"substeps"', buf[m:])) if m >= 0 else 0
            for lab, n in [("ingredient", n_items), ("ref", n_refs), ("step", n_steps)]:
                if n and (lab, n) not in seen: seen.add((lab, n)); mark(f"{lab} {n} done")
        if ev.get("type") == "message_delta": mark(f"stop: {ev.get('delta', {}).get('stop_reason')} usage={ev.get('usage')}")
mark(f"end (thinking chars streamed: {think_chars})")
json.loads(buf)
(Path(__file__).parent / f"thinking-summary-{src.stem.replace(' ', '_')}.txt").write_text("".join(f"[{s}s] {x}" if i == 0 or THINK[i-1][1].endswith(chr(10)) else x for i, (s, x) in enumerate(THINK)))
(Path(__file__).parent / f"timeline-{src.stem.replace(' ', '_')}.json").write_text(json.dumps(events, indent=0))
