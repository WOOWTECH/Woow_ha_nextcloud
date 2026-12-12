import base64
import hashlib
from pathlib import Path
import yaml
BASE = Path(__file__).resolve().parents[1]
config = yaml.safe_load((BASE / 'config.yaml').read_text())
assert config['slug'] == 'woow-nextcloud-office'
assert config['ingress'] is True
assert config['panel_admin'] is False
assert 'amd64' in config['arch']
# Prebuilt GHCR image, amd64 only until an aarch64 image (incl. CODE) is built and verified.
assert config['arch'] == ['amd64']
assert config['image'] == 'ghcr.io/woowtech/woow-ha-nextcloud-office-{arch}'
assert config['backup'] == 'cold'
text = (BASE / 'rootfs/etc/s6-overlay/s6-rc.d/init-nginx-config/run').read_text()
for route in ['/hosting/', '/browser/', '/cool/']:
    assert route in text
assert 'X-Forwarded-For 127.0.0.1' in text
assert "frame-ancestors 'self'" in text
collabora = (BASE / 'rootfs/etc/s6-overlay/s6-rc.d/init-collabora-config/run').read_text()
assert 'storage.wopi.host' in collabora
assert 'coolconfig set ssl.termination true' in collabora
rich = (BASE / 'rootfs/usr/local/bin/woow-richdocuments-config').read_text()
assert 'config:app:set --value "http://127.0.0.1:9980" richdocuments wopi_url' in rich
assert 'richdocuments:activate-config' in rich
# Repository authenticity is an independent gate from successful package install.
dockerfile = (BASE / 'Dockerfile').read_text()
assert '[trusted=yes]' not in dockerfile
assert 'signed-by=/etc/apt/keyrings/collabora.gpg' in dockerfile
assert 'COLLABORA_KEYRING_SHA256' in dockerfile
assert 'sha256sum -c -' in dockerfile
# Nextcloud server archive: pinned SHA256 and signature by the pinned release key.
assert 'ARG NEXTCLOUD_SHA256=' in dockerfile and 'ARG NEXTCLOUD_KEY_FPR=28806A878AE423A28372792ED75899B9A724937A' in dockerfile
assert 'verify-nextcloud.sh /tmp/nextcloud.tar.bz2 /tmp/nextcloud.tar.bz2.asc' in dockerfile
assert dockerfile.index('verify-nextcloud.sh /tmp/nextcloud.tar.bz2') < dockerfile.index('tar -xjf /tmp/nextcloud.tar.bz2')
# PGDG signing key: shipped in build/ (www.postgresql.org answered builds with HTTP 500), never
# downloaded at build time; its pinned SHA256 is checked before it becomes the signed-by keyring.
pg_key = (BASE / 'build/postgresql-ACCC4CF8.asc').read_bytes()
assert f'ARG POSTGRESQL_KEY_SHA256={hashlib.sha256(pg_key).hexdigest()}\n' in dockerfile
assert not [l for l in dockerfile.splitlines() if 'www.postgresql.org' in l and not l.startswith('#')]
pg_steps = ['COPY build/postgresql-ACCC4CF8.asc /tmp/pgdg/\n',
            'printf \'%s  %s\\n\' "${POSTGRESQL_KEY_SHA256}" /tmp/pgdg/postgresql-ACCC4CF8.asc | sha256sum -c -',
            'gpg --dearmor -o /etc/apt/keyrings/postgresql.gpg /tmp/pgdg/postgresql-ACCC4CF8.asc',
            'echo "deb [signed-by=/etc/apt/keyrings/postgresql.gpg] https://apt.postgresql.org/pub/repos/apt trixie-pgdg main"',
            'apt-get install -y --no-install-recommends \\\n      nginx']
assert all(s in dockerfile for s in pg_steps)
assert [dockerfile.index(s) for s in pg_steps] == sorted(dockerfile.index(s) for s in pg_steps)
# The committed key is the PGDG key: V4 fingerprint (RFC 4880 12.2) of its primary key packet.
armor = pg_key.decode().split('-----BEGIN PGP PUBLIC KEY BLOCK-----', 1)[1].split('-----END PGP PUBLIC KEY BLOCK-----', 1)[0]
packets = base64.b64decode(''.join(l for l in armor.split('\n') if l and ': ' not in l and not l.startswith('=')))
assert packets[0] == 0x99  # old-format public-key packet, 2-byte length
pg_primary = packets[3:3 + int.from_bytes(packets[1:3], 'big')]
assert pg_primary[0] == 4
assert hashlib.sha1(b'\x99' + packets[1:3] + pg_primary).hexdigest().upper() == 'B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8'
# App store apps (richdocuments) must live in the persistent custom_apps, not the image's apps/.
init_nc = (BASE / 'rootfs/etc/s6-overlay/s6-rc.d/init-nextcloud-config/run').read_text()
assert 'apps.config.php' in init_nc and "'writable' => true" in init_nc and '/var/www/nextcloud/custom_apps' in init_nc
assert init_nc.index('apps.config.php') < init_nc.index('occ maintenance:install') and init_nc.index('apps.config.php') < init_nc.index('occ upgrade')
# No unconditional re-download on every boot; update only when the enabled check fails.
assert 'occ app:install richdocuments || true' not in rich
assert 'occ app:update richdocuments' in rich and 'app:getpath richdocuments' in rich
# Version ARGs come after the OS package layer so a Nextcloud version bump keeps that cache.
assert dockerfile.index('ARG NEXTCLOUD_VERSION=') > dockerfile.index('apt-get install -y --no-install-recommends \\\n      nginx')
# HA backup/restore does not preserve file modes: every boot re-asserts the secret-bearing config modes.
assert 'chmod 0640' in init_nc and 'chmod 0750 /data/nextcloud/config' in init_nc and 'chmod 0770 "$NEXTCLOUD_DATADIR"' in init_nc
# config.php is written (nextcloud-system-config.php, pipeline #229) before its mode is re-asserted.
assert init_nc.rindex('chmod 0640') > init_nc.index('nextcloud-system-config.php /data/nextcloud/config/config.php')
# s6-linux-init-shutdownd always sleeps the full S6_KILL_GRACETIME after its final SIGTERM, after
# every service (PostgreSQL included) has already stopped: 1 s instead of 3 s (pipeline #250).
# Only the kill grace time is shortened; the services' own stop timeouts stay at their defaults.
assert 'ENV S6_KILL_GRACETIME=1000' in dockerfile
assert 'S6_SERVICES_GRACETIME' not in dockerfile and 'S6_KILL_FINISH_MAXTIME' not in dockerfile
assert dockerfile.index('ENV S6_KILL_GRACETIME=1000') > dockerfile.index('ARG NEXTCLOUD_VERSION=')
