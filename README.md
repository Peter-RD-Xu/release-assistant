# Release Assistant／發行助手（公開試用版）

試用網址：https://Peter-RD-Xu.github.io/release-assistant/

此目錄可單獨上傳到個人 GitHub 公開儲存庫。不需要上傳上層專案。

內建版本是虛構示範值。Excel 貼上與預覽在本次頁面中處理，重新整理即重置。
分支、Release、tag、PR 都是模擬；尚未串接私人 GitHub 儲存庫。

## 第一次發布（全程用 GitHub 網頁）

1. 用個人帳號開啟 https://github.com/new 。
2. Repository name 輸入 `release-assistant`；選 Public，勾選 Add a README file，建立儲存庫。
3. 儲存庫首頁選 Add file → Upload files，拖入本目錄的 `index.html`，再按 Commit changes。
4. 開啟 Settings → Pages。
5. Build and deployment → Source 選 Deploy from a branch。
6. Branch 選 main、資料夾選 / (root)，按 Save。
7. 等待 Actions 中 pages build and deployment 成功。
8. 回到 Settings → Pages，按 Visit site 開啟發布網址。

網址通常是 `https://你的帳號.github.io/release-assistant/`，以 Pages 顯示的網址為準。
後續更新只需重新上傳新的 index.html。

若使用隨附的自動部署 workflow，請改將 Pages 的 Source 設為 GitHub Actions。
