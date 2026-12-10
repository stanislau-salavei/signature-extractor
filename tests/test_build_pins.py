"""Remark 133: a reproducible Windows build — actions pinned to commits, exact Python and Inno Setup versions,
dependencies installed from a hashed lock file that agrees with packaging/constraints-win.txt."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WF = (ROOT / ".github" / "workflows" / "build-installer.yml").read_text(encoding="utf-8")


def _pins(text, hashed=False):
    pins, cur = {}, None
    for raw in text.splitlines():
        line = raw.split("#")[0].strip()
        if not line or line.startswith("--index-url"):
            continue
        if line.startswith("--hash=sha256:"):
            assert re.fullmatch(r"--hash=sha256:[0-9a-f]{64}( \\)?", line), raw
            pins[cur][1] += 1
            continue
        m = re.fullmatch(r"([A-Za-z0-9_.\-]+)==([0-9][0-9A-Za-z.]*)( \\)?", line)
        assert m, raw
        cur = m.group(1).lower().replace("_", "-")
        pins[cur] = [m.group(2), 0]
    return {k: v[0] for k, v in pins.items()} if not hashed else pins


def test_every_action_is_pinned_to_a_commit_with_its_version():
    uses = re.findall(r"uses:\s*(\S+)(.*)", WF)
    assert len(uses) >= 6
    for ref, comment in uses:
        name, _, sha = ref.partition("@")
        assert re.fullmatch(r"[0-9a-f]{40}", sha), ref
        assert re.search(r"#\s*v\d+\.\d+\.\d+", comment), (ref, comment)


def test_exact_python_and_inno_setup():
    assert re.search(r'python-version:\s*"3\.14\.\d+"', WF)              # remarks 180, 194
    assert re.search(r'INNO_VERSION:\s*"6\.\d+\.\d+"', WF)
    assert "choco install innosetup --version $env:INNO_VERSION" in WF
    assert 'throw "Inno Setup' in WF                        # a different compiler fails the build


def test_lock_is_hashed_and_matches_the_constraints():
    lock = _pins((ROOT / "packaging" / "requirements-win.lock").read_text(encoding="utf-8"), hashed=True)
    cons = _pins((ROOT / "packaging" / "constraints-win.txt").read_text(encoding="utf-8"))
    assert lock and all(n >= 1 for _, n in lock.values()), "every locked package needs a --hash"
    assert {k: v for k, (v, _) in lock.items()} == cons


def test_ci_installs_only_the_lock():
    assert "pip install --require-hashes --no-deps -r packaging/requirements-win.lock" in WF
    assert "--upgrade pip" not in WF and "-c packaging/constraints-win.txt" not in WF
