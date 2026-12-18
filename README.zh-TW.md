**Language**: [English](README.md) | [简体中文](README.zh-CN.md) | **繁體中文** | [日本語](README.ja.md)

# 觀變 · 人工智慧演化圖譜

**AI EVOLUTION ATLAS**

*不只記錄變化，更要理解變化。*

**[前往觀變官網](https://guanbian.uk/)**

---

> 居則觀其象而玩其辭，動則觀其變而玩其占。
>
> ——《周易·繫辭上》

## 關於觀變

觀變（Guanbian）是持續更新的人工智慧知識與研究平台。你可以從一個具體問題出發，沿著時間軸，追溯一項技術從研究構想到產品應用的過程。

- **Transformer 改變了什麼？** 在[歷史里程碑](https://guanbian.uk/#/history)中找到 Transformer，再到[技術典範](https://guanbian.uk/#/paradigms)了解注意力機制如何改變模型處理序列的方式。
- **模型發表後，使用者何時能實際體驗？** 對照[模型演化](https://guanbian.uk/#/models)中的 GPT 系列與[產品演化](https://guanbian.uk/#/products)中的 ChatGPT 功能更新，再到[資料檢索](https://guanbian.uk/#/sources)查閱原始公告，核對開放日期與適用範圍。

## 核心內容

| 研究領域 | 關注的問題與資料 |
| --- | --- |
| 歷史演化 | 哪些里程碑改變了人工智慧的研究方向？ |
| 科學基礎 | 數學、統計學與資訊科學如何支撐一種方法？ |
| 核心技術 | 機器學習、深度學習、Transformer、生成式模型與多模態技術 |
| AI 工程 | 模型訓練、推論、檢索增強生成、智慧代理與工程取捨 |
| 模型演化 | 不同機構的模型家族、版本與技術路線 |
| 產品演化 | 功能、應用情境、開放範圍及其變化 |
| 研究來源 | 原始論文、官方文件、技術報告、模型卡與原始碼 |

研究範圍涵蓋 OpenAI、Anthropic、Google、DeepSeek、阿里巴巴（通義千問）、智譜（GLM）、月之暗面（Kimi），也持續擴及全球其他研究機構、開源社群與產品團隊。

## 從資訊到知識

**發現線索 → 保存資料 → 查核證據 → 研究解讀 → 建立關聯 → 持續修訂**

一則報導可以引出一個研究問題。要釐清實際發生了什麼，還得找到原始論文、發布公告或程式碼，核對日期、版本與適用範圍。多篇報導若都轉述同一份公告，追溯到的仍是同一份證據。

觀變區分已查證的事實、公開報導、待查證的資訊與研究者的詮釋。報導篇數無法衡量技術進步，單一指標也難以概括模型或機構的整體實力。資料有缺口時，保留疑問。新證據出現後，補充說明並留下修訂紀錄。

## 系統架構

**本機研究系統**負責蒐集資料、保存版本、查核證據、記錄歷史與編輯內容。研究一件事時，需要分清三個時間。

| 時間維度 | 回答的問題 |
| --- | --- |
| 有效時間（Valid Time） | 變化何時實際發生或生效？ |
| 公開知識時間（Knowledge Time） | 大眾最早何時能得知這件事？ |
| 系統記錄時間（Recorded Time） | 系統何時收錄這筆資料？ |

假如六月發布的報告披露了三月的實驗，回顧四月時，就得區分「當時已經發生」與「當時已經公開」。

**公開閱讀系統**將審閱過的知識快照製成靜態網站。讀者可以瀏覽互動式時間軸、閱讀技術文章、追溯原始資料。網站不直接連接研究資料庫。

## 未來方向

觀變將持續擴充全球模型與產品的演化紀錄，深入解說技術原理與工程取捨，讓讀者更容易從一項技術主張找到支持它的原始證據。

## 儲存庫結構

```text
guanbian/
├── src/                # 研究引擎與資料處理
├── frontend/src/       # 互動式圖譜與閱讀介面
├── frontend/scripts/   # 範例資料、建置腳本與瀏覽器測試
├── seeds/              # 僅含資料結構的 TypeScript 型別宣告
└── tests/              # 離線 Python 測試與測試資料
```

本儲存庫未收錄正式網站的文章、完整研究資料庫、第三方原文存檔、內部審閱紀錄與部署設定。完整內容請見[觀變官網](https://guanbian.uk/)。

## 技術架構

| 層級 | 技術 |
| --- | --- |
| 研究與儲存 | Python 3.12, SQLAlchemy, SQLite |
| 本機介面 | FastAPI |
| 前端 | React, TypeScript, Vite |
| 圖表與公式 | Apache ECharts, KaTeX |
| 開發與測試 | uv, npm, pytest, Playwright, Ruff, mypy |
| 官網部署 | Cloudflare Workers |

<details>
<summary><strong>開發者本機範例</strong></summary>

以下虛構資料僅供本機開發與測試，官網未收錄這組範例。

### 在本機執行範例

準備 Python 3.12、Node.js（建議 22.12 或更新版本） 與 npm 即可。範例無須研究資料庫。

```bash
git clone https://github.com/ZhengyuWang42/guanbian.git
cd guanbian
npm --prefix frontend ci --ignore-scripts
npm --prefix frontend run build:demo
python -m http.server 8080 --bind 127.0.0.1 --directory frontend/demo-dist
```

開啟[潮聲實驗時間軸](http://127.0.0.1:8080/#/history)，跟著虛構的螢港小組，從提出研究問題、公布模型實驗紀錄，一路看到產品開放試用。按住 Ctrl 捲動滑鼠滾輪縮放時間軸，按「完整视窗」還原。在[資料檢索](http://127.0.0.1:8080/#/sources)輸入「发布实验记录」，從資料詳情回到對應節點。

範例介面使用簡體中文，示範歷史時間軸與資料檢索。你可以編輯 [demo-events.json](frontend/scripts/demo-events.json)，重新建置後觀察變化。

### 執行測試

完成範例建置後，在儲存庫根目錄另開終端機，執行下列指令。Python 測試需要 uv。

```bash
npm --prefix frontend exec -- playwright install chromium
npm --prefix frontend run test:demo
uv sync --locked
uv run --locked pytest -q
```

Playwright 檢查圖表縮放與還原、資料篩選、節點跳轉、手機版面與損毀檔案攔截。Python 測試涵蓋資料歸檔、並行存取鎖定、備份與還原。

</details>

## 來源與授權

本儲存庫的原創軟體、配套技術文件與虛構範例資料採用 [MIT 授權條款](LICENSE)。散布軟體副本或其實質部分時，請保留著作權與授權聲明。官網知識內容與品牌素材不在上述授權範圍內。第三方材料依各自的授權條款使用。

## 意見交流

歡迎透過 [GitHub Issues](https://github.com/ZhengyuWang42/guanbian/issues) 更正事實、補充來源或建議研究方向。回報錯誤時，請附上具體條目、相關日期或版本，以及原始資料連結。

---

**[觀變 Guanbian](https://guanbian.uk/)** · 觀察人工智慧的變化，理解變化背後的規律。
