# Codex 與 Claude 共用修改紀錄

- 2026-12-04（Claude）：清除沒有使用的程式碼，行為不變。刪除 `track/state.py`（TrackState）與 `fusion/coldstart.py`（ColdStart），兩者從未被呼叫；`pickup.detect` 拿掉恆為 False 的 `coldstart_done` 參數（拿取的 integrity 原本就一律是 `estimated` 或 `degraded`）。設定移除未使用的 `fusion.camera_offline_after_s`、`fusion.max_clock_skew_s`、`backend.max_retry_queue` 與整個 `[state]` 區段；舊的 server.toml 仍可載入，多出的鍵只會記一筆警告並忽略（以前未知鍵會讓啟動失敗）。地圖模型移除伺服器沒用到的 `pickup_zone`、`has_overlap`、`gap_len`、`floorplan`；`SegmentEstimator` 移除未使用的 `window`。`scripts/dev_broker.py` 改用共用的 `_aio.run`。更新 CLAUDE.md、docs/map-schema.md 與 replay／sim 說明中已過時的描述。

- 2026-12-03（Claude）：融合判斷寫入系統紀錄。每個判斷（新建、交接、重複編號、追丟接回、變色、合併、離開最後鏡頭、判定拿取或不記帳＋原因、重啟）記成一筆，約每秒一批送後端 `POST /api/ingest/fusion-trace`，在系統紀錄頁用 gid 搜尋即可看到整條路徑。`sim/replay.py` 新增 `--trace` 輸出同樣的紀錄。移除已無用的 `crossings` 回報路徑。

- 2026-12-02（Claude）：同一台鏡頭在前一盤 entry 後 1.5 秒內（`twin_window_s`）又出現新的 Pi 編號，視為同一盤的第二個編號，直接綁到該盤，不再搶上游其他盤的身分；兩個編號都結束才算離開這台鏡頭。依據：穩定鏡頭上相鄰真實盤子至少相隔約 2.5 秒。重播 12/2 下午 30 分鐘（沒人拿盤）：誤記 13 → 2；模擬拿盤（非轉彎鏡頭）乾淨資料 20/20、雜訊資料 28/30 抓到且桌號正確。

- 2026-12-02（Claude）：融合改為單一身分。地圖與計帳都跟著同一個 gid：盤子沒有鏡頭持有、且超過下一台與再下一台的抵達時間，才在最後持有它的鏡頭那段記帳；只被一台鏡頭看過（未經兩台鏡頭交接確認）的盤子不記帳；同顏色、同一趟或下游新出現的暫定盤會併回原編號；下一台漏看由再下一台接回；`unknown` 顏色可與任何顏色配對；配對只用 entry 讀到的顏色。移除 `checkpoints.py`（逐線 FIFO 對帳）與 `handoff_id`。未放在地圖上的來源鏡頭一律忽略（以前會用短名稱 cam-4 等誤餵給別台）。新增 `sim/replay.py` 重播 MQTT 錄製檔。

- 已配對的盤子等速跑到轉彎點。若等候離開事件，接續時順延動畫時鐘，維持原速度。

- 暫定盤在等待期間固定於鏡頭起點。轉彎段需收到上游 `exit` 才開始沿軌道移動，`track_lost` 只保留配對狀態。

- 2026-12-01：預測盤超過本段預估抵達時間及交接容許時間後，停止推送到畫面。保留融合狀態與原有異常、拿取判定。
