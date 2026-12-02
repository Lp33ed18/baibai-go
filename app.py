"""拜拜 Go 主程式。

用法：python app.py [--port 8000] [--no-browser]
第一次執行會下載語音模型、路網、地形資料（可能要十幾分鐘），之後就很快。
手機要用時另外開 ngrok，見 README。
"""
import argparse
import logging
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
    args = ap.parse_args()

    load_dotenv(ROOT / ".env")  # 金鑰只從專案根目錄的 .env 讀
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

    print(f"拜拜 Go 啟動中：http://127.0.0.1:{args.port}/（第一次執行要下載資料，請稍候）")
    uvicorn.run(server.app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
