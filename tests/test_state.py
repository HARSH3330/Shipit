import json

from shipit.state import RunState

TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"


def load(repo):
    return json.loads((repo / ".shipit" / "state.json").read_text(encoding="utf-8"))


def test_update_merges_and_masks_planted_token(tmp_path):
    st = RunState(tmp_path)
    st.update(stage="ship", pr_url="https://github.com/o/r/pull/1")
    st.update(stage="watch", error=f"push failed token={TOKEN}", timings={"a": 1.0})
    st.update(timings={"b": 2.0}, heal_attempts=2)
    raw = (tmp_path / ".shipit" / "state.json").read_text(encoding="utf-8")
    assert TOKEN not in raw
    data = load(tmp_path)
    assert data["stage"] == "watch" and data["pr_url"].endswith("/pull/1")
    assert data["timings"] == {"a": 1.0, "b": 2.0} and data["heal_attempts"] == 2
    assert data["status"] == "running" and "updated_at" in data


def test_masks_nested_values(tmp_path):
    st = RunState(tmp_path)
    st.update(tokens={"note": f"Authorization: Bearer {TOKEN}"})
    assert TOKEN not in (tmp_path / ".shipit" / "state.json").read_text(encoding="utf-8")


def test_write_failure_does_not_raise(tmp_path):
    (tmp_path / ".shipit").write_text("not a dir", encoding="utf-8")
    RunState(tmp_path).update(stage="x")
