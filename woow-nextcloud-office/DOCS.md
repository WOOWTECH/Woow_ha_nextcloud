# Woow Nextcloud Office Documentation

Public Nextcloud URL remains the sync/WebDAV/mobile URL. Home Assistant sidebar uses an iframe wrapper and preserves the HA headbar.

Collabora is proxied same-origin under the Nextcloud public host:

- `/hosting/*`
- `/browser/*`, except the admin console pages
- `/cool/*`, except the admin websocket `/cool/adminws` and `/cool/getMetrics` (see "Collabora 管理主控台" below)

Backups are cold backups because PostgreSQL, Redis, and Nextcloud data are persisted under `/data` and `/share`.

## 升級保護（未發布）

- `occ upgrade` 失敗時，初始化會立即失敗；不要把容器重新啟動視為修復完成，也不要直接換回舊映像配新資料庫。
- `ADMIN_PASS` 僅設定首次安裝的帳號密碼。既有帳號的密碼在重啟／升級時不自動重設；要修改請使用 Nextcloud 正式密碼管理流程。
- 升級前須確認備份同時涵蓋資料庫、`/data` 的設定／自訂Apps、實際 `/share/nextcloud` 檔案、必要金鑰與版本資訊。不要假設單一DB dump或任意HA備份選項已涵蓋全部；需在隔離儲存實際還原驗證。
- `test/test-upgrade-guard.py` 只驗證真實shell控制流程，外部服務使用stub且路徑改到臨時資料夾；它不是完整映像或HAOS/Supervisor測試。

## Collabora 管理主控台

- 公開網址（port 8000，也是區網的對外埠）不提供 Collabora 管理主控台：`/collabora-admin/`、`/browser/dist/admin/` 與 `/browser/<版本>/admin/` 下的管理頁、管理用 websocket `/cool/adminws` 與 `/cool/getMetrics` 一律回 404，nginx 也不會替任何請求帶入帳密。文件編輯與 Nextcloud「管理設定 → Office」裡的 Collabora 設定頁不受影響。
- `ENABLE_COLLABORA_ADMIN`：開啟時，Collabora 自己的登入接受 `COLLABORA_ADMIN_USER`／`COLLABORA_ADMIN_PASS`；關閉時每次啟動都換成沒人知道的隨機密碼，任何人都無法登入。不論開關，公開網址都不提供管理頁。
- 要使用時，只能從 Home Assistant 主機連進 add-on 內部（Collabora 只監聽 add-on 內的 `127.0.0.1:9980`）。需要能在主機上執行 `docker` 的 SSH（金鑰登入，例如關閉保護模式的 Advanced SSH & Web Terminal add-on），自己的電腦要有 `socat`：
  1. 在主機上查 add-on 的容器名稱：`docker ps --format '{{.Names}}' | grep woow-nextcloud-office`
  2. 在自己的電腦執行（只綁 127.0.0.1）：`socat TCP-LISTEN:9980,bind=127.0.0.1,reuseaddr,fork EXEC:"ssh <使用者>@<主機> docker exec -i <容器名稱> nc -N 127.0.0.1 9980"`
  3. 瀏覽器開 `http://127.0.0.1:9980/browser/dist/admin/admin.html`，用 Collabora 自己的登入。用完關掉 socat。

### Collabora admin console (English)

- Port 8000 (the public URL, also the LAN port) does not serve Collabora's admin console: `/collabora-admin/`, the admin pages under `/browser/dist/admin/` and `/browser/<version>/admin/`, the admin websocket `/cool/adminws` and `/cool/getMetrics` answer 404, and nginx adds no credentials to any request. Document editing and Collabora's settings page in Nextcloud (Administration settings → Office) are not affected.
- `ENABLE_COLLABORA_ADMIN`: on, Collabora's own login accepts `COLLABORA_ADMIN_USER` / `COLLABORA_ADMIN_PASS`; off, it gets a new random password on every start, so nobody can log in. Either way the public URL does not serve the console.
- To use it, reach Collabora inside the add-on from the Home Assistant host (it only listens on `127.0.0.1:9980` inside the add-on). You need SSH to the host that can run `docker` (key login, for example the Advanced SSH & Web Terminal add-on with protection mode off) and `socat` on your computer: find the container name with `docker ps --format '{{.Names}}' | grep woow-nextcloud-office`, run `socat TCP-LISTEN:9980,bind=127.0.0.1,reuseaddr,fork EXEC:"ssh <user>@<host> docker exec -i <container> nc -N 127.0.0.1 9980"` on your computer, open `http://127.0.0.1:9980/browser/dist/admin/admin.html` and sign in with Collabora's own login. Stop socat afterwards.
