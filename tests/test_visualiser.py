"""Visualiser tests (FR-6, FR-23, NFR-9)."""
import io
import re

import pytest
from rich.console import Console

from shipit import visualiser
from shipit.errors import SpecError
from shipit.models import Profile, Spec

STAGES = [
    {"id": "lint", "name": "Lint", "kind": "lint", "commands": ["ruff check ."]},
    {"id": "test", "name": "Test", "kind": "test", "commands": ["pytest -q"]},
    {"id": "docker-img", "name": "Docker", "kind": "docker", "needs": ["lint", "test"],
     "commands": ["docker build -t shipit-ci:test ."]},
]


def make_spec(stages=STAGES) -> Spec:
    return Spec.model_validate({
        "triggers": {"push_branches": ["main"], "pull_request_branches": ["main"]},
        "runtime": {"stack": "python", "language_versions": ["3.12"], "package_manager": "pip",
                    "cache": "pip", "install_cmd": "pip install ."},
        "stages": stages})


def make_profile() -> Profile:
    return Profile.model_validate({
        "repo_name": "demo", "stack": "python", "language": {"name": "python"},
        "package_manager": "pip", "install_cmd": "pip install .", "commands": {}})


def test_us3_ac1_terminal_graph():
    spec = make_spec()
    assert visualiser.stage_levels(spec) == [["lint", "test"], ["docker-img"]]
    buf = io.StringIO()
    visualiser.show(spec, Console(file=buf, force_terminal=True, width=100))
    out = buf.getvalue()
    for sid in ("lint", "test", "docker-img"):
        assert sid in out
    plain = io.StringIO()
    visualiser.show(spec, Console(file=plain, force_terminal=False, width=100))
    assert "\x1b" not in plain.getvalue()
    assert "lint -> docker-img" in plain.getvalue()
    assert "test -> docker-img" in plain.getvalue()


def test_us3_ac2_mermaid_nodes_edges():
    text = visualiser.to_mermaid(make_spec())
    assert text.splitlines()[0] == "flowchart LR"
    assert len(re.findall(r'^\s+\w+\["', text, re.MULTILINE)) == 3
    edges = re.findall(r"^\s+(\w+) --> (\w+)$", text, re.MULTILINE)
    assert edges == [("n_lint", "n_docker_img"), ("n_test", "n_docker_img")]


def test_fr6_mermaid_ids_prefixed_no_collision_or_reserved_word():
    stages = [dict(STAGES[0], id="end", name="End"), dict(STAGES[0], id="a-b", name="AB")]
    ids = re.findall(r"^\s+(\w+)\[", visualiser.to_mermaid(make_spec(stages)), re.MULTILINE)
    assert ids == ["n_end", "n_a_b"]


def test_visualiser_rejects_cycle_and_unknown():
    cyc = [dict(STAGES[0], needs=["test"]), dict(STAGES[1], needs=["lint"])]
    with pytest.raises(SpecError):
        visualiser.stage_levels(make_spec(cyc))
    with pytest.raises(SpecError):
        visualiser.to_mermaid(make_spec([dict(STAGES[0], needs=["ghost"])]))


def test_fr23_write_preview_html_offline(tmp_path):
    md, page = visualiser.write_preview(make_spec(), make_profile(), tmp_path / ".shipit")
    assert "```mermaid" in md.read_text(encoding="utf-8")
    doc = page.read_text(encoding="utf-8")
    assert "<svg" in doc and "docker build" in doc
    assert "http://" not in doc.replace("http://www.w3.org/2000/svg", "")
    assert "https://" not in doc and "<script" not in doc
