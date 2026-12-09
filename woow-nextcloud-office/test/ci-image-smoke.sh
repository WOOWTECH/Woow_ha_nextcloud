#!/bin/bash
# Smoke test of a BUILT add-on image (CI): versions inside the image, then a real /init boot
# with synthetic options in a throwaway container. Usage: ci-image-smoke.sh <image> <expected-nextcloud-version>
set -euo pipefail
IMAGE=$1 EXPECT_NC=$2
run() { docker run --rm --network none --entrypoint bash "$IMAGE" -c "$1"; }
echo "== static checks"
run 'php -v | head -1; php-fpm8.4 -v | head -1; /usr/lib/postgresql/16/bin/postgres --version; nginx -v 2>&1; dpkg-query -W -f="coolwsd \${Version}\n" coolwsd'
got=$(run "php -r 'include \"/var/www/nextcloud/version.php\"; echo \$OC_VersionString;'")
[[ "$got" == "$EXPECT_NC" ]] || { echo "Nextcloud in image is $got, expected $EXPECT_NC" >&2; exit 1; }
run 'test ! -e /var/www/nextcloud/apps/richdocuments' || { echo "richdocuments must not be baked into apps/" >&2; exit 1; }
echo "== boot with /init (synthetic data)"
work=$(mktemp -d); trap 'docker rm -f nc-smoke >/dev/null 2>&1 || true; sudo rm -rf "$work" 2>/dev/null || rm -rf "$work"' EXIT
mkdir -p "$work/data" "$work/share"
# TZ, trusted_domains, trusted_proxies, SMTP_HOST and MAIL_DOMAIN were removed in 0.2.12. Supervisor leaves an
# option the schema no longer declares out of options.json (with a warning); they stay here so the image
# is also shown to start when an options.json still carries them.
cat > "$work/data/options.json" <<JSON
{"TZ":"UTC","NEXTCLOUD_PUBLIC_URL":"https://nextcloud.ci.invalid","HA_PUBLIC_URL":"https://ha.ci.invalid","ADMIN_USER":"ci-admin","ADMIN_PASS":"$(openssl rand -hex 16)","NEXTCLOUD_DATADIR":"/share/nextcloud","DEFAULT_PHONE_REGION":"TW","PHP_MEMORY_LIMIT":"2G","PHP_UPLOAD_LIMIT":"4G","COLLABORA_ADMIN_USER":"ci-code","COLLABORA_ADMIN_PASS":"$(openssl rand -hex 16)","ENABLE_COLLABORA":false,"ENABLE_COLLABORA_ADMIN":false,"trusted_domains":[],"trusted_proxies":[],"SMTP_HOST":"smtp.ci.invalid","MAIL_DOMAIN":"ci.invalid"}
JSON
docker run -d --name nc-smoke --tmpfs /tmp -v "$work/data:/data" -v "$work/share:/share" "$IMAGE" >/dev/null
for i in $(seq 1 120); do
  if docker logs nc-smoke 2>&1 | grep -q -E "legacy-services successfully started|unable to start service"; then break; fi
  sleep 5
done
docker logs nc-smoke 2>&1 | grep -E "^s6-rc: warning|successfully installed|legacy-services" || true
docker logs nc-smoke 2>&1 | grep -q "legacy-services successfully started" || { docker logs nc-smoke 2>&1 | tail -40; echo "boot did not complete" >&2; exit 1; }
status=$(docker exec nc-smoke curl -fsS -H 'Host: localhost' http://127.0.0.1:8000/status.php)
echo "$status"
python3 -c "import json,sys; s=json.loads(sys.argv[1]); assert s['installed'] and not s['maintenance'] and s['versionstring']==sys.argv[2], s" "$status" "$EXPECT_NC"
docker exec nc-smoke test -f /data/nextcloud/config/apps.config.php
modes=$(docker exec nc-smoke stat -c '%a' /data/nextcloud/config /data/nextcloud/config/config.php /share/nextcloud | tr '\n' ' ')
[[ "$modes" == "750 640 770 " ]] || { echo "unexpected modes (config dir, config.php, data dir): $modes" >&2; exit 1; }
# PHP limits come from the options (0.2.12): zz-woow-options.ini overrides the image's defaults for
# both the CLI (occ) and php-fpm.
cli_limits=$(docker exec nc-smoke php -r 'echo ini_get("memory_limit"), "|", ini_get("upload_max_filesize"), "|", ini_get("post_max_size");')
[[ "$cli_limits" == "2G|4G|4G" ]] || { echo "PHP CLI limits are $cli_limits, expected 2G|4G|4G" >&2; exit 1; }
fpm_limits=$(docker exec nc-smoke php-fpm8.4 -i | awk -F' => ' '$1 == "memory_limit" || $1 == "upload_max_filesize" || $1 == "post_max_size" { printf "%s=%s ", $1, $2 }')
[[ "$fpm_limits" == "memory_limit=2G post_max_size=4G upload_max_filesize=4G " ]] || { echo "php-fpm limits are $fpm_limits" >&2; exit 1; }
echo "smoke OK: $IMAGE runs Nextcloud $EXPECT_NC"
