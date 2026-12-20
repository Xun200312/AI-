---
title: AI 跨平台社群行銷貼文生成系統
emoji: 📝
colorFrom: gray
colorTo: gray
sdk: gradio
sdk_version: 6.34.0
app_file: app.py
pinned: false
---

# AI 跨平台社群行銷貼文自動生成系統（AI 小編發文器）

透過提示詞將 AI 設定為**資深社群行銷企劃**，使用者只需在極簡網頁介面輸入「產品名稱」、「貼文目的」與「核心賣點」（或直接上傳商品圖片），即可一鍵生成三種截然不同風格的跨平台社群行銷貼文：

- **Facebook**：豐富的故事行銷路線（生活情境帶入 + 痛點共鳴 + 互動 CTA）
- **Instagram**：高質感視覺排版 + 配圖／Reels 建議 + 滿滿精選 Hashtag
- **Threads（脆）**：短小精悍、接地氣幽默風格 + 建議搶頭香留言梗

---

## 核心功能

- **看商品圖構思文案**：上傳商品圖片後，先由視覺模型辨識外觀、配色、材質與氛圍，再交給 Llama-3.1-8B 結合圖片細節撰寫更有畫面感的貼文（只傳圖、少打字也能生成）。
- **本機／雲端自動切換**：
  - **本機模式**：預設透過本地 Ollama（`llama3.1:8b` + `gemma3:4b`）在 GPU 免費離線執行，**免 API Key**。
  - **雲端模式（Hugging Face Spaces）**：自動切換 Groq API（`llama-3.1-8b-instant` + `meta-llama/llama-4-scout-17b-16e-instruct`），站長設定一次 `GROQ_API_KEY` Secret 後，所有訪客點開連結免登入、免下載、免金鑰即可直接使用。
- **Pydantic 結構化驗證與自動重試**：以 Pydantic v2 嚴格定義與驗證三平台 JSON 資料結構，確保各平台段落完整不亂碼。
- **單平台微調重寫、匯出與歷史紀錄**：支援針對單一平台下指令微調、匯出 `.md` / `.json`，並保留工作階段歷史紀錄。

---

## 讓大家透過公開連結使用（訪客免下載、免金鑰）

### 方式一：永久免費上線（24 小時不關機 — Hugging Face Spaces）
1. 前往 [Hugging Face Spaces](https://huggingface.co/new-space) 建立新 Space：
   - **Space SDK**：選擇 **Gradio**
   - **Hardware**：免費 **CPU basic** 即可
   - **Visibility**：選擇 **Public**
2. 將本資料夾中的以下 7 個檔案上傳到該 Space（**不要上傳 `.venv` 與 `.env`**）：
   - `app.py`、`generator.py`、`prompts.py`、`schemas.py`、`index.html`、`requirements.txt`、`README.md`
3. 進入 Space 的 **Settings → Variables and secrets → New secret**：
   - Name：`GROQ_API_KEY`
   - Value：填入你在 [Groq Console](https://console.groq.com/keys) 申請的免費金鑰
4. 等待約 1～2 分鐘自動建置完成，把你的 Space 網址（或加上 `/html` 的極簡版）分享給任何人，**他們完全不需要下載任何程式或申請金鑰**即可在電腦／手機上免費使用！

### 方式二：直接用這台電腦免費分享（完全免 API Key）
1. 雙擊資料夾內的 **`share.bat`**（使用 Windows 內建 `ssh` 免費通道，無須額外下載工具）。
2. 視窗中會出現一組公開 `https://...` 網址：
   - 公開 Gradio 版：`https://你的公開網址`
   - 公開極簡 HTML 版：`https://你的公開網址/html`
3. 把連結傳給朋友或老師，只要這台電腦開著、視窗沒關，任何人點連結都能直接用你本機的 RTX 3070 Ti 免費生成！

---

## 僅在本機自己使用
直接雙擊 `start.bat`，開啟：
- 極簡 HTML 版：`http://127.0.0.1:7860/html`（或直接雙擊 `index.html`）
- Gradio 版：`http://127.0.0.1:7860`
