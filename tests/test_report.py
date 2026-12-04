"""ui/report.py: the «Сообщить о проблеме» issue text and link."""
import csv
import urllib.parse
from pathlib import Path


from core.version import VERSION


ROOT = Path(__file__).resolve().parents[1]


CSV = ROOT / "i18n" / "strings_ru_en.csv"


def rows():
    return {r[0]: r for r in csv.reader(CSV.open(encoding="utf-8-sig", newline=""))}


# ================================================================== 88: no graphics card in the issue form
def test_r88_issue_body_without_gpu(app, monkeypatch):
    from ui import platform_win as pw
    assert not hasattr(pw, "gpu_names") and not hasattr(pw, "dx12_supported")
    monkeypatch.setattr(pw, "windows_version", lambda: "Windows 11 23H2 (build 22631)")
    body = urllib.parse.parse_qs(urllib.parse.urlparse(app.issue_url()).query)["body"][0]
    assert "Graphics" not in body and "DirectX" not in body
    assert body == f"App version: {VERSION}\nWindows: Windows 11 23H2 (build 22631)\nLanguage: ru\n\nDescribe the problem:\n"
    r = rows()["issue.body"]
    assert "{gpu}" not in r[2] + r[3] and "{dx12}" not in r[2] + r[3]


# ------------------------------------------------------------------ 3. issue
def test_issue_url_has_version_windows_language(app, monkeypatch):
    from ui import platform_win as pw
    monkeypatch.setattr(pw, "windows_version", lambda: "Windows 11 23H2 (build 22631)")
    url = app.issue_url()
    assert url.startswith("https://github.com/") and "/issues/new?body=" in url and "title=" not in url
    body = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["body"][0]
    assert body == f"App version: {VERSION}\nWindows: Windows 11 23H2 (build 22631)\nLanguage: ru\n\nDescribe the problem:\n"   # 88
    assert len(url) <= 2000
    opened = []
    monkeypatch.setattr(app, "open_url", opened.append)
    app.report_issue()
    assert opened == [url]
    print("issue URL:", url)
