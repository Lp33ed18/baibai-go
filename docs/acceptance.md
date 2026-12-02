# 驗收條件與介面契約

2026-12-02 定案。**主程式「完成」的唯一判準：`python verify.py` 跑完印出 `OK`。** 交件前再跑 `python verify.py --final`。

驗收程式先寫、主程式後寫：主程式必須照本文件第二部分的介面（網址、欄位、`data-testid`）實作，測試才接得上。要改介面時，先改本文件和測試，再改主程式。

## 一、驗收條件

### ① 端到端語音流程（`tests/test_1_voice.py`、`tests/test_ui.py`）
- 8 段測試語音（`tests/fixtures/sentences.json`）送進 `/api/voice`，解析出的條件全部符合預期。
- 48 kHz 雙聲道的錄音也能處理（手機錄音的格式）。
- 速度：`/api/voice` ≤ 30 秒；按「對，幫我找」到拿到語音回覆（`/api/recommend` + `/api/tts`）≤ 5 秒。門檻可用環境變數 `BAIBAI_MAX_VOICE_S`、`BAIBAI_MAX_REPLY_S` 調整。
- 出錯不卡住：無聲錄音回 `no_speech`、聽不懂的句子回 `not_understood`，都附上給長輩看的提示文字。
- 瀏覽器實測（假麥克風播放測試語音）：按一下說話 → 停頓後自動送出 → 確認畫面出現辨識句子 → 按「對，幫我找」→ 出現推薦卡片並播放語音。主按鈕字級 ≥ 24px。

### ② 路線、海拔、地圖（`tests/test_2_route.py`）
- 3 個預設起點 × 媽祖、月老、土地公：都回傳 1–3 個結果；有步行路線的結果都有路線座標、海拔剖面、步行時間、爬升、下降、休息點、逐步指示。
- 推薦的廟都符合神明條件，並標明是「當地主祀／當地配祀（附查證來源）／全台最近主祀」哪一種。
- 每間廟都標註資料來源（內政部）；回應附上「OSM 資料可能不完整」的提醒。
- 拄拐杖（速度係數 0.55）的步行時間約為一般（0.8）的 1.45 倍。
- 文昌：推薦北港聖安宮，標為跨縣市，不算步行路線，顯示直線距離並建議搭車或請家人載。
- 路網與地形資料有快取，第二次啟動不必重新下載。

### ③ 處理前後比較頁（`tests/test_3_compare.py`）
- `/api/compare/input`：0、5、10 dB 都回傳處理前後的辨識文字、CER、波形、頻譜圖、音檔。
- `/api/compare/output`：EQ 前後兩段音檔都在，處理後的高頻（2 kHz 以上）能量比例比處理前高，且沒有削波。
- `tools/run_eval.py` 產出 8 句 × 3 種訊噪比的 CER 表（CSV），可直接放進 PDF。只檢查表格完整，不設 CER 門檻。

### ④ GPS、導航、LINE（`tests/test_4_nav.py`、`tests/test_ui.py`）
- 沿著路線一點一點回報位置：會依序收到轉彎指示，走到終點時 `arrived` 為真，並附 LINE 分享網址（`https://line.me/R/share?text=`，解碼後含廟名）。
- 位置偏離路線 150 公尺：`off_route` 為真，語音提示「走錯路」，並回傳從目前位置出發的新路線。
- 瀏覽器實測：模擬走路（測試速度）會走到終點並出現「通知家人」按鈕；地圖上的點可以拖曳。

### ⑤ 大眾運輸（`tests/test_5_transit.py`）
- **完整版是必要條件**：`.env` 沒有 TDX 金鑰就不會 OK。
- 用 TDX（`.env` 的金鑰）時：預設起點到附近廟宇，至少一組查得到真實公車方案，附站牌、路線、下一班時間、步行＋等車＋乘車時間，並和純步行比較後給出建議。
- 停用 TDX（`BAIBAI_DISABLE_TDX=1`）時：改用事先下載的時刻表，功能照常。
- 說「坐公車」或步行太久時，推薦結果會附上公車方案。

### ⑥ README、PDF、交件（`tests/test_6_delivery.py`）
- 一般驗收：README 有安裝、執行、ngrok、`.env`、資料來源與授權、常見問題等段落；`.env.example` 列出金鑰名稱但沒有值；repo 裡沒有 `.env`、PDF、金鑰。
- `--final` 另外檢查：
  - 從 git 複製一份乾淨的 repo，只照 README 的指令安裝並啟動，健康檢查通過。
  - 交件 PDF（用 `--pdf 路徑` 指定）含 GitHub 連結、影片網址（YouTube 或 Google Drive）、ngrok 網址文字與 QR code 圖片、AI 使用說明、資料來源。
  - `v1-submission` tag 存在，且指向目前的版本。
  - 手動檢查清單 `tests/manual_checks.json` 全部打勾。

### 手動檢查（`tests/manual_checks.json`，`--final` 才要求）
需要人親自做、程式驗不了的項目：手機透過 ngrok 錄音與定位、手機上 LINE 分享畫面打得開、照 README 從零安裝一次、聽 EQ 前後的差別。做完把該項 `done` 改成 `true` 並填日期。

### 之後的階段：真人驗證（不擋 `OK`）
程式驗收通過之後，用自己錄的 5–10 句真人語音（放 `data/human/`，不進 git）跑 `python verify.py --human`，產出辨識率報告放進 PDF。只報數字、不設門檻。

## 二、介面契約

### 啟動
`python app.py [--port 8000] [--no-browser]`。環境變數 `BAIBAI_DISABLE_TDX=1` 強制不用 TDX。

### API（JSON，除非另外註明）

| 方法與路徑 | 輸入 | 輸出重點 |
|---|---|---|
| `GET /api/health` | | `{"ok": true, "cache": {"road_network": bool, "dtm": bool}}` |
| `GET /api/presets` | | `[{"name": "民雄火車站", "lat", "lon"}, …]`，至少含民雄火車站、中正大學、新港 |
| `POST /api/voice` | multipart `audio`（WAV，任意取樣率、單或雙聲道） | `{"status": "ok"\|"no_speech"\|"not_understood", "text", "intent", "message"}` |
| `POST /api/intent` | `{"text"}` | 同上（打字輸入用） |
| `POST /api/recommend` | `{"start": {"lat","lon"}, "intent"}` | `{"results": [...最多 3 筆], "speech", "notes": [str]}` |
| `POST /api/tts` | `{"text"}` | `audio/wav`（已做聽力補償 EQ 與響度正規化） |
| `POST /api/position` | `{"route_id", "lat", "lon"}` | `{"off_route", "distance_to_route_m", "instruction", "arrived", "share_url", "new_route"}` |
| `POST /api/transit` | `{"start": {"lat","lon"}, "temple_id"}` | `{"source": "tdx"\|"offline", "walk_only_min", "options": [...], "recommend": "walk"\|"bus"}` |
| `POST /api/compare/input` | multipart `audio`、`snr`（0/5/10）、`reference` | `{"noisy": X, "processed": X}`，X = `{"text","cer","wav_b64","waveform":[float],"spectrogram_png_b64"}` |
| `POST /api/compare/output` | `{"text"}` | `{"before_wav_b64", "after_wav_b64"}` |

`intent`：
```json
{"deity": "媽祖"|"月老"|"文昌"|"土地公"|null, "temple_name": str|null,
 "speed_factor": 0.8|0.55, "max_walk_min": int|null, "want_bus": bool}
```

`results[i]`：
```json
{"temple": {"id", "name", "deity", "secondary_deities": [{"name","source"}], "address", "lat", "lon", "source"},
 "match": "primary"|"secondary"|"nearest_primary",
 "cross_county": bool, "straight_km": float, "advice": str|null,
 "route": null | {"route_id", "geometry": [[lat,lon],…], "walk_min", "length_m",
                  "climb_m", "descent_m", "steep_descent_m",
                  "rest_points": [{"name","kind","lat","lon"}], "warnings": [str],
                  "elevation_profile": [[dist_m, elev_m],…],
                  "steps": [{"instruction","lat","lon"}]},
 "transit": null | (同 /api/transit 輸出)}
```

- `cross_county: true` 代表廟在服務範圍（民雄鄉、新港鄉）外，畫面上寫成「在某縣市」或「服務範圍外」；`route` 只有這時才是 `null`，範圍內的結果一定要有步行路線。
- CER 計算規則：辨識文字與參考文字都先去掉標點和空白（只留文字與數字），再算字元編輯距離 ÷ 參考字數。

`options[i]`：`{"route_name", "board_stop", "alight_stop", "next_departure", "walk_min", "wait_min", "ride_min", "total_min"}`

### 網頁（`data-testid`）

| 頁面 | `data-testid` |
|---|---|
| `/` 主畫面 | `talk-button`、`confirm-text`（辨識原文）、`confirm-intent`（解析出的條件，例如「媽祖」「腳不好」）、`confirm-yes`、`confirm-retry`、`retry-prompt`、`result-card`、`map`、`start-preset`（`<select>`）、`sim-walk`、`sim-speed`（`<select>`，選項值 `1`、`5`、`10`）、`sim-dot`、`offroute-alert`、`arrived`、`notify-family`（`<a href="https://line.me/R/share?text=…">`） |
| `/compare` 比較頁 | `compare-upload`（`<input type=file>`）、`compare-snr`（`<select>`，值 `0`、`5`、`10`）、`compare-run`、`compare-result`、`eq-before`、`eq-after` |

- 主畫面網址加 `?test=1` 時，`sim-speed` 多一個選項 `100`，讓測試不用等。
- 每次開始播放語音回覆，頁面把 `window.__baibai.playCount` 加 1（測試用來確認有播出聲音）。
- 點選 `result-card` 會選定那條路線，之後 `sim-walk` 沿這條路線走。

### 整批 CER 表
`python tools/run_eval.py --clips <資料夾> --sentences <sentences.json> --out <CSV> [--noise <資料夾>]`

- 每段 `clip_<id>.wav` 依 0、5、10 dB 混入噪音（沒給 `--noise` 時用程式產生的粉紅噪音），處理前後各辨識一次。
- 只處理 `sentences.json` 列出的 id，資料夾裡其他檔案不理會。
- CSV（UTF-8）欄位：`id,snr_db,reference,text_noisy,cer_noisy,text_processed,cer_processed`。
- 真人驗證用同一支程式，指向 `data/human/`。
