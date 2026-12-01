"""Pipeline visualiser (SPEC FR-6, FR-23, NFR-9; DESIGN 3.7).

- FR-6: terminal diagram of every stage and dependency, plus a Mermaid flowchart
  (one node per stage, one edge per ``needs``) in ``.shipit/pipeline.md``.
- FR-23: standalone ``.shipit/pipeline.html``; inline SVG, no external network.
- NFR-9: without a TTY the diagram degrades to plain ASCII text.
"""
from __future__ import annotations

import html
from pathlib import Path

from rich.console import Console, RenderableType
from rich.panel import Panel
from rich.text import Text

from shipit.errors import SpecError
from shipit.models import Profile, Spec


def stage_levels(spec: Spec) -> list[list[str]]:
    """Topological layers (stage ids, declaration order); SpecError on cycle/unknown id."""
    ids = [s.id for s in spec.stages]
    known = set(ids)
    for s in spec.stages:
        for n in s.needs:
            if n not in known:
                raise SpecError(f"stage {s.id!r} needs unknown stage {n!r}",
                                hint="Fix `needs` in pipeline.spec.yaml.")
    level: dict[str, int] = {}
    remaining = list(spec.stages)
    while remaining:
        placed = [s for s in remaining if all(n in level for n in s.needs)]
        if not placed:
            raise SpecError("dependency cycle between stages",
                            hint="Remove the circular `needs` in pipeline.spec.yaml.")
        for s in placed:
            level[s.id] = 1 + max((level[n] for n in s.needs), default=-1)
        remaining = [s for s in remaining if s.id not in level]
    layers: list[list[str]] = [[] for _ in range(max(level.values()) + 1)]
    for i in ids:
        layers[level[i]].append(i)
    return layers


def _node_id(stage_id: str) -> str:
    # prefix: bare ids such as the Mermaid keyword "end" would break the graph
    return "n_" + stage_id.replace("-", "_")


def _mm(text: str) -> str:
    """Escape text for a quoted Mermaid label."""
    return (text.replace("&", "#amp;").replace('"', "#quot;")
            .replace("<", "#lt;").replace(">", "#gt;"))


def to_mermaid(spec: Spec) -> str:
    """'flowchart LR' with one node per stage and one edge per `needs`."""
    stage_levels(spec)
    lines = ["flowchart LR"]
    for s in spec.stages:
        label = _mm(f"CD: {s.id}") if s.cd else _mm(s.name)
        lines.append(f'  {_node_id(s.id)}["{label}<br/>{_mm(s.commands[0])}"]')
    for s in spec.stages:
        for n in s.needs:
            lines.append(f"  {_node_id(n)} --> {_node_id(s.id)}")
    cd_nodes = [_node_id(s.id) for s in spec.stages if s.cd]
    if cd_nodes:
        lines.append("  classDef cd fill:#fff8c5,stroke:#bf8700,stroke-width:2px")
        lines.append(f"  class {','.join(cd_nodes)} cd")
    return "\n".join(lines)


def _label(stage) -> str:
    return f"CD: {stage.id}" if stage.cd else stage.id


def render_text(spec: Spec) -> str:
    """Plain ASCII diagram: layers left to right, then one line per dependency."""
    layers = stage_levels(spec)
    by_id = {s.id: s for s in spec.stages}
    out = []
    for i, layer in enumerate(layers, 1):
        out.append(f"Layer {i}: " + "  ".join(f"[{_label(by_id[s])}]" for s in layer))
    edges = [f"{n} -> {s.id}" for s in spec.stages for n in s.needs]
    out.append("Dependencies: " + (", ".join(edges) if edges else "none (all stages run in parallel)"))
    return "\n".join(out)


def render_terminal(spec: Spec) -> RenderableType:
    """rich Panel listing each stage with what it needs, plus the dimmed Mermaid source."""
    layers = stage_levels(spec)
    by_id = {s.id: s for s in spec.stages}
    body = Text()
    for i, layer in enumerate(layers, 1):
        body.append(f"Layer {i}\n", style="bold")
        for sid in layer:
            st = by_id[sid]
            body.append(f"  [{_label(st)}]", style="bold magenta" if st.cd else "cyan")
            if st.needs:
                body.append("  \u25c4\u2500\u2500 " + ", ".join(st.needs), style="yellow")
            body.append(f"  {st.commands[0]}\n", style="dim")
    body.append("\n" + to_mermaid(spec), style="dim")
    return Panel(body, title=f"Pipeline: {spec.name}", expand=False)


def show(spec: Spec, console: Console | None = None) -> None:
    """Print the diagram; plain text when the output is not a TTY (NFR-9)."""
    console = console or Console()
    if console.is_terminal:
        console.print(render_terminal(spec))
    else:
        console.print(render_text(spec), markup=False, highlight=False)


def _table(spec: Spec) -> str:
    rows = ["| Stage | Kind | Needs | Command |", "|---|---|---|---|"]
    for s in spec.stages:
        cmd = s.commands[0].replace("|", "\\|")
        rows.append(f"| {s.id} | {s.kind} | {', '.join(s.needs) or '-'} | `{cmd}` |")
    return "\n".join(rows)


def render_markdown(spec: Spec, profile: Profile) -> str:
    return (f"# {spec.name} pipeline for {profile.repo_name}\n\n"
            f"```mermaid\n{to_mermaid(spec)}\n```\n\n{_table(spec)}\n")


_W, _H, _GX, _GY, _PAD = 200, 56, 70, 24, 20


def render_html(spec: Spec, profile: Profile) -> str:
    """Self-contained HTML: inline CSS and SVG, no scripts or external resources."""
    layers = stage_levels(spec)
    pos: dict[str, tuple[int, int]] = {}
    for c, layer in enumerate(layers):
        for r, sid in enumerate(layer):
            pos[sid] = (_PAD + c * (_W + _GX), _PAD + r * (_H + _GY))
    rows = max(len(la) for la in layers)
    width = _PAD * 2 + len(layers) * _W + (len(layers) - 1) * _GX
    height = _PAD * 2 + rows * _H + (rows - 1) * _GY
    parts = []
    for s in spec.stages:
        for n in s.needs:
            x1, y1 = pos[n][0] + _W, pos[n][1] + _H // 2
            x2, y2 = pos[s.id][0], pos[s.id][1] + _H // 2
            mx = (x1 + x2) // 2
            parts.append(f'<path d="M{x1},{y1} C{mx},{y1} {mx},{y2} {x2},{y2}" fill="none" '
                         'stroke="#57606a" stroke-width="2" marker-end="url(#arr)"/>')
    for s in spec.stages:
        x, y = pos[s.id]
        fill, stroke, dash = (("#fff8c5", "#bf8700", ' stroke-dasharray="6 3"') if s.cd
                              else ("#ddf4ff", "#0969da", ""))
        heading = f"CD: {s.name}" if s.cd else s.name
        parts.append(
            f'<g><rect x="{x}" y="{y}" width="{_W}" height="{_H}" rx="8" fill="{fill}" stroke="{stroke}"{dash}/>'
            f'<text x="{x + 10}" y="{y + 22}" font-weight="bold">{html.escape(heading)}</text>'
            f'<text x="{x + 10}" y="{y + 42}" font-size="11" fill="#57606a">'
            f'{html.escape(s.commands[0][:30])}</text></g>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           'font-family="sans-serif" font-size="14"><defs><marker id="arr" markerWidth="10" '
           'markerHeight="8" refX="9" refY="4" orient="auto"><path d="M0,0 L10,4 L0,8 z" '
           'fill="#57606a"/></marker></defs>' + "".join(parts) + "</svg>")
    title = html.escape(f"{spec.name} pipeline for {profile.repo_name}")
    return (f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><title>{title}</title>'
            '<style>body{font-family:sans-serif;margin:24px}pre{background:#f6f8fa;padding:12px}</style>'
            f"</head><body><h1>{title}</h1>{svg}<h2>Mermaid source</h2>"
            f"<pre>{html.escape(to_mermaid(spec))}</pre></body></html>\n")


def write_preview(spec: Spec, profile: Profile, out_dir: Path) -> tuple[Path, Path]:
    """Write pipeline.md and pipeline.html into out_dir (.shipit); returns both paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    md, page = out_dir / "pipeline.md", out_dir / "pipeline.html"
    md.write_text(render_markdown(spec, profile), encoding="utf-8")
    page.write_text(render_html(spec, profile), encoding="utf-8")
    return md, page
