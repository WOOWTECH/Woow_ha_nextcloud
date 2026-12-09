# Woow Nextcloud Office Documentation

Public Nextcloud URL remains the sync/WebDAV/mobile URL. Home Assistant sidebar uses an iframe wrapper and preserves the HA headbar.

Collabora is proxied same-origin under the Nextcloud public host:

- `/hosting/*`
- `/browser/*`
- `/cool/*`
- `/collabora-admin/*`

Backups are cold backups because PostgreSQL, Redis, and Nextcloud data are persisted under `/data` and `/share`.

## 設定

每個設定的名稱與說明都在 add-on 的「設定」分頁（英文、繁體中文）。常用的幾項：

- **公開網址**（`NEXTCLOUD_PUBLIC_URL`）：使用者、手機／桌面用戶端與 WebDAV 連線的網址，例如 `https://cloud.example.com`，由 Cloudflare Tunnel 或反向代理轉送到 add-on 的 8000/tcp。選填，新安裝沒有預設值，要打開「顯示未使用的選填設定」才看得到。留空時自動使用 Home Assistant 主機的區網位址加 8000/tcp 的對外埠（例如 `http://192.168.1.10:18080`），只能在區網使用；實際使用的網址會寫在啟動記錄。
- **Home Assistant 網址**（`HA_PUBLIC_URL`）：你開啟 Home Assistant 的網址。填了側邊欄才能把 Nextcloud 嵌在頁面中，否則顯示「在新分頁開啟」的連結。
- **PHP 記憶體上限**（`PHP_MEMORY_LIMIT`，512M／1G／2G，預設 1G）與 **上傳大小上限**（`PHP_UPLOAD_LIMIT`，512M～16G，預設 16G）：php-fpm 與 `occ` 都適用，重新啟動 add-on 後生效。

時區、寄信與信任網域不在 add-on 設定裡（0.2.12 起移除了從未生效的 `TZ`、`trusted_domains`、`trusted_proxies`、`SMTP_*`、`MAIL_*`），請在 Nextcloud 自己的設定處理：

- **時區**：Nextcloud 依各使用者的瀏覽器與「個人設定」顯示時間。
- **寄信（SMTP）**：Nextcloud「管理設定 → 基本設定 → 電子郵件伺服器」。
- **信任網域**：add-on 每次啟動依「公開網址」自動設定（另含 localhost、127.0.0.1、homeassistant）；另需其他網域時，用 Nextcloud 的 `occ config:system:set trusted_domains <編號> --value=<網域>` 新增。

## 升級保護（未發布）

- `occ upgrade` 失敗時，初始化會立即失敗；不要把容器重新啟動視為修復完成，也不要直接換回舊映像配新資料庫。
- `ADMIN_PASS` 僅設定首次安裝的帳號密碼。既有帳號的密碼在重啟／升級時不自動重設；要修改請使用 Nextcloud 正式密碼管理流程。
- 升級前須確認備份同時涵蓋資料庫、`/data` 的設定／自訂Apps、實際 `/share/nextcloud` 檔案、必要金鑰與版本資訊。不要假設單一DB dump或任意HA備份選項已涵蓋全部；需在隔離儲存實際還原驗證。
- `test/test-upgrade-guard.py` 只驗證真實shell控制流程，外部服務使用stub且路徑改到臨時資料夾；它不是完整映像或HAOS/Supervisor測試。
