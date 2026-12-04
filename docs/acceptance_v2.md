# 拜拜 Go 第 2 版驗收條件與介面契約

第 2 版的完成定義：**`python verify.py` 和 `python verify_v2.py` 都印出 `OK`**。

- 第 1 版的驗收（`verify.py`、`tests/`、`docs/acceptance.md`）一個字都不改；第 2 版的改動不能讓它失敗。
- 第 2 版的測試放在 `tests_v2/`，由 `verify_v2.py` 執行。
- 速度門檻和第 1 版相同：語音辨識 ≤ 30 秒（`BAIBAI_MAX_VOICE_S`），按「幫我找」到回覆 ≤ 5 秒（`BAIBAI_MAX_REPLY_S`）。

```
python verify_v2.py           第 2 版驗收（印出 OK 才算通過）
python verify_v2.py --quick   跳過瀏覽器實測與整批 CER（永遠不會印 OK）
python verify_v2.py -k 名稱   只跑名稱符合的測試（除錯用，不會印 OK）
```

## 一、驗收項目

| 編號 | 項目 | 通過條件 |
|---|---|---|
| 1-1 | 民雄火車站 → 民雄慶誠宮 | 步行路線長度 ≤ 直線距離 × 1.8（真實街道最短約 1.7 倍），而且不經過「建國路一段95巷」 |
| 1-2 | 民雄火車站附近的廟 | 民雄火車站起點西側 800 公尺內的在地廟，步行路線長度 ≤ 直線距離 × 1.6 + 150 公尺 |
| 1-3 | 起點接到最近的路段 | 20 個固定的隨機起點：路線第 2 點（接上路網的點）離起點的距離，和起點到最近路段的距離相差 ≤ 1 公尺 |
| 1-4 | 推薦速度 | 三個預設起點的推薦都在 5 秒內回覆 |
| 2-1 | GPS 遠離路線（API） | `source: "gps"`、離路線 5 公里：`far: true`、`new_route: null`；加 `allow_far: true` 才重新規劃 |
| 2-2 | GPS 遠離路線（瀏覽器） | 出現確認框；按「否」路線不變；按「是」路線改變 |
| 2-3 | 模擬照舊 | `source: "sim"` 偏離 140 公尺以上：直接重新規劃（`far` 不是 true） |
| 3-1 | 換起點即時更新（瀏覽器） | 有結果後換起點：不用重講，會再呼叫一次 `/api/recommend`（起點是新的），卡片更新 |
| 3-2 | 點地圖設起點（瀏覽器） | 沒在模擬時點地圖：起點選單變成 `map`，自動重新推薦，起點是點的位置；**第 11 區改操作**：要先按「📍 改出發地點」（`start-pick`）才會用點地圖改起點，改完按鈕自動關掉 |
| 4-1 | 模擬中點遠處（瀏覽器） | 藍點移到點的位置（≤ 30 公尺）、出現偏離提示、路線改變 |
| 4-2 | 模擬中點路線上（瀏覽器） | 藍點移到點的位置（≤ 15 公尺）、路線不變、沒有偏離提示 |
| 5-1 | 再聽一次（瀏覽器） | 按下後播放次數 +1 |
| 5-2 | 自動唸關閉（瀏覽器） | 模擬走路時指示換了 2 次以上，播放次數都不變 |
| 5-3 | 進度欄位（API） | 沿路線回報：`progress_m` 遞增、`remaining_m` 遞減，兩者和實際走過/剩下的距離差 ≤ 20 公尺；`elevation_m` 和海拔剖面差 ≤ 1.5 公尺 |
| 5-4 | 海拔圖「你在這裡」（瀏覽器） | 模擬時海拔圖的 `data-progress-m` 增加，文字有「你在這裡」 |
| 6-1 | 指定明天 07:00 出發 | 下一班 = 離線時刻表裡「明天那個星期」在 07:00＋走到站牌時間之後最早的一班 |
| 6-2 | 星期不同、班次不同 | 找一條平日和週日班次不同的路線，兩天各算一次，都和時刻表一致 |
| 6-3 | 末班已過 | 所有方案等車都超過 120 分鐘時：`note` 含「末班車已經過了」、`recommend` 是 `walk` |
| 6-4 | 一週班表格式 | 離線時刻表與 TDX 快取的每一班車都有 7 碼星期資訊 |
| 6-5 | 出發時間（瀏覽器） | 選明天 07:00 後，`/api/recommend` 送出的 `depart_at` 是明天 07:00 |
| 7-1 | 公車詳細資料 | 站牌、上下車站、時刻表正確，下一班和推薦一樣，步行段接到站牌 |
| 7-2 | 即時動態計算（固定假資料） | 車在上車站前 3 站、到站預估 480 秒 → `stops_away` 3、`minutes` 8 |
| 7-3 | 即時動態（真的打 TDX） | 格式正確（不檢查有沒有車） |
| 7-4 | 共用快取 | 10 個請求同時查同一條路線，上游只被查 ≤ 2 次（到站預估、車位各 1）；接著 30 秒內再查，上游不再被查 |
| 7-5 | 超過額度 | 上游回 429：1 秒內回傳上一次的資料，`stale: true` |
| 7-6 | 公車詳細頁（瀏覽器） | 看得到地圖、時刻表、即時區塊；開著時會更新，關掉後不再查詢 |
| 8-1 | 分段行程 | 4 段齊全；第 1 段終點離上車站 ≤ 30 公尺；第 4 段終點離廟 ≤ 30 公尺 |
| 8-2 | 段落切換 | 依序回報位置：段落照順序切換、「再 N 站」不增加、下車前一站 `bell: true`，最後抵達 |
| 8-3 | 走路段偏離 | 第 1 段偏離 140 公尺以上：重新規劃，新路線終點離上車站 ≤ 30 公尺 |
| 8-4 | 坐車不誤報 | 坐車段沿公車路線移動，不會判定偏離 |
| 8-5 | 排序 | 同一種配對（主祀/配祀/最近主祀）內，依「實際花費時間」排序（建議搭車用搭車總時間，否則用走路時間） |
| 8-6 | 搭公車帶路（瀏覽器） | 按下後模擬依序跑完 4 段到抵達畫面，每段都有語音；**第 11 區改操作**：點有公車的卡片（`data-has-bus="1"`）→ 路線頁按「🚌 搭公車去」（`choose-bus`） |
| 9-1 | 0 dB 合成語音 | 前處理後 CER ≤ 只加噪音的 CER + 0.02 |
| 9-2 | 5、10 dB 合成語音 | 前處理後 CER：5 dB ≤ 0.145、10 dB ≤ 0.050 |
| 9-3 | 錯字修正 | 打字「我想拜土地宮」→ 神明是土地公 |
| 10-1 | 時間說法（`/api/intent` 的 `intent.when`） | 明天早上七點、後天下午兩點、後天七點半（算早上）、後天兩點（算下午）、只說「後天」→ `need_time: true`、「N號」取最近還沒過的那天、「M月N號」、禮拜幾取最近還沒過的；`label` 一定有星期幾 |
| 10-2 | 對／不對（`answer`） | 對、沒錯、好 → `yes`；不對、不是 → `no`；換一間、不是這間 → `next`；「不對，是土地公」→ `no` 而且神明是土地公 |
| 10-3 | 放假日提醒 | `data/holidays.json` 有 2026、2027 年（含春節）；放假日 `when.holiday` 是假日名稱、`holiday_note` 提醒查客運公告；平常日沒有 |
| 10-4 | 推薦出發時間 | `/api/recommend` 帶 `suggest_date`：每個有步行路線的結果都有 `suggest`；公車班次在 7 點後、由早到晚不重複、出門比上車早；走路就好建議 08:00；**第 11 區改規則**：班次與出門時間都在 `suggest.from` 以後（明天沒給時間＝07:00），走路照 `from` 出發，不再寫死 7 點與 08:00 |
| 10-5 | 起點打字 | `GET /api/place?q=新港奉天宮` 座標在奉天宮 50 公尺內；找不到回 404 |
| 10-6 | 長輩模式：先確認才帶路（瀏覽器） | `?mode=elder`，說「附近有拜媽祖的廟嗎」→ 唸出內容含媽祖與星期幾、還沒帶路；按「對」→ 進入路線頁；**第 12 區改操作**：講完要自己再按一下大按鈕結束錄音 |
| 10-7 | 長輩模式：聽不清楚兩次（瀏覽器） | 兩次沒聽到 → 出現打字欄並提醒請家人幫忙或自己打字；打「我想去拜土地公，明天早上八點」→ 確認含正確星期與早上8點；按「對」→ 明天才出發，出現「開始帶路」；改用年輕人模式 → 條件帶過去（選廟頁、明天 08:00）；**第 12 區改操作**：講完要自己再按一下大按鈕結束錄音 |
| 10-8 | 年輕人模式推薦出發時間（瀏覽器） | 出發時間選「幫我推薦時間」→ 送 `suggest_date`、卡片出現推薦時間；點一個 → `depart_at` 變成那天那個時間；**第 11 區改規則**：推薦模式時間欄可以填「大概幾點以後」（送 `suggest_from`），推薦按鈕 `data-departure` 都在那之後；「看這天全部班次」（`suggest-more`）展開的班次（`suggest-all-item`）不比推薦的少 |
| 11-1 | 推薦時間從幾點開始（API） | 明天、`suggest_from=13:00`：`suggest.from` 是 13:00；公車最多 3 班、由早到晚不重複、出門 ≥ 13:00 且比上車早、都在 `all` 裡，`all` 也都 ≥ 13:00；走路照 13:00 出發、`arrive` = 13:00 + 走路分鐘 |
| 11-2 | 今天從現在開始（API） | 今天、不給時間：`from` 跟現在差 ≤ 2 分鐘，已經開走的不推薦 |
| 11-3 | 太晚沒車（API） | 明天 23:30 以後：不出錯；沒車時改走路並說明「沒有公車」 |
| 11-3b | 格式錯誤（API） | `suggest_from` 不是 HH:MM → 400 |
| 11-4 | 長輩只說「今天」（API） | 一樣從現在開始推薦 |
| 11-5 | 用哪個時間算：現在（API） | 不給 `depart_at`：`basis.now` 是 true、`label` 有「現在」和星期幾 |
| 11-6 | 用哪個時間算：指定（API） | `depart_at` 明天 09:00：`label` 有「明天」、正確星期、「早上9點」 |
| 11-7 | 推薦模式的公車框（API） | 明天 13:00：`basis.depart_at` 是明天 13:00，公車框的下一班 ≥ 13:00（不再用 07:00） |
| 11-8 | 清單上方寫出時間（瀏覽器） | `basis-line` 先有「現在」，改成明天 09:00 後有「明天」和星期幾 |
| 11-9 | 沒按改出發地點（瀏覽器） | 點地圖 3 秒內不重新推薦、起點不變 |
| 11-10 | 走路／搭公車兩顆按鈕（瀏覽器） | 卡片上沒有 `walk-nav`／`bus-nav`；有公車的廟進路線頁有 `choose-walk`、`choose-bus`，剛好一顆 `data-recommended="1"`，跟卡片上的建議一致 |
| 11-11 | 沒公車的廟（瀏覽器） | 不出現選擇區（`choose-walk`、`choose-bus` 都看不到），直接走路帶路（原計畫是只出現 `choose-walk`；改的原因：多一塊選擇區會讓頁面變長、按「模擬走路」時地圖被捲出畫面，第 1 版的拖曳測試會失敗） |
| 11-12 | 搭車再改走路（瀏覽器） | 按 `choose-bus` 出現 `trip-phase`；再按 `choose-walk` → `trip-phase` 不見、走路路線還在 |
| 11-13 | 按「不對」切語音（瀏覽器） | 長輩模式確認句在唸時按「不對」：0.5 秒內停掉，最後唸的是「請再按一次大按鈕…」；**第 12 區改操作**：講完要自己再按一下大按鈕結束錄音 |
| 11-14 | 晚到的語音不播（瀏覽器） | 第一句的語音檔晚到時，不會在新的一句之後播出來 |
| 11-15 | 換頁切語音（瀏覽器） | 年輕人模式點卡片、還在唸時回清單：0.5 秒內停掉 |
| 11-16 | 錄音前切語音（瀏覽器） | 長輩模式在唸時按大按鈕：開始錄音時語音已停；**第 12 區改操作**：講完要自己再按一下大按鈕結束錄音 |
| 11-17 | 分頁圖示（API） | `GET /favicon.ico` 回 200；首頁有 `rel="icon"` 而且是 🏮 |
| 12-1 | 沒說去哪（API） | 「我要去拜拜」「帶我去廟裡」「明天早上八點去拜拜」→ `need_what: true`；「我想去拜拜」`status` 仍是 ok（第 1 版）；第三句時間聽得出來 |
| 12-2 | 有說去哪（API） | 「附近有拜媽祖的廟嗎」「我想去新港奉天宮」→ `need_what: false` |
| 12-3、12-4 | 長輩模式先問一次（瀏覽器） | 「我要去拜拜」→ 老實唸出原句並問「有想去…」、還沒推薦；回「媽祖」→ 確認句有媽祖和星期幾 |
| 12-5 | 說「沒有」（瀏覽器） | 不再問，直接推薦附近的廟 |
| 12-6 | 時間要記住（瀏覽器） | 「明天早上八點去拜拜」→「土地公」→ 確認句有土地公、明天的星期幾、早上8點 |
| 12-7 | 不沿用上一次（瀏覽器） | 先完成土地公，再說「我要去拜拜」→ 要問，不能出現土地公 |
| 12-8 | 停頓不切掉（瀏覽器） | 「附近有拜媽祖的廟嗎（停 3 秒）明天早上八點出發」講完才按結束 → 確認句同時有媽祖和明天早上8點 |
| 12-9 | 最長 20 秒（瀏覽器） | 不按結束：15 秒時還在錄，19～23 秒間自動結束並送出 |
| 12-10 | 年輕人模式也自己按結束（瀏覽器） | 說完 5 秒還在錄，按一下才送出，確認畫面有媽祖 |
| 12-11 | 年輕人模式先問一次（瀏覽器） | 打「我要去拜拜」→ 確認畫面老實寫原句並問「有想去…」，按鈕是「沒有，推薦附近的」，按下去出現卡片 |
| 報告 | 真人錄音 | 列出國語（安靜/穩定雜訊）、國語（電風扇）、台語三組的 CER 與意圖正確率；**不算通過或失敗**；`data/human/` 沒有錄音就略過 |

說明：
- 9-1、9-2 用的是第 1 版的 8 句合成語音與粉紅噪音，和調參數用的是同一批，報告要照實寫。門檻只用合成語音決定，真人錄音只報數字。
- 6-1、6-2 用離線時刻表（`BAIBAI_DISABLE_TDX=1`）以求結果固定。

## 二、介面契約（第 2 版新增或改變的部分）

### 起點與路線
- `PRESETS` 的「民雄火車站」座標在前站（鐵路西側）。
- 路線 `geometry` 的第 1 點是使用者的起點，第 2 點是起點接到最近路段上的點（投影點）。最後一點是目的地。

### `POST /api/position`
輸入新增：
- `source`：`"sim"`（預設）或 `"gps"`
- `allow_far`：布林，預設 false

輸出新增：
- `progress_m`、`remaining_m`：沿路線已走 / 剩下的公尺數
- `elevation_m`：目前位置的海拔
- `far`：布林。`source` 是 `gps`、離路線超過 1000 公尺、`allow_far` 不是 true 時為 true，這時 `off_route: true`、`new_route: null`

### `POST /api/recommend`、`POST /api/transit`
輸入新增 `depart_at`：`"YYYY-MM-DDTHH:MM"`（台灣時間），不給代表現在。

公車方案（`transit`）新增：
- `note`：所有方案等車都超過 120 分鐘時，寫「今天的末班車已經過了，最早明天 HH:MM」（或對應的說法，必須含「末班車已經過了」），而且 `recommend` 是 `walk`。這時 `options` 照樣列出（隔天最早的班次）
- 每個方案新增：`option_id`、`area`（`City/ChiayiCounty` 或 `InterCity`）、`route_uid`、`subroute_uid`、`direction`、`board_index`、`alight_index`、`walk_to_stop_min`、`walk_from_stop_min`

推薦結果排序：指定廟名的排第一；其餘先依配對種類（主祀 → 配祀 → 最近主祀），同種類內依實際花費時間（`transit.recommend` 是 `bus` 時用 `options[0].total_min`，否則用 `route.walk_min`）。超過步行上限的排後面的規則不變。

### 公車資料格式（離線時刻表與 TDX 快取）
`routes[]` 每條：`name, area, route_uid, subroute_uid, direction, stops: [{name, uid, lat, lon}], trips: [{days, times}]`
- `days`：7 碼字串，星期一到星期日，`1` 代表有開，例如 `"1111100"`
- `times`：每站的 `"HH:MM"` 或 null

### `POST /api/bus/detail`
輸入：`{"option": 公車方案物件, "start": {lat, lon}, "temple_id", "depart_at"(可省略)}`
輸出：`route_name, stops: [{name, lat, lon}], board_index, alight_index, timetable: ["HH:MM", …]（上車站在出發那天所有有開的班次，由早到晚，不重複；時刻表上有寫的時刻都要列出）, next_departure, walk_to_stop: [[lat, lon], …]（起點 → 上車站）, walk_from_stop: [[lat, lon], …]（下車站 → 廟）`

### `POST /api/bus/live`
輸入：`{"option": 公車方案物件}`
輸出：`updated_at, stale（布林）, buses: [{plate, lat, lon}], next（{plate, stops_away, minutes} 或 null）, message`
- 伺服器快取：同一條路線的到站預估最多 30 秒向上游查一次、車位最多 60 秒查一次；同時多個請求只會有一個去查上游。
- 上游失敗或 429：回傳上一次的資料並設 `stale: true`，不等待額度恢復。
- `next.minutes` = 到站預估 `EstimateTime` ÷ 60 四捨五入（照 TDX 給的值，不再扣掉資料經過的時間）；`next.stops_away` = 上車站的順序 − 車子目前最近站牌的順序。
- `message`：沒有車在路上時必須有說明文字（例如「目前沒有車在路上，下一班表定 06:25」）；有車時可以是空字串。

### `POST /api/trip`
輸入：`{"start": {lat, lon}, "temple_id", "option": 公車方案物件, "speed_factor", "depart_at"(可省略)}`
輸出：`trip_id, legs`，依序 4 段：
1. `{"kind": "walk", "route": 路線物件}`（走到上車站）
2. `{"kind": "wait", "stop": {name, lat, lon}, "route_name", "departure"}`
3. `{"kind": "bus", "route_name", "stops": [上車站 … 下車站], "geometry", "departure", "arrival"}`（站牌之間以直線連接）
4. `{"kind": "walk", "route": 路線物件}`（走到廟）

### `POST /api/trip/position`
輸入：`{"trip_id", "lat", "lon", "source"}`
輸出：`phase`（`walk_to_stop`、`wait`、`bus`、`walk_to_temple`、`arrived`）、`leg_index`、`instruction`、`stops_left`（坐車時）、`bell`（下一站要下車時為 true）、`off_route`、`new_route`、`share_url`（抵達時）
- 切換規則：離上車站 ≤ 30 公尺 → `wait`；沿公車路線離開上車站 ≥ 100 公尺 → `bus`；離下車站 ≤ 50 公尺（在坐車之後）→ `walk_to_temple`；離廟 ≤ 25 公尺 → `arrived`
- 只有兩段走路會判斷偏離

### `GET /api/health`
新增 `tdx_calls`：即時資料向上游查詢的累計次數（含假資料模式）。

### 測試用環境變數
- `BAIBAI_TDX_FIXTURE=檔案.json`：即時動態改讀這個檔案（每次向上游查詢時重新讀），內容 `{"RealTimeByFrequency": [...], "EstimatedTimeOfArrival": [...]}`，欄位和 TDX 相同
- `BAIBAI_TDX_FAKE_429_AFTER=N`：前 N 次上游查詢正常，之後都當成 429
- `BAIBAI_LIVE_TTL_S=秒數`：覆寫即時快取的時間（預設到站預估 30、車位 60）

### 長輩說話模式與推薦出發時間（第 10 節）
- `POST /api/intent` 多回傳 `answer`（`yes`／`no`／`next`／`null`）與 `intent.when`：`{now, date, time, depart_at, need_time, label, holiday, holiday_note}`（沒講時間是 `null`）。
- `POST /api/recommend` 可帶 `limit`（預設 3，選廟頁送 8）與 `suggest_date`（`YYYY-MM-DD`，結果加 `suggest: {kind: "bus"|"walk", times: [...]}`）。
- `GET /api/categories`：首頁分類按鈕；`GET /api/place?q=`：起點打字。
- 網頁：`mode-elder`、`mode-young`、`elder-talk`、`elder-say`、`elder-yes`、`elder-no`、`elder-go`、`elder-help`、`elder-type`、`elder-type-submit`、`to-young`、`elder-next`、`start-here`、`start-text`、`start-text-go`、`suggest-time`、`category`；網址 `?mode=elder` 直接進長輩模式，沒指定就用上次的模式（預設年輕人模式）。

### 操作改善（第 11 節）
- `POST /api/recommend` 可帶 `suggest_from`（`HH:MM`，大概幾點以後；沒給時今天＝現在、其他天＝07:00；今天一律不早於現在；格式錯回 400）。推薦模式沒給 `depart_at` 時，公車框用 `suggest_date + suggest_from` 算。
- `suggest`：公車 `{kind: "bus", from, times: 前 3 班, all: 那天 from 以後全部（最多 30 班）}`，每班 `{leave, departure, route_name, board_stop, total_min}`；走路 `{kind: "walk", from, times: [{leave, arrive, walk_min}], note}`（沒車時 note 說明）。班次直接用那天的時刻表算；比最快一班多 15 分鐘以上的繞路班次不列。
- 回傳多 `basis: {depart_at, label, now}`：這次是用哪個時間算的，`label` 一定有星期幾。
- `GET /favicon.ico`：🏮（SVG）。
- 網頁：`basis-line`、`suggest-more`、`suggest-all-item`、`suggest-time` 的 `data-departure`、`start-pick`（`aria-pressed`）、`start-pick-hint`、`choose-walk`、`choose-bus`（建議的有 `data-recommended="1"`）、卡片 `data-has-bus="1"`；`walk-nav`、`bus-nav` 拿掉。
- 點卡片仍會先畫走路路線（直接按模擬走路或手機定位帶路就等於選走路）；有公車時語音改問要走路還是搭公車。
- `window.__baibai.speaking()` → `{playing, text}`。換頁、按返回、長輩模式按鈕、開始錄音、點卡片都會先停掉正在唸的；每句有編號，晚到的舊語音檔不播。

### 錄音與先問一次（第 12 節）
- 錄音（兩種模式）：按一下開始、說完再按一下結束，最長 20 秒自動結束並送出；不再因為停頓自動送出。這改了第 1 版驗收文件「停頓後自動送出」的行為，原因是使用者回饋長輩講到一半停下來想就被切掉。第 1 版的語音瀏覽器測試不會按結束，會錄滿 20 秒才送出（辨識約 3 秒，仍在 30 秒內）。
- `/api/intent`、`/api/voice` 多回 `need_what`（沒有神明也沒有廟名）與 `any_place`（「沒有」「都可以」…）；`status` 不變。
- 長輩模式：沒說去哪 → 唸「我聽到您說『…』。請問有想去拜哪一種神明或哪一間廟嗎？沒有的話…」，只問一次；下一句有神明或廟名就照著找，沒有就推薦附近的；先講的時間保留；每次新的一次都清掉上次的條件，只有確認時說「不對」才保留剛剛的內容。
- 年輕人模式：同樣的情況確認畫面寫原句並問，`confirm-yes` 變「沒有，推薦附近的」、`confirm-retry` 變「我要再說一次」。
- `window.__baibai.recording()` → `{on, seconds}`；`?test=1` 時有 `window.__baibai.elderHear(text)`（當作長輩說了這句）。

### 網頁（`data-testid`）
新增：

| testid | 元素 |
|---|---|
| `far-confirm`、`far-yes`、`far-no` | GPS 離路線很遠時的確認框與按鈕 |
| `gps-nav` | 用手機定位帶路 |
| `instruction` | 目前的導航指示文字 |
| `replay` | 再聽一次 |
| `auto-say` | 自動唸開關（checkbox，預設勾選） |
| `elevation-profile` | 海拔圖（canvas），屬性 `data-progress-m` 是目前已走公尺 |
| `here-label` | 海拔圖下方「你在這裡：…」文字 |
| `depart-mode`（`now` / `custom`）、`depart-day`（`today` / `tomorrow`）、`depart-time`（`HH:MM`） | 出發時間 |
| `type-input`、`type-submit` | 打字輸入 |
| `bus-box` | 推薦卡片裡的公車方案框（點了打開詳細頁） |
| `bus-detail`、`bus-detail-map`、`timetable-row`、`bus-live`、`bus-detail-close` | 公車詳細頁 |
| `walk-nav`、`bus-nav` | 走路帶路、搭公車帶路 |
| `trip-phase` | 分段行程目前段落 |

`window.__baibai` 新增：
- `routeId`：目前導航中的路線 id
- `route()`：目前路線的 `geometry`
- `latLngToPoint(lat, lon)`：回傳該點在**瀏覽器視窗**上的 `{x, y}`（像素，和滑鼠事件的 clientX/clientY 同一套座標）
- `pointToLatLng(x, y)`：視窗像素位置（clientX/clientY）對應的 `{lat, lon}`
- `stepIndex`：目前導航到第幾個轉彎步驟（換步驟時改變）
- `phaseLog`：分段行程經過的段落，依序 `{phase, t}`（`t` 是 `performance.now()`）
- `playLog`：每次播放語音時加一筆 `{t, text}`（`t` 是 `performance.now()`）

測試模式（網址加 `?test=1`）：公車詳細頁每 3 秒更新一次（一般是 30 秒）。

其他畫面規則：
- 出發時間（`depart-mode` 等）放在起點選單旁邊，一直顯示，不用先有推薦結果。改了出發時間時，若已有推薦結果，就用新時間重新推薦（和換起點一樣）。
- 模擬走路跑分段行程時，等車段在 3 秒內結束（快轉），坐車段依班表的坐車時間乘上倍速移動。
- GPS 確認框按「否」：停止手機定位帶路；再按一次「用手機定位帶路」會重新詢問。
- 點地圖時，廟的標記與路線不能擋住點擊：模擬中點在路線上也要讓藍點移過去。

### 播放規則
- 「自動唸」關閉時，導航的所有自動語音（轉彎、偏離、抵達、段落切換）都不播；「再聽一次」照樣可以播。
- 100 倍測試速度下，轉彎提示不唸，但分段行程的段落切換與抵達照樣唸。
