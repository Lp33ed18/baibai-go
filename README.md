# 拜拜 Go：聽得懂長輩的拜拜路線夥伴

**BaiBai Go: A Voice-First Temple Route Companion for Seniors**

多媒體技術概論（115 學年度第 1 學期）期末專題，並參加 USR「共創長者幸福人生」成果競賽。

<p align="center"><img src="assets/baibaigo_demo.gif" alt="BaiBai Go 介面示意動畫：說話、推薦、地圖導航、平安抵達" width="260"></p>

## 這是什麼

長輩喜歡到廟裡拜拜，但常因為路不熟、樓梯多、怕走太遠而減少出門。拜拜 Go 讓長輩按一個大按鈕說「我想去拜拜」，就推薦附近合適的廟和路線，用語音一步一步帶路，抵達後用 LINE 通知家人。服務範圍是嘉義縣民雄鄉、新港鄉。

語音最適合長輩，但在戶外常常失靈：周圍吵、長輩講話小聲、高頻聽力退化。所以本專題的技術重點是**語音的前後處理**：

```
麥克風（手機或電腦瀏覽器，錄原始 PCM）
 → 輸入前處理      ← 自己實作：重取樣 16 kHz、語音偵測（能量＋過零率）、頻譜相減降噪、音量正規化＋限幅
 → 語音辨識        （faster-whisper small，在自己電腦上跑）
 → 意圖擷取        （廟名只講一部分或被聽成同音字，用拼音比對也找得到，例如「武古王」→ 五穀王廟）
 → 廟宇與路線推薦（地形坡度、Tobler 步行時間、休息點、公車）
 → 語音合成        （Windows 內建語音；有 Azure 金鑰就用 Azure）
 → 輸出處理        ← 自己實作：聽力補償 EQ、響度正規化＋限幅
 → 喇叭
```

## 功能

- **兩種模式**：「👵 長輩說話模式」全部用說的——一句話講要去哪種廟或哪間廟、什麼時候出發（例如「我想去拜媽祖，明天早上七點出發」），地點和時間哪個先講都可以，系統分開記、缺什麼問什麼（只講時間會先說「好，…出發」再問要去哪，地點最多問兩次，還是沒講就推薦附近的；只講地點就當作現在出發）。系統唸出聽到的內容（一定有幾月幾號星期幾）和推薦的廟，這時紅色大按鈕會收起來，只留「✅ 對」「❌ 不對」「🔄 換一間」三個大按鈕，按「對」才開始帶路；按「不對」大按鈕回來，可以重說或直接更正（「不對，是土地公」，剛剛的其他內容保留）；只講哪天沒講幾點會推薦出發時間（按「好，就這個時間」或「我要說別的時間」）；沒說要去哪也沒說時間（例如只說「我要去拜拜」）會老實唸出聽到的話、問有沒有想去的，沒有就推薦附近的；放假日會提醒查客運公告；聽不清楚兩次就提醒請家人幫忙或自己打字，也可以一鍵改用年輕人模式（條件會帶過去）。「🧑 年輕人幫忙找」可以點神明分類、打字、選起點（現在的位置、預設地點、打地名或廟名、在地圖上點）和出發時間（也可以「幫我推薦時間」）。
- **按一下說話**：按一下開始、說完再按一下結束（講到一半停下來想也不會被切掉，最多 20 秒自動送出），確認畫面顯示聽到的句子和條件；也可以打字或點快速選項。
- **找廟**：可以說神明（媽祖、月老、文昌、土地公）、廟名、「腳不好」「拄拐杖」（走路速度調慢）、「不要太遠」、「坐公車」。
  找神明的順序：當地主祀 → 當地配祀（人工查證並附來源）→ 全台最近的主祀（跨縣市就建議搭車或請家人載）。
- **路線評分**：`成本 = 預估步行時間 + 陡下坡懲罰`，經過休息點（便利商店、公園、座椅、廟宇）的路段打折。步行速度用 Tobler 公式依坡度計算，再乘上長輩速度係數（一般 0.8、腳不好 0.55）。推薦卡片顯示步行時間、上下坡、休息點和警告，地圖附海拔剖面。
- **大眾運輸**：走太久或說要坐公車時，查「走到站牌 → 搭車 → 走到廟」的方案（TDX 一週班表，沒有金鑰就用離線時刻表），和純走路比較；推薦依「實際要花的時間」排序。可以選「現在出發」或指定今天／明天幾點，末班車過了會直接說。
- **公車詳細頁**：點推薦卡片裡的綠色公車框，看停靠站、上車站時刻表、路上的車和「下一班幾分鐘到、還有幾站」（伺服器共用快取：到站預估 30 秒、車子位置 60 秒才問一次 TDX，超過呼叫上限就先給上一次的資料）。
- **搭公車帶路**：點有公車的廟，在路線頁按「🚌 搭公車去」（建議的那顆會加亮；直接按模擬走路或手機定位就等於走路去），依位置自動切換「走到站牌 → 等車 → 坐車（再幾站、提醒按下車鈴）→ 走到廟」。
- **導航**：逐步語音指示，可以「再聽一次」或關掉「自動唸」；海拔圖上標出「你在這裡」。手機可以用 GPS 帶路（離路線超過 1 公里會先問要不要從現在位置重新找路）；展示時用「模擬走路」，在地圖上點一下或拖曳藍點就能跳過去，離開路線會提醒走錯路並重新規劃。
- **換起點即時更新**：有推薦結果後，換預設起點、按「📍 改出發地點」再點地圖（沒按的話滑地圖、點地圖都不會改到起點）或改出發時間，會馬上重新推薦。
- **推薦出發時間**：出發時間選「幫我推薦時間」，再選哪天和「大概幾點以後」（今天預設現在、其他天預設早上 7 點），每間廟列出那之後的 3 班公車和出門時間，也可以展開「看這天全部班次」點選；走路不用等車，會寫照那個時間出發大約幾點到。清單上方會寫「以下用『…』出發來算」。
- **語音不重疊**：換頁、按返回、長輩模式按「對／不對」或大按鈕時，正在唸的會立刻停掉，晚到的舊語音不會再播。
- **通知家人**：抵達後按「通知家人」打開 LINE 分享畫面，自己選家人送出（不需要 LINE API）。
- **處理前後比較頁**（`/compare`）：混入 0、5、10 dB 噪音，比較降噪前後的波形、頻譜圖、辨識結果和字元錯誤率；以及聽力補償 EQ 前後的 A/B 試聽。

## 安裝與執行（Windows）

需要：Windows 10/11、[Python 3.13](https://www.python.org/downloads/)、網路（第一次執行要下載資料）、麥克風。

1. 下載這個專案（GitHub 頁面的 **Code → Download ZIP** 解壓縮，或用 `git clone https://github.com/Lp33ed18/baibai-go.git`），在 PowerShell 進到專案資料夾。

2. 建立虛擬環境並安裝套件：

   ```powershell
   python -m venv .venv
   ```

   ```powershell
   .venv\Scripts\Activate.ps1
   ```

   ```powershell
   pip install -r requirements.txt
   ```

   如果 `Activate.ps1` 被擋（「因為這個系統上已停用指令碼執行」），先執行 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` 再試一次。

3. （選用）設定金鑰：把 `.env.example` 複製一份改名成 `.env`，填上 TDX 金鑰（公車即時資料用）。沒有 `.env` 也能用，公車改用離線時刻表。

   ```powershell
   Copy-Item .env.example .env
   ```

   - TDX 運輸資料流通服務：到 <https://tdx.transportdata.tw/> 註冊，會員中心 → API 金鑰，把 Client Id、Client Secret 填進 `TDX_CLIENT_ID`、`TDX_CLIENT_SECRET`。
   - 選填 Azure 語音合成：`AZURE_SPEECH_KEY`、`AZURE_SPEECH_REGION`。
   - 程式只從專案資料夾的 `.env` 讀金鑰；`.env` 不會進 git，請不要把它傳給別人。

4. 啟動：

   ```powershell
   python app.py
   ```

   **第一次執行會自動下載**：語音辨識模型（約 0.5 GB）、OpenStreetMap 步行路網與休息點（約 5–10 分鐘）、內政部地形資料（約 33 MB），全部好了才會自動打開瀏覽器（<http://127.0.0.1:8000/>）。之後啟動大約 30 秒。

   其他選項：`python app.py --port 8001`（換連接埠）、`python app.py --no-browser`（不自動開瀏覽器）。

   **開發者版本**：`python app.py --dev` 會把每次說話的錄音和辨識結果存到 `data/dev_recordings/`（畫面上方會出現「開發者版本：會存錄音」），之後用 `python tools/review_dev.py` 一筆一筆聽、改正實際說的句子，選「加入測試」就會複製到 `data/human/`，`python verify_v2.py` 的真人報告多一組「開發者錄音」。錄音不會進 git。**上架或用 ngrok 給別人用時不要加 `--dev`**（會存到別人的聲音），一般 `python app.py` 不存任何錄音。

## 用手機（ngrok）

手機瀏覽器要錄音、定位，必須是 HTTPS 網址，所以用 [ngrok](https://ngrok.com/) 把電腦上的程式轉成 HTTPS 網址：

1. 註冊 ngrok（免費），照官網說明安裝並設定 authtoken（`ngrok config add-authtoken <你的 token>`，token 不要外流）。
2. 先照上面啟動 `python app.py`，再開另一個 PowerShell：

   ```powershell
   ngrok http 8000
   ```

   免費帳號可以在 ngrok 後台領一個固定網址，用 `ngrok http 8000 --url <你的固定網址>` 開，每次網址都一樣。
3. 用手機打開 ngrok 顯示的 `https://…` 網址。第一次會看到 ngrok 的提醒頁，按 **Visit Site** 即可。

另一個選擇是 Cloudflare 的免費通道：`cloudflared tunnel --url http://localhost:8000`（每次網址不同）。

注意：開著通道時，知道網址的人都能使用你的電腦上的這個程式，用完請關掉 ngrok（Ctrl+C）。分享給別人用時請用一般的 `python app.py`，不要加 `--dev`。

## 驗收

```powershell
pip install -r requirements-dev.txt
```

```powershell
python -m playwright install chromium
```

```powershell
python verify.py
```

```powershell
python verify_v2.py
```

兩個都印出 `OK` 才算完成（第 1 版與第 2 版）。驗收條件與介面契約見 [docs/acceptance.md](docs/acceptance.md)、[docs/acceptance_v2.md](docs/acceptance_v2.md)。`python verify.py --quick` 只跑快的部分；整批字元錯誤率表：`python tools/run_eval.py --clips tests/fixtures/generated --sentences tests/fixtures/sentences.json --out build/eval/table.csv`。

## 還沒做到的（未來工作）

- **台語**：用 4 句真人台語錄音測試，辨識幾乎都錯（字元錯誤率約 0.75）。Whisper small 沒有台語，要換台語語音模型（例如以台語語料微調的模型）才行。
- **聽懂沒有關鍵字的句子**：現在的意圖判斷靠關鍵字（神明、廟名、「腳不好」等），換個說法沒講到關鍵字就聽不懂。之後可以改用語意比對或小型語言模型。
- **前處理在風扇這類真實噪音下**：依估計訊噪比決定要不要做頻譜相減，門檻只用合成粉紅噪音校正；真人在電風扇旁的錄音，前處理後反而稍差，需要更多真實錄音再調。
- **公車路線形狀**：坐車段在地圖上是站和站之間的直線，沒有用公車實際行駛的路線形狀。
- **擴展到全台**：現在步行路網、地形、公車班表只有民雄、新港，範圍外的廟只給地址、建議請家人載和 Google 地圖按鈕。全台要換成路線引擎（例如 OSRM、GraphHopper、Valhalla，networkx 放不下全台路網）、全台地形資料（約 600 MB），以及可以轉乘的大眾運輸規劃（GTFS＋RAPTOR 這類演算法或外部服務）；廟名比對也要依位置分辨全台數千間同名的廟。

## 資料來源與授權

| 資料 | 來源 | 授權 |
|---|---|---|
| 寺廟名稱、主祀神祇、地址、座標 | 內政部全國宗教資訊網寺廟登記資料（[data.gov.tw 8203](https://data.gov.tw/dataset/8203)），整理成 `data/temples.json`（`tools/build_temples.py`，不含電話與負責人） | 政府資料開放授權條款第 1 版 |
| 配祀（人工查證） | `data/secondary_deities.json`，每筆附來源。目前：新港奉天宮月老，來源為[自由時報報導](https://news.ltn.com.tw/news/life/breakingnews/3780134) | 只引用事實並附出處 |
| 地形高度 | 內政部 20 公尺網格數值高程模型，嘉義縣分幅 2025 年版（[data.gov.tw 176927](https://data.gov.tw/dataset/176927)） | 政府資料開放授權條款第 1 版 |
| 步行路網、休息點、地圖底圖 | © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors | ODbL |
| 公車站牌、路線、班表 | 交通部 [TDX 運輸資料流通服務](https://tdx.transportdata.tw/) | 依 TDX 資料使用規範 |
| 國定假日、春節（放假日提醒） | 行政院人事行政總處「中華民國政府行政機關辦公日曆表」（[data.gov.tw 14718](https://data.gov.tw/dataset/14718)），2026、2027 年整理成 `data/holidays.json`（`tools/build_holidays.py`） | 政府資料開放授權條款第 1 版 |
| 語音辨識模型 | [faster-whisper](https://github.com/SYSTRAN/faster-whisper)（OpenAI Whisper small 的 CTranslate2 版本） | MIT |

資料互相衝突時以政府登記資料為準。OpenStreetMap 的資料可能不完整，階梯只做語音提醒、不計分。

## 常見問題

- **一直停在「準備中」**：第一次執行要下載路網和模型，看 PowerShell 視窗的進度訊息；網路慢時可能超過 10 分鐘。下載失敗就關掉重開，已下載的部分會保留在 `cache/`。
- **瀏覽器說沒辦法使用麥克風**：電腦上用 `http://127.0.0.1:8000` 開才行（不要用區網 IP）；手機一定要用 ngrok 的 https 網址。並在瀏覽器允許麥克風。
- **沒有聲音／語音很奇怪**：Windows 設定 → 時間與語言 → 語音，安裝「中文（台灣）」語音（曉涵 Yating 或 Hanhan）。
- **公車查不到**：沒有 `.env` 金鑰時用離線時刻表，班次可能不是最新。鄉間公車班次少，晚上常常沒有車。
- **辨識不準**：靠近麥克風、說完再按一下結束；很吵的地方可以改用快速選項或打字。
- **8000 連接埠被占用**：`python app.py --port 8001`。
- **想重新下載資料**：刪掉 `cache/` 資料夾再啟動。

## 檔案導覽

| 檔案 | 內容 |
|---|---|
| [app.py](app.py) | 主程式入口 |
| [baibaigo/](baibaigo/) | 主程式：`audio.py`（前後處理）、`stt.py`、`tts.py`、`intent.py`、`temples.py`、`terrain.py`、`routing.py`、`recommend.py`、`nav.py`、`transit.py`、`server.py` |
| [static/](static/) | 網頁介面（主畫面、比較頁） |
| [data/](data/) | 整理好的廟宇資料、人工查證的配祀、公車離線時刻表 |
| [tools/](tools/) | 資料整理、整批評估、產生簡報與動畫的腳本；`review_dev.py` 整理開發者版本的錄音 |
| [tests/](tests/)、[verify.py](verify.py) | 驗收程式 |
| [docs/](docs/) | 驗收條件、討論紀錄、分工與時程 |
| [Midterm_Presentation.pptx](Midterm_Presentation.pptx)、[Midterm_Script.md](Midterm_Script.md) | 期中簡報與講稿（期中當時的版本） |
| [BaiBaiGo_mockup.html](BaiBaiGo_mockup.html) | 期中的介面示意（示範資料） |

## AI 使用說明

本專題使用 Anthropic 的 AI 工具 Claude（Claude Code）輔助程式撰寫、資料查證與文件整理；系統設計、功能取捨與驗收判斷由作者決定，程式以 `verify.py` 自動驗收。

## 點子來源

本專題構想來自信義公益基金會「集點子」平台的〈長輩專屬拜拜路線推薦〉。
