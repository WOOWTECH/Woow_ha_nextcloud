"""Collabora's admin console is not served on port 8000, the public URL (0.2.11).

Up to 0.2.10 the public server block had a /collabora-admin/ route to Collabora's admin page, sent with
the admin login (COLLABORA_ADMIN_USER/PASS) added by nginx, whatever ENABLE_COLLABORA_ADMIN was.

Now nginx adds no credentials to any request, and port 8000 answers 404 for the console:
- /collabora-admin, /browser/dist/admin/ and /browser/<version hash>/admin/admin*.html, except
  adminIntegratorSettings.html (Nextcloud's Office settings embed it with a WOPI token);
- the admin websocket and metrics (/cool/adminws, /cool/getMetrics). Collabora routes /cool/ on the raw
  request URI, splitting path and query alike (/cool/?adminws) after decoding /cool/0x<hex>, so nginx
  checks $request_uri, for every location (/cool/adminws/../../hosting/x is routed to /hosting/ by nginx).
Editing (/cool/ websockets, /browser/ files, /hosting/discovery, /hosting/capabilities) is proxied as
before. ENABLE_COLLABORA_ADMIN decides whether Collabora's own login works: off sets a random password
on every start; the console stays enabled because the settings page above needs its admin-bundle.js.

The real scripts run with stubbed commands in a temp directory. No nginx binary is needed: the rendered
configuration is parsed and requests are matched with nginx's location rules (exact, longest prefix,
^~, regexes in order, nested locations); the CI image tests run the same paths against the real nginx.
"""
import base64
import os
import re
import subprocess
import tempfile
import unittest
import urllib.parse
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
RC = BASE / 'rootfs/etc/s6-overlay/s6-rc.d'
ADMIN_USER = 'synthetic-admin'
ADMIN_PASS = 'synthetic-pass-7f3a'
COOLWSD = 'http://127.0.0.1:9980'
HASH = '0123456789abcdef'


def run_script(script, env_lines, stubs, prefixes, dirs=()):
    """Run a run script with its absolute paths moved under a temp root and commands stubbed.

    Returns (result, calls, files): files maps each file the script wrote under the root to its text."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bindir = root / 'bin'
        bindir.mkdir()
        for d in dirs:
            (root / d).mkdir(parents=True)
        for name, body in stubs.items():
            p = bindir / name
            p.write_text(f'#!/bin/sh\n{body}\nexit 0\n')
            p.chmod(0o700)
        envdir = root / 'run/woow-office'
        envdir.mkdir(parents=True)
        (envdir / 'env').write_text('\n'.join(env_lines + ['']))
        text = script.read_text()
        for prefix in prefixes:
            text = text.replace(prefix, str(root) + prefix)
        text = text.replace('#!/command/with-contenv bash', '#!/bin/bash')
        (root / 'script.sh').write_text(text)
        log = root / 'calls'
        env = dict(os.environ, PATH=f'{bindir}:/usr/bin:/bin', CALL_LOG=str(log))
        result = subprocess.run(['/bin/bash', str(root / 'script.sh')], env=env,
                                capture_output=True, text=True, timeout=20)
        calls = log.read_text().splitlines() if log.exists() else []
        own = {root / 'script.sh', log, envdir / 'env'}
        files = {str(p.relative_to(root)): p.read_text() for p in root.rglob('*')
                 if p.is_file() and p.parent != bindir and p not in own}
        return result, calls, files


def env_for(proto, admin):
    lines = [f"PUBLIC_URL='{proto}://cloud.example.invalid'", "PUBLIC_HOST='cloud.example.invalid'",
             f"PUBLIC_PROTO='{proto}'", "HA_PUBLIC_URL='https://ha.example.invalid'", "ENABLE_COLLABORA='true'",
             f"COLLABORA_ADMIN_USER='{ADMIN_USER}'", f"COLLABORA_ADMIN_PASS='{ADMIN_PASS}'"]
    if admin is not None:
        lines.append(f"ENABLE_COLLABORA_ADMIN='{admin}'")
    return lines


# --- a small nginx configuration reader -----------------------------------------------------------

def tokens(text):
    """nginx tokens as (value, quoted); comments dropped, quotes removed."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
        elif c == '#':
            j = text.find('\n', i)
            i = n if j < 0 else j + 1
        elif c in '{};':
            out.append((c, False))
            i += 1
        elif c in '"\'':
            j = i + 1
            while text[j] != c:
                j += 2 if text[j] == '\\' else 1
            out.append((text[i + 1:j], True))
            i = j + 1
        else:
            j = i
            while j < n and not text[j].isspace() and text[j] not in '{};"\'':
                j += 1
            out.append((text[i:j], False))
            i = j
    return out


def parse(text):
    """Directives as [name, args, children]; children is None for a simple directive."""
    top, stack, args = [], [], []
    stack.append(top)
    for value, quoted in tokens(text):
        if not quoted and value == ';':
            stack[-1].append([args[0], args[1:], None])
            args = []
        elif not quoted and value == '{':
            node = [args[0], args[1:], []]
            stack[-1].append(node)
            stack.append(node[2])
            args = []
        elif not quoted and value == '}':
            stack.pop()
        else:
            args.append(value)
    return top


def server(text):
    servers = [d for d in parse(text) if d[0] == 'server']
    assert len(servers) == 1, servers
    return servers[0][2]


def locations(block):
    out = []
    for name, args, children in block:
        if name == 'location':
            mod, arg = (args[0], args[1]) if len(args) == 2 else ('', args[0])
            out.append((mod, arg, children))
    return out


def find(block, uri):
    """(location, final) as ngx_http_core_find_location: final when an exact or regex location decided."""
    locs = locations(block)
    for loc in locs:
        if loc[0] == '=' and loc[1] == uri:
            return loc, True
    prefixes = [loc for loc in locs if loc[0] in ('', '^~') and uri.startswith(loc[1])]
    best = max(prefixes, key=lambda loc: len(loc[1])) if prefixes else None
    chosen = best
    if best is not None and locations(best[2]):
        nested, final = find(best[2], uri)
        if final:
            return nested, True
        chosen = nested or best
    if best is None or best[0] != '^~':
        for loc in locs:
            if loc[0] in ('~', '~*') and re.search(loc[1], uri, re.I if loc[0] == '~*' else 0):
                nested, _ = find(loc[2], uri) if locations(loc[2]) else (None, False)
                return nested or loc, True
    return chosen, False


def nginx_uri(raw):
    """$uri for a raw request URI: no query, percent-decoded, merged slashes, no dot segments."""
    path = urllib.parse.unquote(raw.split('?', 1)[0])
    out = []
    for seg in re.sub('/+', '/', path).split('/')[1:]:
        if seg == '..':
            if out:
                out.pop()
        elif seg != '.':
            out.append(seg)
    return '/' + '/'.join(out)


def route(block, raw):
    """What the server does with a request: ('return', code), ('proxy', upstream), ('fastcgi', ...), ..."""
    for name, args, children in block:  # server-level rewrite phase: `if ($request_uri ~* "...")`
        if name == 'if':
            var, op, regex = args[0].lstrip('('), args[1], args[2]
            assert var == '$request_uri' and op in ('~', '~*') and args[3:] == [')'], args
            if re.search(regex, raw, re.I if op == '~*' else 0):
                return action(children)
    loc, _ = find(block, nginx_uri(raw))
    assert loc is not None, raw
    return action(loc[2])


def action(directives):
    for name, args, _ in directives:
        if name == 'return':
            return ('return', args[0])
        if name in ('proxy_pass', 'fastcgi_pass'):
            return (name.split('_')[0], args[0])
        if name == 'rewrite':
            return ('rewrite', args[1])
    return ('static', None)


# --- the paths ------------------------------------------------------------------------------------

ADMIN_PATHS = [
    '/collabora-admin', '/collabora-admin/', '/collabora-admin/admin.html',
    '/browser/dist/admin/', '/browser/dist/admin/admin.html', '/browser/dist/admin/adminSettings.html',
    '/browser/dist/admin/adminIntegratorSettings.html', '/browser/dist/admin/css/admin.css',
    '/browser/dist//admin/admin.html', '/browser/x/../dist/admin/admin.html', '/browser/dist/%61dmin/admin.html',
] + [f'/browser/{HASH}/admin/{page}.html' for page in (
    'admin', 'adminSettings', 'adminHistory', 'adminAnalytics', 'adminLog', 'adminClusterOverview',
    'adminClusterOverviewAbout', 'ADMIN')] + [
    '/browser/Dist/admin/admin.html', f'/browser/{HASH}/admin%2Fadmin.html',
    '/cool/adminws', '/cool/adminws/', '/cool//adminws', '/cool/?adminws', '/cool/??/adminws',
    '/cool/getMetrics', '/cool/getmetrics', '/cool/?getMetrics',
    '/cool/0x61646d696e7773', '/cool/0x61646D696E7773', '/cool/0x6765744d657472696373',
    '/cool/0x2f61646d696e7773', '/cool/0x3F61646d696e7773', '/cool/0x/adminws', '/cool/0x2f/?adminws',
    '/cool/adminws/../../hosting/discovery', '/cool/adminws/../../browser/dist/cool.html',
]

EDITING_PATHS = [
    '/hosting/discovery', '/hosting/capabilities', '/hosting/wopiAccessCheck',
    f'/browser/{HASH}/cool.html?WOPISrc=https%3A%2F%2Fcloud.example.invalid%2Findex.php%2Fapps%2Frichdocuments%2Fwopi%2Ffiles%2F12_oc',
    f'/browser/{HASH}/bundle.js', f'/browser/{HASH}/admin-bundle.js', f'/browser/{HASH}/l10n/localizations.json',
    f'/browser/{HASH}/admin/adminIntegratorSettings.html', f'/browser/{HASH}/admin/css/admin.css',
    f'/browser/{HASH}/admin/css/adminIntegratorSettings.css', f'/browser/{HASH}/admin/images/Compact.svg',
    '/cool/https%3A%2F%2Fcloud.example.invalid%2Findex.php%2Fapps%2Frichdocuments%2Fwopi%2Ffiles%2F12_oc/ws'
    '?WOPISrc=https%3A%2F%2Fcloud.example.invalid%2Findex.php%2Fapps%2Frichdocuments%2Fwopi%2Ffiles%2F12_oc&compat=/ws',
    '/cool/0x68747470733a2f2f636c6f75642e6578616d706c652e696e76616c6964/ws?WOPISrc=x&compat=/ws',
    '/cool/clipboard?WOPISrc=x&ServerId=1&ViewId=0&Tag=t', '/cool/media?WOPISrc=x&Tag=t',
]


class PublicPort(unittest.TestCase):
    def render(self, proto, admin):
        result, calls, files = run_script(RC / 'init-nginx-config/run', env_for(proto, admin),
                                          {'nginx': 'printf "nginx:%s\\n" "$*" >> "$CALL_LOG"'},
                                          ['/run/woow-office', '/run/nginx', '/etc/nginx', '/var/lib/nginx'])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ['nginx:-t'])
        return files

    def configs(self):
        """(label, files) for http and https public URLs, ENABLE_COLLABORA_ADMIN on, off and unset."""
        return [(f'{proto} ENABLE_COLLABORA_ADMIN={admin}', self.render(proto, admin))
                for proto in ('https', 'http') for admin in ('true', 'false', None)]

    def test_no_credentials_are_added_to_any_request(self):
        b64 = base64.b64encode(f'{ADMIN_USER}:{ADMIN_PASS}'.encode()).decode()
        for label, files in self.configs():
            with self.subTest(label):
                self.assertEqual(sorted(files), ['etc/nginx/conf.d/nextcloud-office.conf', 'etc/nginx/nginx.conf'])
                for name, text in files.items():
                    self.assertNotIn('authorization', text.lower(), name)
                    for secret in (ADMIN_USER, ADMIN_PASS, b64):
                        self.assertNotIn(secret, text, name)

    def test_the_script_does_not_read_the_admin_credentials(self):
        text = (RC / 'init-nginx-config/run').read_text()
        for word in ('COLLABORA_ADMIN_USER', 'COLLABORA_ADMIN_PASS', 'Authorization', 'base64'):
            self.assertNotIn(word, text)

    def test_admin_console_answers_404(self):
        for label, files in self.configs():
            block = server(files['etc/nginx/conf.d/nextcloud-office.conf'])
            for path in ADMIN_PATHS:
                self.assertEqual(route(block, path), ('return', '404'), f'{label}: {path}')

    def test_editing_is_still_proxied_to_collabora(self):
        for label, files in self.configs():
            block = server(files['etc/nginx/conf.d/nextcloud-office.conf'])
            for path in EDITING_PATHS:
                self.assertEqual(route(block, path), ('proxy', COOLWSD), f'{label}: {path}')

    def test_nextcloud_is_unchanged(self):
        for label, files in self.configs():
            block = server(files['etc/nginx/conf.d/nextcloud-office.conf'])
            for path in ['/status.php', '/index.php/apps/files/', '/remote.php/dav/files/admin/', '/ocs/v2.php/cloud/user']:
                self.assertEqual(route(block, path), ('fastcgi', 'unix:/run/php/php8.4-fpm.sock'), f'{label}: {path}')
            for path in ['/apps/files/', '/login', '/apps/richdocuments/index']:
                self.assertEqual(route(block, path), ('rewrite', '/index.php$request_uri'), f'{label}: {path}')
            self.assertEqual(route(block, '/healthz'), ('return', '200'), label)
            self.assertEqual(route(block, '/config/config.php'), ('return', '404'), label)

    def test_matcher_follows_nginx_rules(self):
        # The matcher itself: ^~ stops regexes, nested regexes inside ^~ are used, longest prefix wins.
        block = server('server { location ^~ /a/ { location ~ x { return 1; } proxy_pass p; } '
                       'location ~ y { return 2; } location /b/ { return 3; } location ~ /b/z { return 4; } '
                       'location = /c { return 5; } location ^~ /a/long/ { return 6; } }')
        self.assertEqual(route(block, '/a/y'), ('proxy', 'p'))
        self.assertEqual(route(block, '/a/x'), ('return', '1'))
        self.assertEqual(route(block, '/a/long/x'), ('return', '6'))
        self.assertEqual(route(block, '/b/q'), ('return', '3'))
        self.assertEqual(route(block, '/b/z'), ('return', '4'))
        self.assertEqual(route(block, '/b/y'), ('return', '2'))
        self.assertEqual(route(block, '/c'), ('return', '5'))
        self.assertEqual(nginx_uri('/a//b/./c/../d%2Fe?x=/y'), '/a/b/d/e')


class IngressPort(unittest.TestCase):
    def test_ingress_serves_no_admin_console_and_adds_no_credentials(self):
        result, calls, files = run_script(RC / 'init-nextcloud-ingress/run', env_for('https', 'true'),
                                          {'nginx': 'printf "nginx:%s\\n" "$*" >> "$CALL_LOG"'},
                                          ['/run/woow-office', '/etc/nginx'], dirs=['etc/nginx/conf.d'])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ['nginx:-t'])
        text = files['etc/nginx/conf.d/nextcloud-office-ingress.conf']
        self.assertNotIn('authorization', text.lower())
        self.assertNotIn(':9980', text)
        self.assertNotIn(ADMIN_PASS, text)
        block = server(text)
        self.assertIn(['allow', ['172.30.32.2'], None], block)
        self.assertIn(['deny', ['all'], None], block)


class CollaboraLogin(unittest.TestCase):
    def coolconfig(self, admin):
        result, calls, _ = run_script(RC / 'init-collabora-config/run', env_for('https', admin),
                                      {'coolconfig': 'printf "coolconfig %s\\n" "$*" >> "$CALL_LOG"', 'systemctl': ':'},
                                      ['/run'])
        self.assertEqual(result.returncode, 0, result.stderr)
        return [c for c in calls if 'admin_console' in c]

    def password(self, calls):
        values = [c.split(' ', 3)[3] for c in calls if c.startswith('coolconfig set admin_console.password ')]
        self.assertEqual(len(values), 1, calls)
        return values[0]

    def test_on_uses_the_configured_password(self):
        calls = self.coolconfig('true')
        self.assertIn(f'coolconfig set admin_console.username {ADMIN_USER}', calls)
        self.assertEqual(self.password(calls), ADMIN_PASS)

    def test_off_or_unset_sets_a_new_random_password(self):
        for admin in ('false', None, 'yes'):
            first, second = self.password(self.coolconfig(admin)), self.password(self.coolconfig(admin))
            self.assertRegex(first, r'^[0-9a-f]{64}$')
            self.assertNotEqual(first, second)
            self.assertNotEqual(first, ADMIN_PASS)

    def test_the_console_stays_enabled_for_nextclouds_settings_page(self):
        for admin in ('true', 'false'):
            calls = self.coolconfig(admin)
            self.assertFalse([c for c in calls if c.startswith('coolconfig set admin_console.enable ')], calls)
            self.assertIn('coolconfig set admin_console.enable_pam false', calls)


if __name__ == '__main__':
    unittest.main()
