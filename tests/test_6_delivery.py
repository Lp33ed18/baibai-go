"""⑥ README、PDF、交件。標 final 的只在 `verify.py --final` 跑。"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
import requests

from conftest import ROOT, STARTUP_TIMEOUT, _free_port

README_MUST = ["pip install -r requirements.txt", "python app.py", "ngrok", ".env", "資料來源", "授權", "常見問題"]
SECRET_PATTERNS = [
    # 真金鑰是含數字的長字串；README 裡的 your_client_id_here 這類佔位符不含數字，不算
    re.compile(r"(TDX_CLIENT_ID|TDX_CLIENT_SECRET|AZURE_SPEECH_KEY)\s*[=:]\s*['\"]?(?=[A-Za-z\-_]*\d)[A-Za-z0-9\-_]{16,}"),
    re.compile(r"authtoken\s+(?=[A-Za-z_]*\d)[A-Za-z0-9_]{20,}"),
]


def git(*args):
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stderr
    return r.stdout


def tracked_files():
    return [line for line in git("-c", "core.quotepath=false", "ls-files").splitlines() if line]


def test_readme_sections():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    missing = [w for w in README_MUST if w not in text]
    assert not missing, f"README 缺少：{missing}"


def test_requirements_exist():
    assert (ROOT / "requirements.txt").exists(), "沒有 requirements.txt"


def test_env_example_has_no_values():
    path = ROOT / ".env.example"
    assert path.exists(), "沒有 .env.example"
    keys = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            keys[k.strip()] = v.strip()
    assert {"TDX_CLIENT_ID", "TDX_CLIENT_SECRET"} <= set(keys), ".env.example 缺 TDX 金鑰名稱"
    filled = [k for k, v in keys.items() if v]
    assert not filled, f".env.example 不該有值：{filled}"


def test_no_secrets_or_private_files_tracked():
    files = tracked_files()
    bad = [f for f in files if f == ".env" or f.lower().endswith(".pdf") or f.startswith("data/human/")]
    assert not bad, f"這些檔案不該進 git：{bad}"
    leaks = []
    for f in files:
        p = ROOT / f
        if not p.is_file() or p.stat().st_size > 2_000_000:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if any(pat.search(text) for pat in SECRET_PATTERNS):
            leaks.append(f)
    assert not leaks, f"這些檔案疑似含金鑰：{leaks}"


# ---------- 交件前才跑 ----------

@pytest.mark.final
def test_fresh_install_from_readme():
    status = git("status", "--porcelain")
    assert not status.strip(), "還有沒 commit 的改動；乾淨安裝測的是 commit 後的版本"
    tmp = Path(tempfile.mkdtemp(prefix="baibai-fresh-"))
    proc = None
    try:
        repo = tmp / "baibai-go"
        subprocess.run(["git", "clone", "--quiet", str(ROOT), str(repo)], check=True)
        venv = tmp / "venv"
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
        py = venv / "Scripts" / "python.exe"
        r = subprocess.run([str(py), "-m", "pip", "install", "-q", "-r", "requirements.txt"],
                           cwd=repo, capture_output=True, text=True, timeout=3600)
        assert r.returncode == 0, f"照 README 安裝失敗：{r.stderr[-800:]}"
        port = _free_port()
        log = open(tmp / "server.log", "w", encoding="utf-8")
        proc = subprocess.Popen([str(py), "app.py", "--port", str(port), "--no-browser"], cwd=repo,
                                stdout=log, stderr=subprocess.STDOUT,
                                env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1"))
        t0 = time.time()
        while time.time() - t0 < STARTUP_TIMEOUT:
            assert proc.poll() is None, f"乾淨安裝的主程式啟動後就結束了，看 {tmp / 'server.log'}"
            try:
                if requests.get(f"http://127.0.0.1:{port}/api/health", timeout=2).json().get("ok"):
                    return
            except (requests.RequestException, ValueError):
                pass
            time.sleep(2)
        pytest.fail(f"乾淨安裝的主程式沒有回應，看 {tmp / 'server.log'}", pytrace=False)
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=15)
        shutil.rmtree(tmp, ignore_errors=True)


@pytest.mark.final
def test_submission_pdf():
    pdf = os.environ.get("BAIBAI_PDF")
    if not pdf:
        pytest.fail("用 python verify.py --final --pdf <交件PDF路徑> 指定交件 PDF", pytrace=False)
    from pypdf import PdfReader
    reader = PdfReader(pdf)
    text = "".join(page.extract_text() or "" for page in reader.pages)
    flat = re.sub(r"\s", "", text)
    assert "github.com/Lp33ed18/baibai-go" in flat, "PDF 裡沒有 GitHub 連結"
    assert re.search(r"https?://(www\.)?(youtu\.be|youtube\.com|drive\.google\.com)/", flat), "PDF 裡沒有影片網址"
    assert "ngrok-free.dev" in flat, "PDF 裡沒有寫出手機試用網址（QR code 旁邊也要印網址）"
    assert re.search(r"(使用|運用|生成式|輔助).{0,6}AI|AI.{0,6}(使用|工具|輔助|協助)", flat), "PDF 沒有說明 AI 使用"
    assert "資料來源" in flat, "PDF 沒有資料來源"
    images = sum(len(page.images) for page in reader.pages)
    assert images >= 1, "PDF 裡沒有圖片（QR code）"


@pytest.mark.final
def test_submission_tag():
    assert git("tag", "-l", "v1-submission").strip(), "還沒打 v1-submission tag"
    assert git("rev-parse", "v1-submission^{commit}").strip() == git("rev-parse", "HEAD").strip(), \
        "v1-submission tag 沒有指向目前的版本"


@pytest.mark.final
def test_manual_checks_done():
    items = json.loads((ROOT / "tests" / "manual_checks.json").read_text(encoding="utf-8"))
    todo = [i["what"] for i in items if not i.get("done")]
    assert not todo, "手動檢查還沒做完：\n  - " + "\n  - ".join(todo)
