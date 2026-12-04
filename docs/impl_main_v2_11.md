# 第 11 區主程式修改步驟

依據：主程式修改計畫（2026-12-03 對話中確認）；測試對照：[test_plan_v2_11.md](test_plan_v2_11.md)；測試和主程式交錯的整體順序：[impl_steps_v2_11.md](impl_steps_v2_11.md)。
狀態：還沒開始，等「好了，請開始」。

這份只寫**主程式**怎麼改。每一步都有「怎麼確認」；後端改完 `py_compile`，前端改完在瀏覽器跑對應的測試。

---

## 一、後端

### 步驟 1　`transit.py`：推薦出發時間改成「從幾點開始」

| 編號 | 做什麼 | 怎麼確認 |
|---|---|---|
| 1-1 | `suggest(start, temple, walk_only_min, date, n=3, want_bus=False, start_time=None)`：`start_time` 是 "HH:MM"；沒給時，今天＝現在（取到分鐘），其他天＝07:00 | `py_compile` |
| 1-2 | 改成**直接用那天的時刻表**算全部班次，不再一班一班呼叫 `plan()`：<br>① 用 `plan(start, temple, walk_only_min, 起算時間)` 取得最佳的上車站、下車站、路線（只呼叫一次）<br>② 用現有的 `timetable(route, board_index, weekday)` 拿那天在上車站的全部發車時刻<br>③ 每一班：出門＝發車 − 走到站牌 − 5 分；坐車時間用現有的 `next_trip`／`_time_at` 算；只留「出門 ≥ 起算時間」的班次 | 用 python 單獨呼叫，跟原本版本比對同一天、同一間廟的前 3 班：發車時間要一樣 |
| 1-3 | 回傳格式：<br>公車 `{"kind":"bus","from","times":[前 3 班],"all":[全部，最多 30 班]}`，每班 `{leave, departure, route_name, board_stop, total_min}`<br>走路 `{"kind":"walk","from","times":[{"leave":from,"arrive","walk_min"}]}` | 印出一次結果看格式 |
| 1-4 | 那天起算時間以後已經沒車：回傳走路，加 `note`：「這天 HH:MM 以後沒有公車了」 | 用 23:30 呼叫一次 |
| 1-5 | 「公車比較好」的判斷不變：`want_bus` 或最快一班的總時間比走路短 | 跟原本行為一樣 |

**停下來的條件**：1-2 比對時前 3 班對不起來（例如不同路線、時間差超過 1 分鐘），先停下來跟使用者說明，不硬調。

### 步驟 2　`server.py`：推薦 API

| 編號 | 做什麼 | 怎麼確認 |
|---|---|---|
| 2-1 | `RecommendIn` 加 `suggest_from: str \| None = None`；格式不是 HH:MM 回 400 | `py_compile` |
| 2-2 | `do_recommend`：有 `suggest_date` 但沒有 `depart_at` 時，`depart_at` 用 `suggest_date + "T" + (suggest_from 或預設)`，取代寫死的 `T07:00`；預設規則同 1-1 | 打一次 API，看公車框的 `next_departure` 跟推薦的第一班一致 |
| 2-3 | 把 `suggest_from` 傳給 `recommend.recommend()` | — |
| 2-4 | 新增 `GET /favicon.ico`：回一個小 SVG，內容是 🏮，`media_type="image/svg+xml"` | 瀏覽器開 `/favicon.ico` 看到燈籠 |

### 步驟 3　`recommend.py`

| 編號 | 做什麼 | 怎麼確認 |
|---|---|---|
| 3-1 | `recommend(..., suggest_date=None, suggest_from=None)`，傳給 `transit.suggest(start_time=suggest_from)` | `py_compile` |
| 3-2 | 回傳加 `basis`：<br>有 `depart_at`：`{"depart_at", "label": when.label(now, 那天, 那個時間), "now": false}`<br>沒有：`{"depart_at": 現在, "label": "現在出發，今天（…）…", "now": true}`（用 `when.label(..., now_flag=True)`） | 打兩次 API（有／沒有時間），看 `label` 都有星期幾 |

### 步驟 4　後端整體確認

| 編號 | 做什麼 | 怎麼確認 |
|---|---|---|
| 4-1 | `py_compile` 全部改過的 .py | 通過 |
| 4-2 | 跑第 11 區的 API 測試和改過的 10-4 | 通過 |
| 4-3 | 跑第 2 版 6、8、10 區（出發時間、搭車帶路、長輩模式） | 舊的沒壞 |

---

## 二、前端（`static/app.js`、`index.html`、`style.css`）

### 步驟 5　語音：立刻切掉、晚到的不播（先做，後面都會用到）

| 編號 | 做什麼 | 怎麼確認 |
|---|---|---|
| 5-1 | 新增 `let sayId = 0, sayingText = ""` 和 `hush()`：`audioEl` 有就 `pause()`，`sayId += 1` | — |
| 5-2 | `say()`：開頭先 `hush()`，記下 `const id = sayId`；語音檔回來後 `if (id !== sayId) return`（已經有新的一句，這句丟掉）；播放時記 `sayingText` | — |
| 5-3 | 呼叫 `hush()` 的地方：`go()`（換頁，popstate 也會走到）、`startRecording()` 開頭、`selectResult()` 開頭、長輩模式按鈕（`elder-yes`、`elder-no`、`elder-talk`、`elder-go`、`to-young`）的事件一開始 | — |
| 5-4 | `window.__baibai.speaking = () => ({ playing: !!audioEl && !audioEl.paused, text: sayingText })` | 瀏覽器 console 呼叫看得到 |
| 5-5 | 確認 | 長輩模式說完、在唸確認句時按「不對」，聲音馬上停；跑 11-13～11-16 |

### 步驟 6　出發時間與推薦（第 1、2 件）

| 編號 | 做什麼 | 怎麼確認 |
|---|---|---|
| 6-1 | `setDepartMode`：`depart-time` 只在「現在出發」時 disabled，推薦模式可以填 | — |
| 6-2 | 推薦模式換日子時：今天預設填現在，明天、後天預設 07:00；使用者自己改過（記一個 `timeTouched`）就不覆蓋 | — |
| 6-3 | 新增 `suggestFrom()`：推薦模式回傳 `depart-time` 的值；`findTemples` 送出時帶 `suggest_from` | 看送出的請求 |
| 6-4 | `renderResults` 推薦區：<br>按鈕加 `data-departure`<br>公車：按鈕下面加 `suggest-more`「看這天全部班次 ›」，點了展開 `all`，每班是 `suggest-all-item`，點了呼叫 `useSuggested(leave)`<br>走路：「走路不用等車，隨時可以出發；照 15:00 出發，大約 15:16 到」<br>有 `note` 就顯示 | 畫面看一次 |
| 6-5 | 清單最上面加 `<div data-testid="basis-line">`：「以下用『{basis.label}』出發來算」 | 現在出發、指定時間、推薦各看一次 |
| 6-6 | 長輩模式 `elderPlan`：只講哪天沒講幾點時，今天不帶時間（後端自動從現在算）、其他天照舊；唸的推薦句用回傳的第一班 | 長輩模式打「今天」試一次 |
| 6-7 | 確認 | 跑 11-8、10-8（改過的） |

### 步驟 7　「📍 改出發地點」按鈕（第 3 件）

| 編號 | 做什麼 | 怎麼確認 |
|---|---|---|
| 7-1 | `index.html` 地圖卡片加 `<button data-testid="start-pick" aria-pressed="false">📍 改出發地點</button>` 和提示文字 `start-pick-hint`（平常隱藏）；只在清單頁顯示 | — |
| 7-2 | `app.js` 加 `let picking = false` 和 `setPicking(on)`：改 `aria-pressed`、按鈕加 `.on` 樣式、顯示／隱藏提示 | — |
| 7-3 | `onMapClick`：清單頁 `if (!picking) return`；改完起點後 `setPicking(false)`；模擬走路時的跳藍點邏輯不動 | — |
| 7-4 | 起點選單選「在地圖上點一下」→ `setPicking(true)`；`go()` 離開清單頁 → `setPicking(false)` | — |
| 7-5 | `style.css`：按鈕開著時變色 | — |
| 7-6 | 確認 | 滑地圖、點地圖起點不變；按了才會變；跑 11-9、3-2（改過的）、第 2 版 4 區 |

### 步驟 8　走路／搭公車兩顆大按鈕（第 4 件）

| 編號 | 做什麼 | 怎麼確認 |
|---|---|---|
| 8-1 | `renderResults`：拿掉 `walk-nav`、`bus-nav` 小連結和它們的事件；有公車選項的卡片加 `data-has-bus="1"` | — |
| 8-2 | `index.html` 路線頁（`nav` 區上方）加 `<div id="choose">`，裡面 `choose-walk`、`choose-bus` 兩顆大按鈕 | — |
| 8-3 | `selectResult(i)`：<br>照舊畫走路路線、設定 `routeId`（第 1 版測試要能直接按模擬走路）<br>填按鈕文字「🚶 走路去（約 xx 分）」「🚌 搭公車去（約 xx 分）」；沒公車就藏 `choose-bus`<br>建議的那顆（`transit.recommend`）加 `data-recommended="1"` 和「建議」標籤<br>有公車：唸「要走路去還是搭公車去？建議 xx。」；沒公車：照舊唸第一句走路指示 | — |
| 8-4 | `choose-bus` → 呼叫原本 `bus-nav` 做的 `startTrip(i, option)`；`choose-walk` → `stopEverything()` 後重畫走路路線、唸第一句走路指示；兩顆按鈕記錄目前選了哪一個（`.picked` 樣式） | — |
| 8-5 | 按「模擬走路」或「用手機定位帶路」時，如果還沒選，就當作選走路（`.picked` 跑到走路那顆） | — |
| 8-6 | `style.css`：兩顆按鈕加大（跟長輩模式按鈕差不多）、建議的綠色、選到的加框 | — |
| 8-7 | 確認 | 跑 11-10～11-12、8-6（改過的）；再跑第 1 版 `tests/test_ui.py` 和第 2 版 2、5 區（重唸會數播放次數，特別注意） |

### 步驟 9　分頁圖示（第 6 件）

| 編號 | 做什麼 | 怎麼確認 |
|---|---|---|
| 9-1 | `index.html` `<head>` 加 `<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>🏮</text></svg>">` | 分頁標籤出現燈籠；伺服器不再出現 `/favicon.ico 404` |

---

## 三、收尾

| 編號 | 做什麼 | 怎麼確認 |
|---|---|---|
| 10-1 | `README.md` 功能說明補：推薦時間可以選幾點以後、全部班次、改出發地點按鈕、走路／搭車選擇 | 讀回 |
| 10-2 | 完整跑 `python verify.py`、`python verify_v2.py`（背景、分開跑） | 兩個都印 OK |
| 10-3 | 另派新的 agent 檢查 `app.js` 的語音切換和地圖點擊（最容易出錯的兩塊） | 回報沒有問題，或有問題就修 |
| 10-4 | 請使用者重開 `python app.py` 實際操作；commit 等使用者說 | 使用者確認 |

## 規則

- 同一個方法試 2 次還失敗 → 停下來寫失敗原因，換方法或問使用者。
- 第 1 版測試絕對不改；第 2 版測試只改計畫列的 3-2、8-6、10-4、10-8。
- 只改上面列的地方；路線規劃、坡度、GPS、公車即時資訊、語音辨識、雜訊前處理不動。
