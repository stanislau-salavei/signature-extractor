"""Remark 129: Ed25519 signature of the update installer — core/signing.py, core/updater.check_signature,
the update dialog, packaging/sign_update.py and the CI step."""
import hashlib
import io
import os
import stat
from pathlib import Path

import pytest

from core import signing as S
from core import updater as U

ROOT = Path(__file__).resolve().parents[1]

# RFC 8032, section 7.1, tests 1–3: (secret key, public key, message, signature)
RFC8032 = [
    ("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
     "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
     "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
    ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
     "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
     "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
    ("c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
     "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", "af82",
     "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"),
]


@pytest.mark.parametrize("sk, pk, msg, sig", RFC8032)
def test_rfc8032_vectors(sk, pk, msg, sig):
    sk, pk, msg, sig = (bytes.fromhex(v) for v in (sk, pk, msg, sig))
    assert S.public_key(sk) == pk
    assert S.sign(sk, msg) == sig
    assert S.verify(pk, msg, sig)
    assert not S.verify(pk, msg + b"\0", sig)
    bad = bytearray(sig)
    bad[40] ^= 0x10
    assert not S.verify(pk, msg, bytes(bad))


def test_against_cryptography_when_installed():
    ed = pytest.importorskip("cryptography.hazmat.primitives.asymmetric.ed25519")
    from cryptography.hazmat.primitives import serialization as ser
    for n in (0, 1, 63, 1000):
        seed, msg = os.urandom(32), os.urandom(n)
        k = ed.Ed25519PrivateKey.from_private_bytes(seed)
        assert S.public_key(seed) == k.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
        assert S.sign(seed, msg) == k.sign(msg)


def test_file_is_streamed_and_same_as_bytes(tmp_path):
    seed = bytes(range(32))
    data = os.urandom(S.CHUNK * 2 + 123)
    p = tmp_path / "setup.exe"
    p.write_bytes(data)
    sig = S.sign(seed, p)
    assert sig == S.sign(seed, data)
    assert S.verify(S.public_key(seed), p, sig)
    p.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
    assert not S.verify(S.public_key(seed), p, sig)


def test_malformed_keys_and_signatures():
    pk = bytes.fromhex(RFC8032[0][1])
    assert not S.verify(pk[:31], b"", b"\0" * 64)
    assert not S.verify(pk, b"", b"\0" * 63)
    assert not S.verify(pk, b"", b"\xff" * 64)            # s >= L
    with pytest.raises(S.SignatureError):
        S.parse_signature("")
    with pytest.raises(S.SignatureError):
        S.parse_signature("not base64 !!")
    assert S.parse_signature("\n" + S.b64(b"\1" * 64) + "\n") == b"\1" * 64


REAL_PUBLIC_KEY = "iTTpC7hT2LpZ1seHsq+8tYzLifzxK4OLb7GCRWHBNf8="     # 2026-12-07, secret UPDATE_SIGNING_KEY


def test_real_key_is_built_in():
    assert S.UPDATE_PUBLIC_KEY == REAL_PUBLIC_KEY
    assert S.embedded_key() == S.unb64(REAL_PUBLIC_KEY, 32)  # signatures are checked
    assert S.embedded_key(S.b64(b"\2" * 32)) == b"\2" * 32
    assert S.embedded_key("PLACEHOLDER-not-a-key") is None


# ------------------------------------------------------------------ updater
def _rel(sig_url="https://github.com/o/r/releases/download/v9/SignatureExtractor-9.0-setup.exe.sig"):
    return U.Release("9.0", "https://github.com/i.exe", "SignatureExtractor-9.0-setup.exe", None, "", "", sig_url)


def _signed(tmp_path, seed=b"\7" * 32, data=b"MZ" + b"q" * 5000):
    p = tmp_path / "SignatureExtractor-9.0-setup.exe"
    p.write_bytes(data)
    return p, S.public_key(seed), (S.b64(S.sign(seed, data)) + "\n").encode()


def test_parse_release_finds_the_sig_asset():
    data = {"tag_name": "v9.0", "assets": [
        {"name": "SignatureExtractor-9.0-setup.exe", "browser_download_url": "https://github.com/a"},
        {"name": "SignatureExtractor-9.0-setup.exe.sha256", "browser_download_url": "https://github.com/b"},
        {"name": "SignatureExtractor-9.0-setup.exe.sig", "browser_download_url": "https://github.com/c"}]}
    rel = U.parse_release(data)
    assert (rel.sha_url, rel.sig_url) == ("https://github.com/b", "https://github.com/c")
    data["assets"].pop()
    assert U.parse_release(data).sig_url is None


def test_check_signature_ok(tmp_path):
    p, pub, sig = _signed(tmp_path)
    assert U.check_signature(_rel(), p, lambda u: sig, pub) == U.SIG_OK and p.exists()


def test_check_signature_bad_deletes_the_installer(tmp_path):
    p, pub, sig = _signed(tmp_path)
    other = S.public_key(b"\x08" * 32)
    assert U.check_signature(_rel(), p, lambda u: sig, other) == U.SIG_BAD and not p.exists()
    p, pub, sig = _signed(tmp_path)
    p.write_bytes(p.read_bytes() + b"!")                  # changed after signing
    assert U.check_signature(_rel(), p, lambda u: sig, pub) == U.SIG_BAD and not p.exists()


def test_check_signature_unreadable_sig_is_bad(tmp_path):
    p, pub, _sig = _signed(tmp_path)

    def offline(u):
        raise OSError("reset")
    assert U.check_signature(_rel(), p, offline, pub) == U.SIG_BAD and not p.exists()
    p, pub, _sig = _signed(tmp_path)
    assert U.check_signature(_rel(), p, lambda u: b"garbage", pub) == U.SIG_BAD


def test_built_in_key_rejects_a_signature_of_another_key(tmp_path):
    p, _pub, sig = _signed(tmp_path)                       # signed with a test key, not the app's key
    assert U.check_signature(_rel(), p, lambda u: sig) == U.SIG_BAD and not p.exists()


def test_r140_no_sig_or_no_key_is_bad(tmp_path, caplog, monkeypatch):
    p, pub, sig = _signed(tmp_path)
    with caplog.at_level("WARNING"):
        assert U.check_signature(_rel(sig_url=None), p, lambda u: sig, pub) == U.SIG_BAD   # no .sig asset
    assert not p.exists() and "has no .sig asset" in caplog.text
    p, pub, sig = _signed(tmp_path)
    monkeypatch.setattr(S, "UPDATE_PUBLIC_KEY", "PLACEHOLDER-not-a-key")
    assert U.check_signature(_rel(), p, lambda u: sig) == U.SIG_BAD and not p.exists()   # no valid key
    assert U.SIG_INSTALL == {U.SIG_OK}


# ------------------------------------------------------------------ the update dialog
class _Resp(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


@pytest.mark.parametrize("case", ["bad", "ok", "unsigned", "sig_offline"])
def test_update_dialog_refuses_a_bad_signature(tmp_path, case):
    from tests.ui_helpers import current_dialog, fresh_app, pump
    with fresh_app(tmp_path) as app:
        data = b"MZ" + b"z" * 200_000
        seed = b"\5" * 32
        good = (S.b64(S.sign(seed, data)) + "\n").encode()
        sig = good if case == "ok" else (S.b64(S.sign(b"\6" * 32, data)) + "\n").encode()
        up = app.updates
        sha = hashlib.sha256(data).hexdigest()
        def fetcher(u):
            if u.endswith(".sha256"):
                return f"{sha}  x".encode()
            if case == "sig_offline":
                raise OSError("reset")
            return sig
        up.fetcher = fetcher
        up.opener = lambda u: _Resp(data)
        up.dest_dir = tmp_path / "dl"
        up.signing_key = S.public_key(seed)
        launched = []
        up.launcher = lambda p: launched.append(p) or True
        up.quit = lambda: None
        rel = U.parse_release({"tag_name": "v9.0", "assets": [
            {"name": "SignatureExtractor-9.0-setup.exe", "browser_download_url": "https://github.com/i.exe"},
            {"name": "SignatureExtractor-9.0-setup.exe.sha256", "browser_download_url": "https://github.com/i.sha256"}]
            + ([] if case == "unsigned" else
               [{"name": "SignatureExtractor-9.0-setup.exe.sig", "browser_download_url": "https://github.com/i.sig"}])})
        up.show(rel)._activate(0)
        if case != "ok":                                   # remark 140: missing / unreadable .sig = bad
            assert pump(app, until=lambda: current_dialog() is not None and not hasattr(current_dialog(), "downloading"),
                        timeout=15)
            dlg = current_dialog()
            assert dlg.title == "Не удалось проверить подлинность обновления"
            assert "".join(t for ln in dlg.lines for t, _ in ln) == \
                "Установка отменена. Скачайте программу со страницы проекта на GitHub."
            assert [b[0] for b in dlg.buttons_spec] == ["ОК"]
            assert launched == [] and not list((tmp_path / "dl").iterdir())
        else:
            assert pump(app, until=lambda: launched, timeout=15)
            assert launched[0].name == "SignatureExtractor-9.0-setup.exe"


def test_english_texts():
    import csv
    rows = {r["id"]: r for r in csv.DictReader(open(ROOT / "i18n" / "strings_ru_en.csv", encoding="utf-8-sig"))}
    assert rows["update.not_genuine.title"]["English"] == "Couldn't verify that the update is genuine"
    assert rows["update.not_genuine.body"]["English"] == \
        "Installation was cancelled. Download the app from the project page on GitHub."


# ------------------------------------------------------------------ packaging/sign_update.py
@pytest.fixture()
def tool():
    import importlib.util
    spec = importlib.util.spec_from_file_location("sign_update", ROOT / "packaging" / "sign_update.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_keygen_writes_a_private_file_and_prints_only_the_public_key(tool, tmp_path, capsys):
    out = tmp_path / "k.secret"
    assert tool.main(["keygen", "--out", str(out)]) == 0
    seed = S.unb64(out.read_text(), 32)
    text = capsys.readouterr().out
    assert S.b64(seed) not in text and S.b64(S.public_key(seed)) in text and "UPDATE_SIGNING_KEY" in text
    if os.name != "nt":
        assert stat.S_IMODE(out.stat().st_mode) == 0o600
    with pytest.raises(SystemExit):
        tool.main(["keygen", "--out", str(out)])           # never overwritten


def test_sign_and_verify(tool, tmp_path, monkeypatch, capsys):
    seed = os.urandom(32)
    exe = tmp_path / "SignatureExtractor-9.0-setup.exe"
    exe.write_bytes(os.urandom(70_000))
    monkeypatch.setenv(tool.ENV, S.b64(seed))
    monkeypatch.setattr(S, "UPDATE_PUBLIC_KEY", "PLACEHOLDER-not-a-key")
    assert tool.main(["sign", str(exe)]) == 0                 # placeholder key: signed, with a warning
    assert "::warning" in capsys.readouterr().out
    sig = S.parse_signature((tmp_path / (exe.name + ".sig")).read_text())
    assert S.verify(S.public_key(seed), exe, sig)
    monkeypatch.setattr(S, "UPDATE_PUBLIC_KEY", S.b64(S.public_key(seed)))
    assert tool.main(["verify", str(exe)]) == 0
    assert tool.main(["sign", str(exe)]) == 0
    monkeypatch.setattr(S, "UPDATE_PUBLIC_KEY", S.b64(S.public_key(b"\1" * 32)))
    with pytest.raises(SystemExit):                            # the secret is not the app's key
        tool.main(["sign", str(exe)])
    assert tool.main(["verify", str(exe)]) == 1
    monkeypatch.delenv(tool.ENV)
    with pytest.raises(SystemExit):
        tool.main(["sign", str(exe)])
    assert S.b64(seed) not in capsys.readouterr().out


def test_ci_signs_with_the_secret_and_fails_a_release_without_it():
    wf = (ROOT / ".github" / "workflows" / "build-installer.yml").read_text(encoding="utf-8")
    step = wf.split("- name: Sign the installer (Ed25519, remark 129)")[1].split("- name:")[0]
    assert "UPDATE_SIGNING_KEY: ${{ secrets.UPDATE_SIGNING_KEY }}" in step
    assert "::warning" in step and "exit 0" in step and "packaging/sign_update.py sign" in step
    # remark 140: a tag (release) build without the secret fails, and the draft release requires the .sig
    assert 'StartsWith("refs/tags/v")' in step and "::error" in step and "exit 1" in step
    assert step.index("exit 1") < step.index("exit 0")
    assert wf.index("Sign the installer") < wf.index("Smoke test of the built program")
    assert "dist/${{ steps.build.outputs.installer }}.sig" in wf
    draft = wf.split("- name: Draft release")[1]
    assert 'test -f "out/$INSTALLER.sig" ||' in draft and '"out/$INSTALLER.sig")' in draft and "--draft" in draft


def test_private_key_files_are_ignored():
    gi = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "*.secret" in gi and "update_signing_key*" in gi
