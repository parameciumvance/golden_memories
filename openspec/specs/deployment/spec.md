# deployment Specification

## Purpose

定義服務部署與更版的可觀察契約：容器化、單行程運行、版本回報對應部署標籤、卡圖經掛載 volume 提供、以及推送版本標籤後線上自動更新，使維運對齊姊妹專案 `../gash_card_battle`。

## Requirements

### Requirement: 容器化單行程服務

服務 SHALL 可建置成容器映像檔並以單一 uvicorn 行程運行。因對局狀態存於行程記憶體，部署 MUST 以單一行程運作，不得以多 worker 或多 replica 執行。映像檔 SHALL 依鎖定（含雜湊）的相依清單安裝，以確保可重現建置。

#### Scenario: 以單行程容器運行

- **WHEN** 以發佈的映像檔啟動服務
- **THEN** 服務 SHALL 以單一 uvicorn 行程提供 API 與前端，並可通過健康檢查

### Requirement: 版本回報對應部署標籤

執行中的服務回報的版本號 SHALL 對應其部署時的版本標籤（由建置時注入）；在無標籤的開發環境 SHALL 回退為可辨識的預設值（如 `dev`）。

#### Scenario: 線上版本等於部署標籤

- **WHEN** 以某版本標籤建置並部署的映像檔運行後查詢版本
- **THEN** 回報的版本 SHALL 等於該標籤

### Requirement: 卡圖經掛載 volume 提供

卡圖資源 SHALL 由執行環境以掛載 volume（或等效的外部目錄，經環境變數指定）提供，SHALL NOT 被提交進版本庫或打包進容器映像檔。卡圖缺席時服務 SHALL 仍能啟動，僅該部分圖像無法顯示。

#### Scenario: 無卡圖仍可啟動

- **WHEN** 服務在卡圖 volume 尚未放入內容時啟動
- **THEN** 服務 SHALL 正常啟動並提供對戰，卡圖放入後重新整理即生效

### Requirement: 推送標籤後自動更新

發佈新版 SHALL 透過「推送版本標籤 → CI 自動測試、建置並推送映像檔到 registry → 部署環境自動拉取並重啟」完成，SHALL NOT 需要人工登入部署主機操作。測試未通過時 SHALL NOT 產生新映像檔，線上維持原版本。

#### Scenario: 標籤觸發自動發佈

- **WHEN** 推送一個版本標籤且全套測試通過
- **THEN** CI SHALL 建置並推送對應映像檔，部署環境 SHALL 於其後自動更新到該版本，無需人工登入主機

#### Scenario: 測試失敗不發佈

- **WHEN** 推送版本標籤但測試未通過
- **THEN** SHALL NOT 產生或推送新映像檔，線上 SHALL 維持既有版本
