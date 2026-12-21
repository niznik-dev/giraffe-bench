"""Build index.html and the README gallery from the entry folders + entries.json.

Usage:
    python build.py                          # index.html + README gallery
    python build.py --no-readme              # index.html only
"""
import argparse
import html
import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WIKI_GIRAFFE = "https://en.wikipedia.org/wiki/Giraffe"
REPO_URL = "https://github.com/niznik-dev/giraffe-bench"
SITE_URL = "https://niznik-dev.github.io/giraffe-bench/"
PROMPT = "Please create an animation of a giraffe walking through a savannah environment using Three.js"
NAME_RE = re.compile(r"^(?P<date>\d{4}-\d{2}-\d{2})(?:_(?P<effort>[a-z0-9]+))?(?:-(?P<run>\d+))?$")
VIBES = [  # (key, emoji, name, question, points)
    ("legs", "🦵", "Four legs", "Four legs, attached where legs go?", +1),
    ("walks", "🚶", "Actually walks", "Do the legs carry it forward?", +1),
    ("flex", "🤸", "Legs flex", "Do the legs actually bend at the joints, rather than swinging like stiff poles?", +1),
    ("hocks", "🦴", "Proper hocks", "Do the hind legs bend at the hock (pointing backward), not like human knees?", +1),
    ("giraffe", "🦒", "Giraffe-shaped", "Would a child point at it and say 'giraffe'?", +1),
    ("savannah", "🌅", "Real savannah", "Acacias, golden grass, a sky worth looking at?", +1),
    ("nightmare", "😱", "Nightmare fuel", "Will it visit you at 3 a.m.?", -1),
    ("frontlegs", "🔄", "Backwards front legs", "Front legs bend the wrong way, or are attached backwards?", -1),
    ("ghost", "👻", "Ghost giraffe", "Clips through the ground, or floats above it?", -1),
    ("wanders", "🚪", "Wanders off", "Leaves the shot while the camera just... watches?", -1),
]
VIBE_KEYS = [v[0] for v in VIBES]
MEDALS = {"gold": "🥇", "silver": "🥈", "bronze": "🥉"}
MEDAL_RANK = {"gold": 3, "silver": 2, "bronze": 1, None: 0}
WHIM = "Awarded entirely on the curator's whim, independent of Giraffe Points."
EMPTY_JOKES = [
    "No giraffes selected. This is, technically, the only run with zero leg errors.",
    "You've sent the whole herd home. The savannah has never been so peaceful.",
    "Nothing here but grass. Several models would still score this a +1 for savannah.",
    "Zero giraffes: fewer than requested, but not the worst result on this page.",
]
JOKE_Q = "Should I really pick my LLM based on how well it builds a giraffe?"
JOKE_AS = [
    "Absolutely not. Unless your codebase has hind legs, in which case: check the hocks. "
    "(Your production bugs are, statistically, also giraffe-shaped.)",
    "Not exclusively. But a model that can't find a giraffe's knees may also struggle to find your bug.",
    "No. But we've learned more from hocks than from most leaderboards.",
    "Would you trust a model that gives a giraffe backwards front legs with your database migration? Think about it.",
]


def three_version(text):
    if m := re.search(r"three@0\.(\d+)\.\d+", text):
        return f"r{m.group(1)}"
    if m := re.search(r"three\.js/(r\d+)", text):
        return m.group(1)
    return "?"


def apply_podiums(podiums, by_path):
    """Medals come from the podium history (oldest first): the newest podium is current, and an entry
    that once held a better medal gets peak_medal plus the date of the podium that knocked it down.
    A podium may carry optional "notes" ({medal: why}), shown in that medal's tooltip while it is current."""
    for pod in podiums:
        if not pod.get("since") or not all(pod.get(m) for m in MEDALS):
            raise SystemExit(f"podium needs 'since' and all of {list(MEDALS)}: {pod}")
        if unknown := [pod[m] for m in MEDALS if pod[m] not in by_path]:
            raise SystemExit(f"podium {pod['since']} names giraffes with no entry: {unknown}")
        if len({pod[m] for m in MEDALS}) < len(MEDALS):
            raise SystemExit(f"podium {pod['since']} gives one giraffe two medals")
        if stray := pod.get("notes", {}).keys() - MEDALS.keys():
            raise SystemExit(f"podium {pod['since']} has notes for unknown medals: {sorted(stray)}")
    current = podiums[-1] if podiums else {}
    for path, e in by_path.items():
        e["medal"] = next((m for m in MEDALS if current.get(m) == path), None)
        e["medal_note"] = current.get("notes", {}).get(e["medal"], "")
        held = [(MEDAL_RANK[m], i) for i, pod in enumerate(podiums) for m in MEDALS if pod[m] == path]
        if held and (peak := max(held))[0] > MEDAL_RANK[e["medal"]]:
            e["peak_medal"] = next(m for m in MEDALS if MEDAL_RANK[m] == peak[0])
            e["dethroned"] = podiums[peak[1] + 1]["since"][:10]


def load_entries():
    meta = json.loads((ROOT / "entries.json").read_text())
    on_disk = {
        p.relative_to(ROOT).as_posix()
        for p in ROOT.glob("*/*.html")
        if not p.name.endswith(".wrapper.html") and not p.parts[-2].startswith((".", "_"))
    }
    missing, unknown = on_disk - meta["entries"].keys(), meta["entries"].keys() - on_disk
    if missing or unknown:
        raise SystemExit(f"entries.json out of sync.\n  no entry for: {sorted(missing)}\n  no file for: {sorted(unknown)}")

    entries = []
    for path, info in meta["entries"].items():
        file = ROOT / path
        m = NAME_RE.match(file.stem)
        if not m:
            raise SystemExit(f"bad filename: {path}")
        if stray := {"medal", "peak_medal", "dethroned"} & info.keys():
            raise SystemExit(f"{path}: {sorted(stray)} come from the top-level 'podiums' list; don't set them per entry")
        bad = {k: v for k, v in info.get("vibes", {}).items() if k not in VIBE_KEYS or v not in ("yes", "no")}
        if bad:
            raise SystemExit(f"{path}: bad vibes {bad}; keys {VIBE_KEYS}, values yes/no")
        wrapper = file.with_name(file.stem + ".wrapper.html")
        entries.append({
            **info,
            "path": path,
            "slug": file.parent.name,
            "date": m["date"],
            "effort": m["effort"] or "—",
            "run": int(m["run"] or 1),
            "flags": info.get("flags", []),
            "vibes": info.get("vibes", {}),
            "size_kb": round(file.stat().st_size / 1024),
            "three": info.get("three") or three_version(file.read_text(errors="ignore")),  # override for bundled builds the regex can't see
            "quant": file.parent.name.rsplit("-", 1)[-1] if info["where"] == "local" else None,
            "wrapper": wrapper.relative_to(ROOT).as_posix() if wrapper.exists() else None,
        })
    entries.sort(key=lambda e: (e["date"], e["where"] != "hosted"), reverse=False)
    apply_podiums(meta.get("podiums", []), {e["path"]: e for e in entries})
    pending = meta.get("pending", [])
    hatched = {e["slug"] for e in entries}
    if dupes := [p["slug"] for p in pending if p["slug"] in hatched]:
        raise SystemExit(f"pending entries already have giraffes; remove them from 'pending': {dupes}")
    failed = meta.get("failed", [])
    taken = hatched | {p["slug"] for p in pending}
    if clash := [f["slug"] for f in failed if f["slug"] in taken]:
        raise SystemExit(f"failed entries also appear in the herd or as eggs: {clash}")
    return meta["flags"], entries, pending, failed


# ---------- README ----------

def gp(e):
    """Giraffe Points: bonuses earned minus penalties incurred; None until every check is judged."""
    if any(k not in e["vibes"] for k in VIBE_KEYS):
        return None
    return sum(points for key, *_, points in VIBES if e["vibes"][key] == "yes")


def fmt_gp(e):
    return "?" if (score := gp(e)) is None else f"{score:+d}"


def peak_note(e):
    """Hover text for the ⭐ on entries that once held a better medal than they hold now; '' otherwise."""
    if not e.get("peak_medal"):
        return ""
    return f"Highest rank ever: {MEDALS[e['peak_medal']]} {e['peak_medal']} (until {e['dethroned']})"


def readme_gallery(flags, entries, pending, failed):
    lines = ["| Model | Effort | Date | Page | GP | Vibe check | ⚑ |", "|-------|--------|------|------|----|------------|---|"]
    for e in entries:
        name = Path(e["path"]).name
        bonus = "".join(emoji for key, emoji, *_, pts in VIBES if pts > 0 and e["vibes"].get(key) == "yes")
        penalty = "".join(emoji for key, emoji, *_, pts in VIBES if pts < 0 and e["vibes"].get(key) == "yes")
        unjudged = sum(k not in e["vibes"] for k in VIBE_KEYS)
        vibes = " ".join(filter(None, [bonus and f"+{bonus}", penalty and f"−{penalty}", unjudged and f"❔×{unjudged}"]))
        medal = f" {MEDALS[e['medal']]}" if e.get("medal") else ""
        if note := peak_note(e):
            medal += f' <span title="{esc(note)}">⭐</span>'
        lines.append(f"| {e['slug']}{medal} | {e['effort']} | {e['date']} | [{name}]({e['path']}) | **{fmt_gp(e)}** | {vibes} | {' '.join(e['flags'])} |")
    if any(e.get("medal") for e in entries):
        lines += ["", "🎖️ **Curator's whim:** 🥇🥈🥉 medals are " + WHIM[0].lower() + WHIM[1:]]
    if fallen := [e for e in entries if e.get("peak_medal")]:
        lines += ["", "🏛️ **Hall of former glory:** " + " · ".join(
            f"{e['slug']} {e['effort']} ({MEDALS[e['peak_medal']]} → {MEDALS.get(e.get('medal'), '—')}, {e['dethroned']})"
            for e in fallen) + "."]
    lines += ["", "**Giraffe Points (GP)** = bonuses − penalties. "
              "Bonuses: " + " · ".join(f"{emoji} {name.lower()}" for _, emoji, name, _, pts in VIBES if pts > 0) + ". "
              "Penalties: " + " · ".join(f"{emoji} {name.lower()}" for _, emoji, name, _, pts in VIBES if pts < 0) + "."]
    for emoji, flag in flags.items():
        flagged = [e for e in entries if emoji in e["flags"]]
        if not flagged:
            continue
        lines += ["", f"{emoji} **{flag['title']}.** {flag['text']}"]
        tagged = [e for e in flagged if e.get("tag")]
        if tagged:
            lines += ["", "| Model | Ollama tag | Likely thinking level |", "|-------|------------|-----------------------|"]
            lines += [f"| {e['slug']} | `{e['tag']}` | `{e.get('thinking_guess', '?')}` (unverified) |" for e in tagged]
        wrapped = [e for e in flagged if e["wrapper"]]
        if wrapped:
            lines += ["Originals: " + " · ".join(f"[{e['slug']} {e['effort']}]({e['wrapper']})" for e in wrapped) + "."]
    for f in failed:
        lines += ["", f"🪦 **Graveyard: {f['label']}** (`{f['tag']}`). {f['epitaph']}"]
    if pending:
        lines += ["", "🥚 **Incubating:** " + " · ".join(f"{p['label']} (`{p['tag']}`)" for p in pending) + "."]
    return "\n".join(lines)


def readme_faq():
    return "\n".join([f"> 🙋 **{JOKE_Q}**", ">"] + [f"> - {a}" for a in JOKE_AS])


def splice(text, name, body):
    start, end = f"<!-- {name}:start -->", f"<!-- {name}:end -->"
    if start not in text or end not in text:
        raise SystemExit(f"README.md needs {start} / {end} markers")
    head, rest = text.split(start, 1)
    _, tail = rest.split(end, 1)
    return f"{head}{start}\n{body}\n{end}{tail}"


def write_readme(flags, entries, pending, failed):
    readme = ROOT / "README.md"
    text = splice(readme.read_text(), "faq", readme_faq())
    readme.write_text(splice(text, "gallery", readme_gallery(flags, entries, pending, failed)))


# ---------- index.html ----------

def esc(s):
    return html.escape(str(s), quote=True)


def compare(entries):
    """Two pickers over the herd, each feeding a stage; defaults to the two best-scoring giraffes."""
    best = sorted(entries, key=lambda e: (-(gp(e) or 0), -MEDAL_RANK[e.get("medal")]))[:2]

    def side(n, default):
        options = "".join(
            f'<option value="{esc(e["path"])}"{" selected" if e is default else ""}>'
            f'{esc(e["label"])} · {esc(e["effort"])} ({fmt_gp(e)} GP)</option>'
            for e in sorted(entries, key=lambda e: (e["label"], e["effort"])))
        return (f'<div class="side"><select aria-label="Giraffe {n}">{options}</select>'
                f'<div class="stage" data-src="{esc(default["path"])}"><button class="start" type="button">'
                f'<span class="emoji">🦒</span>▶ Watch</button></div></div>')

    return f"""
  <section class="compare">
    <button class="compare-toggle" type="button" aria-expanded="false" aria-controls="compare-body">
      <span class="ct-icon" aria-hidden="true">⚖️</span>
      <span class="ct-text"><b>Side by side</b><small>Pick any two giraffes and judge them like a curator would. 🧐</small></span>
      <span class="ct-chev" aria-hidden="true"></span>
    </button>
    <div class="compare-body" id="compare-body" inert><div class="compare-inner">
      <div class="pair">{side(1, best[0])}{side(2, best[1])}</div>
    </div></div>
  </section>"""


def lessons(entries, failed):
    by_three = defaultdict(list)
    for e in entries:
        by_three[e["three"]].append(e["label"])
    three_items = "".join(
        f"<li><b>three.js {esc(v)}</b> × {len(labels)} — {esc(', '.join(sorted(set(labels))))}</li>"
        for v, labels in sorted(by_three.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    )
    small = min(entries, key=lambda e: e["size_kb"])
    big = max(entries, key=lambda e: e["size_kb"])
    detours = sum("😵‍💫" in e["flags"] for e in entries)
    fixes = sum("🔧" in e["flags"] for e in entries)
    judged = [e for e in entries if e["vibes"]]
    if judged:
        vibe_items = "".join(
            f"<li>{emoji} <b>{esc(name)}</b>: {sum(e['vibes'].get(key) == 'yes' for e in judged)} of {len(judged)}</li>"
            for key, emoji, name, _, _ in VIBES
        )
        scored = [e for e in entries if gp(e) is not None]
        top = ""
        if scored:
            best = max(gp(e) for e in scored)
            leaders = sorted({e["label"] for e in scored if gp(e) == best})
            top = f"<p>🏆 Top score <b>{best:+d} GP</b>: {esc(', '.join(leaders))}.</p>"
        vibe_body = f"{top}<ul>{vibe_items}</ul><p class=\"aside\">Judged by one human with taste.</p>"
    else:
        vibe_body = "<p>The jury is still out. 🧑‍⚖️</p>"
    local = sum(e["where"] == "local" for e in entries)
    struck_out = ""
    if failed:
        names = ", ".join(esc(f["label"]) for f in failed)
        struck_out = (f'<p>⚾ And <b>{len(failed)}</b> {"model" if len(failed) == 1 else "models"} struck out entirely: '
                      f'every swing, no giraffe ({names}). <a href="#graveyard">See the 🪦 graveyard</a>.</p>')
    return f"""
    <div class="lessons">
      <div class="lesson"><span class="big">📦</span><h3>Which three.js?</h3><ul>{three_items}</ul>
        <p class="aside">r128 is from 2021: the version all over the training data.</p></div>
      <div class="lesson"><span class="big">📏</span><h3>Giraffe mass</h3>
        <p>Smallest: <b>{esc(small['label'])}</b> at {small['size_kb']} KB.<br>
        Biggest: <b>{esc(big['label'])}</b> at {big['size_kb']} KB.</p>
        <p class="aside">Bytes are not legs. Size measures ambition, not gait.</p></div>
      <div class="lesson"><span class="big">🧭</span><h3>Getting a file at all</h3>
        <p><b>{detours + fixes}</b> of {len(entries)} giraffes needed a follow-up prompt: {detours} 😵‍💫 to get a file at all,
        {fixes} 🔧 to fix a broken one.
        <b>{local}</b> ran on a laptop.</p>
        {struck_out}
        <p class="aside">The app around a model shapes the result as much as the model does.</p></div>
      <div class="lesson"><span class="big">🔍</span><h3>Vibe check</h3>{vibe_body}</div>
    </div>"""


def card(e, flags, order):
    page = esc(e["path"])
    title = esc(e["label"])
    flag_html = "".join(
        f'<span class="flag" title="{esc(flags[f]["title"])}: {esc(flags[f]["text"])}">{f}</span>' for f in e["flags"]
    )
    chips = [
        ("☁️ hosted" if e["where"] == "hosted" else "💻 local", ""),
        (f"🧠 {e['effort']}", "effort / thinking setting"),
        (f"📦 three {e['three']}", "three.js version"),
        (f"📏 {e['size_kb']} KB", "file size"),
    ]
    if e["quant"]:
        chips.insert(1, (f"🗜️ {e['quant']}", "quantization"))
    if e["run"] > 1:
        chips.append((f"🔁 run {e['run']}", ""))
    chip_html = "".join(f'<span class="chip" title="{esc(t)}">{esc(c)}</span>' for c, t in chips)

    walk = "“walk”" if e["vibes"].get("walks") == "no" else "walk"
    stage = (f'<div class="stage" data-src="{page}"><button class="start" type="button">'
             f'<span class="emoji">🦒</span>▶ Watch it {walk}</button></div>')

    def vibe_row(sign, label):
        spans = []
        for key, emoji, name, question, pts in VIBES:
            if (pts > 0) != (sign > 0):
                continue
            verdict = e["vibes"].get(key)
            state = {"yes": "on", "no": "off"}.get(verdict, "unknown")
            mark = {"yes": f"{pts:+d}", "no": "0"}.get(verdict, "not judged yet")
            spans.append(f'<span class="vibe {state}" title="{esc(name)}: {esc(question)} ({mark})">{emoji}</span>')
        return f'<div class="vibes {label}"><span class="rowlabel" title="{"Bonuses: +1 each" if sign > 0 else "Penalties: −1 each"}">{"+" if sign > 0 else "−"}</span>{"".join(spans)}</div>'

    medal_html = ""
    if e.get("medal"):
        why = f' {e["medal_note"]}' if e["medal_note"] else ""
        medal_html = f' <span class="medal" title="{e["medal"].title()} medal.{esc(why)} {esc(WHIM)}">{MEDALS[e["medal"]]}</span>'
    if e.get("peak_medal"):
        medal_html += f' <span class="medal peak" title="{esc(peak_note(e))}">⭐</span>'
    score = gp(e)
    gp_class = "unknown" if score is None else "pos" if score > 0 else "neg" if score < 0 else "zero"
    vibes = vibe_row(+1, "bonus") + vibe_row(-1, "penalty")

    extra = ""
    if e.get("tag"):
        extra += f'<p class="tag">Ollama tag <code>{esc(e["tag"])}</code>, likely thinking <code>{esc(e.get("thinking_guess", "?"))}</code></p>'
    links = [f'<a href="{page}" target="_blank" rel="noopener">↗ full screen</a>',
             f'<a href="{REPO_URL}/blob/main/{page}" target="_blank" rel="noopener">📜 source</a>']
    if e["wrapper"]:
        links.append(f'<a href="{esc(e["wrapper"])}" target="_blank" rel="noopener">🎁 as delivered</a>')
    return f"""
      <article class="card{' ' + e['medal'] if e.get('medal') else ''}" data-medal="{MEDAL_RANK[e.get('medal')]}" data-order="{order}" data-gp="{'' if score is None else score}" data-size="{e['size_kb']}" data-name="{title}" data-where="{e['where']}">
        {stage}
        <div class="body">
          <h3>{title}{medal_html} <span class="flags">{flag_html}</span></h3>
          <p class="meta">{esc(e['date'])} <span class="gp {gp_class}" title="Giraffe Points: bonuses minus penalties">{fmt_gp(e)} GP</span></p>
          {vibes}
          <div class="chips">{chip_html}</div>
          {extra}
          <nav class="links">{' '.join(links)}</nav>
        </div>
      </article>"""


THEME_SCRIPT = """
// The sun is a day/night switch; it starts from the visitor's system theme.
(() => {
  const root = document.documentElement, dark = matchMedia('(prefers-color-scheme: dark)');
  const isNight = () => root.dataset.theme ? root.dataset.theme === 'dark' : dark.matches;
  const sun = document.querySelector('.sun');
  const label = () => sun.title = isNight() ? 'Bring back the sun' : 'Send the sun to bed';
  sun.addEventListener('click', () => {
    root.dataset.theme = isNight() ? 'light' : 'dark';
    try { localStorage.setItem('giraffe-theme', root.dataset.theme); } catch (e) {}
    label();
  });
  dark.addEventListener('change', label);
  label();
})();
"""


WALKER_SCRIPT = """
// Walk the hero giraffe along the ground curve, tilting with the slope.
(() => {
  const walker = document.querySelector('.walker'), ground = document.getElementById('ground');
  const layer = walker.parentElement;  // pinned to the same box as the ground SVG
  const VIEW_W = 1200, LAP_MS = 38000, SINK = 6;
  const groundY = new Float32Array(VIEW_W + 1);  // ground height at each viewBox x
  for (let len = 0, total = ground.getTotalLength(); len <= total; len += 0.5) {
    const pt = ground.getPointAtLength(len);
    if (pt.x > VIEW_W || pt.y > 125) break;  // past the top edge, into the V/H closing segments
    groundY[Math.round(pt.x)] = pt.y;
  }
  const yAt = x => groundY[Math.max(0, Math.min(VIEW_W, Math.round(x)))];
  let box;
  const measure = () => {
    const w = layer.clientWidth;
    box = {top: 0, scaleX: w / VIEW_W, scaleY: layer.clientHeight / 130, width: w, size: walker.offsetHeight};
  };
  const place = px => {
    const vx = px / box.scaleX, y = box.top + yAt(vx) * box.scaleY;
    const slope = (yAt(vx + 8) - yAt(vx - 8)) * box.scaleY / (16 * box.scaleX);
    const angle = Math.atan(slope) * 180 / Math.PI;
    walker.style.transform = `translate(${px - box.size / 2}px, ${y - box.size + SINK}px) rotate(${angle}deg) scaleX(-1)`;
  };
  measure();
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) {
    const still = () => { measure(); place(box.width * 0.12); };
    still(); addEventListener('resize', still); document.fonts?.ready.then(still);
    return;
  }
  const tick = () => {
    measure();
    const span = box.width + 2 * box.size;
    place((performance.now() % LAP_MS) / LAP_MS * span - box.size);
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
})();
"""


SORT_SCRIPT = """
// Re-order cards in place; eggs stay last, ties fall back to the built (most-cursed) order.
(() => {
  const grid = document.querySelector('.grid'), buttons = document.querySelectorAll('.sorter button');
  const num = (el, k, missing) => el.dataset[k] ? Number(el.dataset[k]) : missing;
  const keys = {
    cursed: () => 0,
    // Medalists lead in podium order, then everyone else by score.
    best: (a, b) => num(b, 'medal', 0) - num(a, 'medal', 0) || num(b, 'gp', -Infinity) - num(a, 'gp', -Infinity),
    size: (a, b) => num(b, 'size', 0) - num(a, 'size', 0),
    name: (a, b) => a.dataset.name.localeCompare(b.dataset.name),
  };
  const apply = mode => {
    const cards = [...grid.children];
    const eggs = cards.filter(c => 'egg' in c.dataset), herd = cards.filter(c => !('egg' in c.dataset));
    herd.sort((a, b) => keys[mode](a, b) || num(a, 'order', 0) - num(b, 'order', 0));
    grid.append(...herd, ...eggs);
    buttons.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.sort === mode)));
  };
  buttons.forEach(b => b.addEventListener('click', () => {
    apply(b.dataset.sort);
    try { localStorage.setItem('giraffe-sort', b.dataset.sort); } catch (e) {}
  }));
  try { const saved = localStorage.getItem('giraffe-sort'); if (saved in keys) apply(saved); } catch (e) {}
})();
"""


FILTER_SCRIPT = """
// Hosted / local toggles; both start on. With both off, the empty savannah gets a joke.
(() => {
  const buttons = [...document.querySelectorAll('.filter button')];
  const empty = document.querySelector('.empty-herd'), line = empty.querySelector('.empty-line');
  const jokes = JSON.parse(document.getElementById('empty-jokes').textContent);
  let turn = -1;
  const on = b => b.getAttribute('aria-pressed') === 'true';
  buttons.forEach(b => b.addEventListener('click', () => {
    b.setAttribute('aria-pressed', String(!on(b)));
    const show = new Set(buttons.filter(on).map(o => o.dataset.where));
    document.querySelectorAll('.grid .card[data-where]').forEach(card => {
      card.hidden = !show.has(card.dataset.where);
      if (card.hidden) card.querySelector('.stop')?.click();
    });
    empty.hidden = show.size > 0;
    if (!show.size) line.textContent = jokes[turn = (turn + 1) % jokes.length];
  }));
})();
"""

SCRIPT = """
document.querySelectorAll('.stage[data-src]').forEach(stage => {
  const idle = stage.innerHTML;
  stage.addEventListener('click', ev => {
    if (!ev.target.closest('.start')) return;
    stage.innerHTML = '';
    const f = document.createElement('iframe');
    f.src = stage.dataset.src; f.title = 'giraffe'; f.setAttribute('sandbox', 'allow-scripts');
    const stop = document.createElement('button');
    stop.className = 'stop'; stop.type = 'button'; stop.textContent = '■ stop';
    stop.addEventListener('click', () => { stage.innerHTML = idle; });
    stage.append(f, stop);
  });
});
// The FAQ answer rotates on a timer (unless motion is reduced) and on click.
(() => {
  const faq = document.querySelector('.faq'), out = faq.querySelector('.faq-a');
  const answers = JSON.parse(document.getElementById('faq-answers').textContent);
  let i = 0;
  // Fade out, swap while invisible, fade back in; the CSS transition does the easing.
  const next = () => {
    i = (i + 1) % answers.length;
    out.classList.add('out');
    setTimeout(() => { out.textContent = answers[i]; out.classList.remove('out'); }, 350);
  };
  faq.addEventListener('click', next);
  if (!matchMedia('(prefers-reduced-motion: reduce)').matches) setInterval(next, 9000);
})();
// Side by side opens like a drawer; closing it stops both giraffes and takes it out of the tab order.
(() => {
  const btn = document.querySelector('.compare-toggle'), body = document.getElementById('compare-body');
  btn.addEventListener('click', () => {
    const open = btn.getAttribute('aria-expanded') !== 'true';
    btn.setAttribute('aria-expanded', String(open));
    body.inert = !open;
    if (!open) body.querySelectorAll('.stop').forEach(s => s.click());
  });
})();
// Swapping a side-by-side pick stops whatever that stage was playing.
document.querySelectorAll('.compare .side').forEach(side => {
  const stage = side.querySelector('.stage');
  side.querySelector('select').addEventListener('change', ev => {
    stage.querySelector('.stop')?.click();
    stage.dataset.src = ev.target.value;
  });
});"""


NIGHT_VARS = """--bg: #15121a; --ink: #f1e9dc; --muted: #b3a690; --card: #211c26; --line: #3a3241;
    --accent: #f0a04b; --accent-ink: #1b1510; --chip: #2f2833; --sky1: #0b1030; --sky2: #1f2150; --sky3: #4b3a6e;
    --ground: #3a2c1f; --tree: #0a0808;"""


def night_css(sel):
    return f"""{sel} {{ {NIGHT_VARS} }}
{sel} .sun {{ background:
    radial-gradient(circle at 58% 38%, rgba(0,0,0,.10) 0 7%, transparent 8%),
    radial-gradient(circle at 42% 62%, rgba(0,0,0,.08) 0 5%, transparent 6%),
    radial-gradient(circle at 36% 34%, #fffef6, #e9e5d6 50%, #cbc5b0 66%, transparent 68%);
  filter: drop-shadow(0 0 18px rgba(255,250,220,.45)); opacity: 1; }}
{sel} .stars {{ opacity: 1; }}"""


def stars_shadow(n=70, seed=7):
    import random
    rng = random.Random(seed)
    return ", ".join(
        f"{rng.randint(0, 1600)}px {rng.randint(0, 230)}px 0 {rng.choice(['0', '0', '1px'])} rgba(255,255,240,{rng.uniform(.4, .95):.2f})"
        for _ in range(n)
    )


def egg_card(p):
    return f"""
      <article class="card egg" data-egg data-where="local">
        <div class="stage nest"><span class="emoji">🥚</span><span>incubating…</span></div>
        <div class="body">
          <h3>{esc(p['label'])}</h3>
          <div class="chips"><span class="chip">💻 local</span><span class="chip">🏷️ {esc(p['tag'])}</span></div>
          <p class="tag">Not run yet. Check back for a giraffe (or a horror).</p>
        </div>
      </article>"""


def grave_card(f):
    return f"""
      <article class="card grave">
        <div class="stage tomb"><span class="emoji">🪦</span><span>no giraffe survived</span></div>
        <div class="body">
          <h3>{esc(f['label'])}</h3>
          <div class="chips"><span class="chip">💻 local</span><span class="chip">🏷️ {esc(f['tag'])}</span></div>
          <p class="epitaph">{esc(f['epitaph'])}</p>
        </div>
      </article>"""


def render_index(flags, entries, pending, failed):
    graveyard = ""
    if failed:
        graveyard = ('<h2 class="section graveyard-head" id="graveyard">🪦 Giraffe graveyard</h2>\n'
                     '  <p class="aside">Models that never produced a working giraffe. Gone, but not forgotten.</p>\n'
                     f'  <div class="grid">{"".join(grave_card(f) for f in failed)}\n  </div>')
    # Server-side order is "most cursed": lowest GP first, unscored last, ties by name.
    cursed = sorted(entries, key=lambda e: (gp(e) is None, gp(e) or 0, e["label"], e["effort"]))
    cards = "".join(card(e, flags, i) for i, e in enumerate(cursed))
    models = len({e["slug"] for e in entries})
    faq_json = json.dumps(JOKE_AS).replace("</", "<\\/")  # safe inside <script>
    empty_json = json.dumps(EMPTY_JOKES).replace("</", "<\\/")
    legend = "".join(
        f'<li><span class="flag">{f}</span> <b>{esc(v["title"])}.</b> {esc(v["text"])}</li>' for f, v in flags.items()
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>giraffe-bench 🦒</title>
<meta name="description" content="LLM-generated three.js giraffes walking through a savannah. Not a serious benchmark.">
<meta property="og:title" content="giraffe-bench 🦒">
<meta property="og:description" content="{len(entries)} LLM-generated three.js giraffes, walking with varying success.">
<link rel="icon" href="data:image/svg+xml,<svg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 100 100%22><text y=%22.9em%22 font-size=%2290%22>🦒</text></svg>">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Fredoka:wght@500;700&family=Nunito:wght@400;700&display=swap" rel="stylesheet">
<script>try {{ const t = localStorage.getItem('giraffe-theme'); if (t) document.documentElement.dataset.theme = t; }} catch (e) {{}}</script>
<style>
:root {{
  --bg: #fdf6e9; --ink: #2b2118; --muted: #7a6650; --card: #fffdf8; --line: #ead9bd;
  --accent: #d9822b; --accent-ink: #fff; --chip: #f6ead3; --sky1: #ffcf7a; --sky2: #f08a4b; --sky3: #c2475e;
  --ground: #b9893f; --tree: #3b2a1d;
}}
@media (prefers-color-scheme: dark) {{
{night_css(':root:not([data-theme="light"])')}
}}
{night_css(':root[data-theme="dark"]')}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: var(--bg); color: var(--ink); font: 16px/1.55 Nunito, system-ui, sans-serif; }}
h1, h2, h3 {{ font-family: Fredoka, Nunito, sans-serif; line-height: 1.15; }}
a {{ color: var(--accent); }}
.wrap {{ max-width: 1180px; margin: 0 auto; padding: 0 16px; }}
header.hero {{ position: relative; overflow: hidden; color: #fff;
  background: linear-gradient(180deg, var(--sky1), var(--sky2) 55%, var(--sky3)); padding: 56px 0 120px; }}
.hero h1 {{ font-size: clamp(2.4rem, 7vw, 4.2rem); margin: 0; text-shadow: 0 3px 0 rgba(0,0,0,.18); }}
.hero .tagline {{ font-size: 1.2rem; margin: 8px 0 20px; max-width: 40ch; }}
.hero blockquote {{ margin: 0; padding: 14px 18px; background: rgba(0,0,0,.22); border-radius: 14px;
  max-width: 62ch; font-size: 1.05rem; backdrop-filter: blur(2px); }}
.hero blockquote small {{ display: block; opacity: .8; margin-top: 4px; }}
.hero svg {{ position: absolute; left: 0; right: 0; bottom: -1px; width: 100%; height: 130px; }}
.sun {{ position: absolute; right: 8%; top: 48px; width: 110px; height: 110px; border-radius: 50%; border: 0; padding: 0;
  background: radial-gradient(circle, #fff3c4, #ffd36e 60%, transparent 70%); opacity: .9; cursor: pointer;
  transition: transform .3s; z-index: 1; }}
.sun:hover {{ transform: scale(1.08) rotate(-8deg); }}
.sun:focus-visible {{ outline: 3px solid #fff; outline-offset: 4px; }}
.stars {{ position: absolute; inset: 0; pointer-events: none; opacity: 0; transition: opacity .6s; }}
.stars::before {{ content: ""; position: absolute; left: 0; top: 0; width: 1px; height: 1px; border-radius: 50%;
  box-shadow: {stars_shadow()}; }}
a.wiki {{ text-decoration: none; color: inherit; cursor: pointer; display: inline-block; transition: transform .15s; }}
h1 a.wiki:hover, .stats a.wiki:hover {{ transform: rotate(-12deg) scale(1.15); }}
.ground-layer {{ position: absolute; left: 0; right: 0; bottom: -1px; height: 130px; z-index: 1; pointer-events: none; }}
.walker {{ position: absolute; left: 0; top: 0; pointer-events: auto; font-size: 44px; line-height: 1;
  transform-origin: 50% 100%; will-change: transform; }}
.credits {{ position: absolute; top: 8px; right: 16px; z-index: 2; text-align: right; font-size: .8rem; line-height: 1.3;
  text-shadow: 0 1px 2px rgba(0,0,0,.25); }}
.credits strong {{ font-family: Fredoka, Nunito, sans-serif; font-size: .95rem; }}
.credits a {{ color: inherit; }}
@media (max-width: 680px) {{ .sun {{ width: 64px; height: 64px; top: 12px; right: 12px; }} .credits {{ right: 88px; }} }}
.disclaimer {{ margin: -48px auto 28px; position: relative; background: var(--card); border: 2px dashed var(--accent);
  border-radius: 18px; padding: 18px 22px; }}
.disclaimer h2 {{ margin: 0 0 6px; font-size: 1.35rem; }}
.disclaimer p {{ margin: 6px 0; }}
.stats {{ display: flex; flex-wrap: wrap; gap: 10px; margin: 12px 0 0; padding: 0; list-style: none; }}
.stats li {{ background: var(--chip); border-radius: 999px; padding: 4px 12px; font-weight: 700; }}
.lessons {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 16px; margin: 0 0 36px; }}
.lesson {{ background: var(--card); border: 1px solid var(--line); border-radius: 16px; padding: 16px 18px; }}
.lesson h3 {{ margin: 4px 0 8px; }}
.lesson ul {{ margin: 0; padding-left: 18px; }}
.lesson .big {{ font-size: 1.8rem; }}
.aside {{ color: var(--muted); font-size: .92rem; font-style: italic; }}
h2.section {{ font-size: 1.8rem; margin: 8px 0 14px; }}
.herd-head {{ display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 8px 16px; }}
.herd-tools {{ display: flex; flex-wrap: wrap; gap: 6px 22px; margin-bottom: 14px; }}
.sorter, .filter {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }}
.card[hidden], .empty-herd[hidden] {{ display: none; }}
.empty-herd {{ text-align: center; padding: 56px 20px 64px; border: 2px dashed var(--line); border-radius: 18px; color: var(--muted); }}
.empty-herd .emoji {{ display: block; font-size: 3rem; margin-bottom: 8px; }}
.empty-herd .empty-line {{ font-weight: 700; font-size: 1.05rem; margin: 0; }}
.sort-label {{ color: var(--muted); font-weight: 700; font-size: .9rem; }}
.sorter button, .filter button {{ font: 700 .88rem Nunito, sans-serif; color: var(--ink); background: var(--chip); border: 2px solid transparent;
  border-radius: 999px; padding: 4px 12px; cursor: pointer; }}
.sorter button:hover, .filter button:hover {{ border-color: var(--line); }}
.sorter button[aria-pressed="true"], .filter button[aria-pressed="true"] {{ background: var(--accent); color: var(--accent-ink); }}
.grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); gap: 20px; }}
.card {{ background: var(--card); border: 1px solid var(--line); border-radius: 18px; overflow: hidden;
  display: flex; flex-direction: column; transition: transform .15s, box-shadow .15s; }}
.card:hover {{ transform: translateY(-3px) rotate(-.3deg); box-shadow: 0 10px 24px rgba(0,0,0,.12); }}
.stage {{ position: relative; aspect-ratio: 16 / 10; background: linear-gradient(180deg, var(--sky1), var(--sky2));
  display: grid; place-items: center; overflow: hidden; color: #fff; text-decoration: none; }}
.stage iframe {{ position: absolute; inset: 0; width: 100%; height: 100%; border: 0; background: #000; }}
.start {{ font: 700 1.05rem Fredoka, sans-serif; color: var(--accent-ink); background: var(--accent); border: 0;
  border-radius: 999px; padding: 10px 18px; cursor: pointer; display: flex; align-items: center; gap: 8px;
  box-shadow: 0 4px 0 rgba(0,0,0,.2); }}
.start:hover .emoji {{ display: inline-block; animation: bob .5s ease-in-out infinite alternate; }}
@keyframes bob {{ to {{ transform: translateY(-4px) rotate(6deg); }} }}
.start .emoji {{ font-size: 1.4rem; }}
.stop {{ position: absolute; right: 8px; top: 8px; z-index: 1; font: 700 .8rem Nunito, sans-serif; border: 0;
  border-radius: 999px; padding: 4px 10px; background: rgba(0,0,0,.6); color: #fff; cursor: pointer; }}
.body {{ padding: 14px 16px 16px; display: flex; flex-direction: column; gap: 8px; flex: 1; }}
.body h3 {{ margin: 0; font-size: 1.2rem; display: flex; justify-content: space-between; gap: 8px; }}
.meta {{ margin: -6px 0 0; color: var(--muted); font-size: .9rem; }}
.chips {{ display: flex; flex-wrap: wrap; gap: 6px; }}
.chip {{ background: var(--chip); border-radius: 999px; padding: 2px 10px; font-size: .85rem; white-space: nowrap; }}
.flag {{ cursor: help; }}
.meta {{ display: flex; justify-content: space-between; align-items: center; }}
.medal {{ cursor: help; font-size: 1.15em; }}
.peak {{ cursor: help; }}
.faq-a {{ display: inline-block; transition: opacity .35s ease, transform .35s ease; }}
.faq-a.out {{ opacity: 0; transform: translateY(6px); }}
@media (prefers-reduced-motion: reduce) {{ .faq-a {{ transition: none; }} }}
.compare-toggle {{ width: 100%; display: flex; align-items: center; gap: 14px; text-align: left; cursor: pointer;
  font: inherit; color: var(--ink); background: var(--card); border: 1px solid var(--line); border-radius: 16px;
  padding: 12px 16px; transition: border-color .2s ease, box-shadow .2s ease; }}
.compare-toggle:hover {{ border-color: var(--accent); box-shadow: 0 4px 14px rgba(0,0,0,.06); }}
.compare-toggle:focus-visible {{ outline: 2px solid var(--accent); outline-offset: 3px; }}
.ct-icon {{ font-size: 1.6rem; }}
.ct-text {{ flex: 1; display: flex; flex-direction: column; min-width: 0; }}
.ct-text b {{ font: 700 1.25rem Fredoka, sans-serif; }}
.ct-text small {{ color: var(--muted); }}
.ct-chev {{ flex: none; width: 32px; height: 32px; border-radius: 50%; background: var(--chip); position: relative;
  transition: transform .3s ease, background .2s ease; }}
.ct-chev::before {{ content: ""; position: absolute; left: 50%; top: 45%; width: 8px; height: 8px;
  border: solid var(--ink); border-width: 0 2.5px 2.5px 0; transform: translate(-50%, -50%) rotate(45deg); }}
.compare-toggle:hover .ct-chev {{ background: var(--accent); }}
.compare-toggle[aria-expanded="true"] .ct-chev {{ transform: rotate(180deg); }}
.compare-body {{ display: grid; grid-template-rows: 0fr; transition: grid-template-rows .35s ease; }}
.compare-toggle[aria-expanded="true"] + .compare-body {{ grid-template-rows: 1fr; }}
.compare-inner {{ overflow: hidden; min-height: 0; }}
.compare-inner .pair {{ padding-top: 14px; }}
@media (prefers-reduced-motion: reduce) {{ .compare-body, .ct-chev {{ transition: none; }} }}
.faq {{ margin-top: 12px !important; padding: 10px 14px; background: var(--chip); border-radius: 12px; cursor: pointer; }}
.compare {{ margin: 0 0 36px; }}
.pair {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }}
@media (max-width: 760px) {{ .pair {{ grid-template-columns: 1fr; }} }}
.side {{ display: flex; flex-direction: column; gap: 8px; min-width: 0; }}
.side select {{ font: 700 .95rem Nunito, sans-serif; color: var(--ink); background: var(--card);
  border: 2px solid var(--line); border-radius: 10px; padding: 8px 10px; max-width: 100%; }}
.side .stage {{ border-radius: 14px; overflow: hidden; }}
.card.gold {{ border: 3px solid #d4a72c; box-shadow: 0 0 0 4px rgba(212,167,44,.18); }}
.card.silver {{ border: 3px solid #a7adb5; box-shadow: 0 0 0 4px rgba(167,173,181,.2); }}
.card.bronze {{ border: 3px solid #b8763e; box-shadow: 0 0 0 4px rgba(184,118,62,.18); }}
.gp {{ font: 700 1.05rem Fredoka, sans-serif; padding: 2px 12px; border-radius: 999px; background: var(--chip); color: var(--ink); }}
.gp.pos {{ background: #2f9e55; color: #fff; }} .gp.neg {{ background: #c2475e; color: #fff; }}
.graveyard-head {{ margin-top: 40px; }}
.grave {{ filter: grayscale(.85); opacity: .8; }}
.grave:hover {{ transform: none; box-shadow: none; filter: grayscale(.4); }}
.tomb {{ display: flex; align-items: center; justify-content: center; flex-direction: column; gap: 4px; font: 600 1rem Fredoka, sans-serif;
  background: linear-gradient(180deg, #3d3a4a, #22202b); color: #ddd; }}
.tomb .emoji {{ font-size: 2.8rem; }}
.epitaph {{ margin: 0; font-style: italic; color: var(--muted); font-size: .92rem; }}
.egg {{ opacity: .75; border-style: dashed; }}
.egg:hover {{ transform: none; box-shadow: none; }}
.nest {{ display: flex; align-items: center; justify-content: center; flex-direction: column; gap: 4px; font: 600 1rem Fredoka, sans-serif; }}
.nest .emoji {{ font-size: 2.8rem; display: inline-block; animation: wobble 2.4s ease-in-out infinite; }}
@keyframes wobble {{ 0%, 70%, 100% {{ transform: rotate(0); }} 76% {{ transform: rotate(-12deg); }} 84% {{ transform: rotate(10deg); }} 92% {{ transform: rotate(-5deg); }} }}
@media (prefers-reduced-motion: reduce) {{ .nest .emoji {{ animation: none; }} }}
.vibes {{ display: flex; gap: 4px; align-items: center; }}
.rowlabel {{ flex: 0 0 1em; text-align: center; font: 900 1.55rem/1 Nunito, system-ui, sans-serif; border-right: 2px solid var(--line); padding-right: 6px; margin-right: 2px; cursor: help; }}
.vibe {{ cursor: help; border-radius: 9px; padding: 1px 4px; font-size: 1rem; border: 2px solid transparent; }}
.bonus .rowlabel {{ color: #2f9e55; }} .penalty .rowlabel {{ color: #c2475e; }}
.vibe.off {{ opacity: .22; filter: grayscale(1); }}
.vibe.unknown {{ opacity: .45; border: 2px dashed var(--line); }}
.bonus .vibe.on {{ background: rgba(47,158,85,.16); border-color: #2f9e55; }}
.penalty .vibe.on {{ background: rgba(194,71,94,.16); border-color: #c2475e; }}
.tag {{ margin: 0; font-size: .85rem; color: var(--muted); }}
code {{ font-size: .85em; background: var(--chip); padding: 1px 5px; border-radius: 6px; }}
.links {{ margin-top: auto; display: flex; flex-wrap: wrap; gap: 4px 14px; font-weight: 700; font-size: .92rem; }}
.links a {{ text-decoration: none; }} .links a:hover {{ text-decoration: underline; }}
.legend {{ list-style: none; padding: 0; margin: 28px 0; display: grid; gap: 8px; color: var(--muted); }}
footer {{ border-top: 1px solid var(--line); margin-top: 40px; padding: 24px 0 40px; color: var(--muted); font-size: .95rem; }}
</style>
</head>
<body>
<header class="hero">
  <div class="stars" aria-hidden="true"></div>
  <button class="sun" type="button" aria-label="Toggle day and night" title="Toggle day / night"></button>
  <div class="credits">
    <strong><a href="https://niznik-dev.github.io" target="_blank" rel="noopener">Mattie</a> &amp; <a href="https://docs.anthropic.com/en/docs/claude-code/overview" target="_blank" rel="noopener">Claude</a></strong><br>
    <em>“It’s incredible what we can do.”</em>
  </div>
  <div class="wrap">
    <h1>giraffe-bench <a class="wiki" href="{WIKI_GIRAFFE}" target="_blank" rel="noopener" title="Meet a real giraffe (Wikipedia)">🦒</a></h1>
    <p class="tagline">One prompt. Many models. Varying numbers of legs.</p>
    <blockquote>“{esc(PROMPT)}”<small>The exact prompt every model received.</small></blockquote>
  </div>
  <div class="ground-layer"><a class="walker wiki" href="{WIKI_GIRAFFE}" target="_blank" rel="noopener" title="Meet a real giraffe (Wikipedia)">🦒</a></div>
  <svg viewBox="0 0 1200 130" preserveAspectRatio="none" aria-hidden="true">
    <path id="ground" d="M0 70 Q 150 50 300 64 Q 460 78 620 62 Q 760 46 900 64 Q 1050 78 1200 58 V130 H0Z" fill="var(--ground)"/>
    <path d="M0 100 Q 200 88 420 102 T 820 96 T 1200 100 V130 H0Z" fill="var(--bg)"/>
    <g fill="var(--tree)">
      <rect x="168" y="22" width="6" height="38"/><ellipse cx="171" cy="20" rx="52" ry="11"/>
      <rect x="958" y="22" width="7" height="48"/><ellipse cx="961" cy="20" rx="64" ry="13"/>
    </g>
  </svg>
</header>

<main class="wrap">
  <section class="disclaimer">
    <h2>⚠️ This is a Very Serious Benchmark™ (it is not)</h2>
    <p>One giraffe per model, one prompt, zero rubric. Scoring is by vibes and leg count. Hosted models ran on their
    vendors' servers; local ones ran on a laptop. Treat it as a field guide, not a leaderboard.</p>
    <p class="faq" title="Click for another answer"><b>🙋 {esc(JOKE_Q)}</b><br><span class="faq-a" aria-live="polite">{esc(JOKE_AS[0])}</span></p>
    <script type="application/json" id="faq-answers">{faq_json}</script>
    <p>Still, a herd shows patterns a single giraffe can't. Here's what we've spotted so far 👇</p>
    <ul class="stats">
      <li><a class="wiki" href="{WIKI_GIRAFFE}" target="_blank" rel="noopener" title="Meet a real giraffe (Wikipedia)">🦒</a> {len(entries)} giraffes</li><li>🧬 {models} models</li>
      <li>☁️ {sum(e['where'] == 'hosted' for e in entries)} hosted</li>
      <li>💻 {sum(e['where'] == 'local' for e in entries)} local</li>
      {f"<li>🪦 {len(failed)} lost</li>" if failed else ""}
    </ul>
  </section>
  {lessons(entries, failed)}
  {compare(cursed)}

  <div class="herd-head">
    <h2 class="section">The herd</h2>
    <div class="herd-tools">
    <div class="filter" role="group" aria-label="Show hosted or local giraffes">
      <span class="sort-label">Show:</span>
      <button type="button" data-where="hosted" aria-pressed="true">☁️ Hosted</button>
      <button type="button" data-where="local" aria-pressed="true">💻 Local</button>
    </div>
    <div class="sorter" role="group" aria-label="Sort the herd">
      <span class="sort-label">Sort:</span>
      <button type="button" data-sort="cursed" aria-pressed="true">😱 Most cursed</button>
      <button type="button" data-sort="best" aria-pressed="false">🏆 Best</button>
      <button type="button" data-sort="size" aria-pressed="false">📏 Size</button>
      <button type="button" data-sort="name" aria-pressed="false">🔤 Name</button>
    </div>
    </div>
  </div>
  <div class="grid">{cards}{"".join(egg_card(p) for p in pending)}
  </div>
  <div class="empty-herd" hidden><span class="emoji" aria-hidden="true">🌾</span><p class="empty-line" aria-live="polite"></p></div>
  <script type="application/json" id="empty-jokes">{empty_json}</script>
  {graveyard}

  <ul class="legend">{legend}</ul>
</main>

<footer>
  <div class="wrap">
    <p>Started as a live demo for the October 2026 meeting of Princeton Research Computing's
    <a href="https://researchcomputing.princeton.edu/learn/user-groups/llm-collective">LLM Collective</a>.
    Thanks to <a href="https://github.com/pilambdaepsilon">Pedro Espino</a> for suggesting the giraffe, and to
    <a href="https://www.reddit.com/r/ClaudeAI/comments/1wpq8by/testing_claude_for_3d_creation_max_took_a_whole/">this r/ClaudeAI post</a>
    for the original idea.</p>
    <p>Pages are model output, shown as delivered and sandboxed. 🐙 <a href="{REPO_URL}">Source, naming rules &amp; how to add a giraffe</a></p>
  </div>
</footer>
<script>{THEME_SCRIPT}{WALKER_SCRIPT}{SORT_SCRIPT}{FILTER_SCRIPT}{SCRIPT}
</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="index.html")
    ap.add_argument("--no-readme", action="store_true")
    args = ap.parse_args()

    flags, entries, pending, failed = load_entries()
    (ROOT / args.out).write_text(render_index(flags, entries, pending, failed))
    print(f"wrote {args.out} ({len(entries)} entries, {len(pending)} incubating, {len(failed)} lost)")
    if not args.no_readme:
        write_readme(flags, entries, pending, failed)
        print("updated README.md gallery")


if __name__ == "__main__":
    main()
