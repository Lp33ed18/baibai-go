"""拜拜 Go 主程式。

用法：python app.py [--port 8000] [--no-browser] [--dev]
  --dev  開發者版本：每次說話的錄音存到 data/dev_recordings/（之後用 tools/review_dev.py 整理）。
         上架或用 ngrok 給別人用時不要加，會存到別人的聲音。
第一次執行會下載語音模型、路網、地形資料（可能要十幾分鐘），之後就很快。
手機要用時另外開 ngrok，見 README。
"""
import argparse
import logging
import os
import threading
import time
import webbrowser

from dotenv import load_dotenv

from baibaigo.config import ROOT


def main():
    ap = argparse.ArgumentParser(description="拜拜 Go")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1", help="預設只接受本機連線；ngrok 會從本機轉進來")
    ap.add_argument("--no-browser", action="store_true", help="不要自動打開瀏覽器")
    ap.add_argument("--dev", action="store_true",
                    help="開發者版本：把每次說話的錄音存到 data/dev_recordings/。用 ngrok 分享給別人時不要加（會存到別人的聲音）")
    args = ap.parse_args()

    load_dotenv(ROOT / ".env")  # 金鑰只從專案根目錄的 .env 讀
    # 只有加 --dev 才存錄音（環境變數或 .env 裡殘留的 BAIBAI_DEV 不算，免得上架版不小心存到別人的聲音）
    os.environ.pop("BAIBAI_DEV", None)
    if args.dev:
        os.environ["BAIBAI_DEV"] = "1"   # server 載入時讀
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    import uvicorn
    from baibaigo import server
    server.start_init()

    if not args.no_browser:
        def open_when_ready():
            while not server.state["ready"] and not server.state["error"]:
                time.sleep(1)
            webbrowser.open(f"http://127.0.0.1:{args.port}/")
        threading.Thread(target=open_when_ready, daemon=True).start()

    if server.DEV:
        print(f"⚠ 開發者版本：每次說話的錄音會存到 {server.DEV_DIR}。用 ngrok 分享給別人時不要用 --dev。")
    print(f"拜拜 Go 啟動中：http://127.0.0.1:{args.port}/（第一次執行要下載資料，請稍候）")
    uvicorn.run(server.app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
