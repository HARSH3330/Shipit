"""Token meter tests (SPEC FR-20, NFR-7; US8)."""
import json

from shipit import tokens
from shipit.runner import CmdResult, FakeRunner


def _usage(tmp_path, name, inp, out, calls):
    f = tmp_path / name
    f.write_text(json.dumps({"modelMetrics": {"claude-haiku-5.5": {
        "usage": {"inputTokens": inp, "outputTokens": out, "cacheReadTokens": 5},
        "requests": {"count": calls}}}}), encoding="utf-8")
    return f


def _repo(tmp_path):
    (tmp_path / "app.py").write_text("x" * 4000, encoding="utf-8")
    (tmp_path / "package-lock.json").write_text("y" * 99999, encoding="utf-8")
    (tmp_path / "logo.png").write_text("z" * 500, encoding="utf-8")
    (tmp_path / ".shipit").mkdir()
    (tmp_path / ".shipit" / "a.txt").write_text("q" * 500, encoding="utf-8")
    listing = "app.py\npackage-lock.json\nlogo.png\n.shipit/a.txt\n"
    return FakeRunner({("git", "ls-files"): CmdResult(["git"], 0, listing, "", 0.0)})


def _report(tmp_path, offline=False, heal=False):
    base = tokens.whole_repo_baseline(tmp_path, _repo(tmp_path))
    us = [tokens.parse_usage_file(_usage(tmp_path, "p.json", 16153, 1314, 2), "plan")]
    if heal:
        us.append(tokens.parse_usage_file(_usage(tmp_path, "h.json", 29419, 835, 3), "heal-1"))
    return tokens.build_report(base, 612, us, offline=offline)


def test_us8_ac1_three_numbers(tmp_path):
    """US8-AC1/AC3, FR-20: three labelled numbers, est. labels, summary.json, PR line."""
    r = _report(tmp_path, heal=True)
    lines = tokens.format_report(r)
    text = "\n".join(lines)
    assert lines[0] == "Token meter"
    assert "Whole-repo context (est.)" in lines[1] and "1,000 tok" in lines[1]
    assert "ShipIt payload (est.)" in lines[2] and "612 tok" in lines[2]
    assert "Copilot billed (measured)" in lines[3] and "16,153 in" in lines[3]
    assert "1,314 out" in lines[3] and "2 calls" in lines[3]
    assert "Heals: 1 attempt" in lines[4] and "29,419 in" in text
    path = tokens.write_summary(tmp_path, r)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["tokens"]["billed"]["input"] == 16153
    assert "(est.)" in tokens.pr_body_line(r)


def test_us8_ac2_baseline_gt_payload(tmp_path):
    """US8-AC2, FR-20: baseline excludes lockfiles/binaries/.shipit; savings % shown."""
    r = _report(tmp_path)
    assert r.baseline_files == 1 and r.baseline_tokens == 1000
    assert r.baseline_tokens > r.payload_tokens
    assert r.saved_pct == 38.8
    assert "38.8% less repo context" in "\n".join(tokens.format_report(r))
    assert tokens.estimate_tokens("abcde") == 2


def test_us8_ac4_offline_na(tmp_path):
    """US8-AC4, FR-20: --offline-agent prints n/a (offline) for billed tokens."""
    r = _report(tmp_path, offline=True)
    text = "\n".join(tokens.format_report(r))
    assert "n/a (offline)" in text and "Heals" not in text
    assert tokens.pr_body_line(r).count("n/a (offline)") == 1


def test_nfr7_payload_budget(tmp_path):
    """NFR-7: planner <= 1,500, fixer <= 6,000 est. tokens, billed <= 20k per planner call."""
    assert tokens.check_payload_budget("planner", tokens.estimate_tokens("x" * 6000))
    assert not tokens.check_payload_budget("planner", 1501)
    assert tokens.check_payload_budget("fixer", 6000)
    assert not tokens.check_payload_budget("fixer", 6001)
    ok = tokens.parse_usage_file(_usage(tmp_path, "a.json", 16153, 1314, 2), "plan")
    bad = tokens.parse_usage_file(_usage(tmp_path, "b.json", 26700, 10, 1), "plan")
    assert tokens.check_billed_budget(ok) and not tokens.check_billed_budget(bad)


def test_nfr2_baseline_never_reads_env_files(tmp_path, monkeypatch):
    """NFR-2, FR-13: tracked .env* files are skipped and never opened."""
    from pathlib import Path

    (tmp_path / "app.py").write_text("x" * 40, encoding="utf-8")
    (tmp_path / ".env").write_text("TOKEN=supersecretvalue", encoding="utf-8")
    (tmp_path / ".env.local").write_text("a" * 99, encoding="utf-8")
    opened = []
    real_read_text, real_open = Path.read_text, Path.open
    monkeypatch.setattr(Path, "read_text",
                        lambda self, *a, **k: opened.append(self.name) or real_read_text(self, *a, **k))
    monkeypatch.setattr(Path, "open",
                        lambda self, *a, **k: opened.append(self.name) or real_open(self, *a, **k))
    runner = FakeRunner({("git", "ls-files"): CmdResult(["git"], 0, "app.py\n.env\n.env.local\n", "", 0.0)})
    base = tokens.whole_repo_baseline(tmp_path, runner)
    assert (base.files, base.chars) == (1, 40)
    assert not [n for n in opened if n.startswith(".env")]
