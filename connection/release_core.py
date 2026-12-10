"""GitHub-backed release SOP. No persistent workflow state or credential storage."""
import base64
import json
import os
import re
import secrets
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

class ReleaseError(Exception):
    pass


def validate_settings(settings):
    if not isinstance(settings, dict) or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', settings.get('repository', '')):
        raise ReleaseError('Local settings must specify a repository in owner/name form.')
    models, fields = settings.get('models'), settings.get('fields')
    if not isinstance(models, dict) or not models or not isinstance(fields, dict) or not fields:
        raise ReleaseError('Local settings must include model file paths and component field mappings.')
    for model, path in models.items():
        if not re.fullmatch(r'[A-Z0-9][A-Z0-9_-]{0,19}', model) or not isinstance(path, str) or not re.fullmatch(r'[A-Za-z0-9_./-]+\.inc', path) or path.startswith('/') or '..' in path.split('/'):
            raise ReleaseError('Invalid model or .inc path in local settings.')
    if len({normal(name) for name in fields}) != len(fields) or len(set(fields.values())) != len(fields):
        raise ReleaseError('Duplicate component or variable in local settings.')
    for name, key in fields.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9_-]+', key):
            raise ReleaseError('Invalid component mapping in local settings.')
    return settings


class GitHubError(ReleaseError):
    def __init__(self, status, message):
        self.status = status
        super().__init__(f'GitHub HTTP {status}: {message}')


class GitHub:
    def __init__(self, repository, read_only=False):
        self._token = None
        self.read_only = read_only
        self.repository = repository

    def request(self, method, path, payload=None):
        if self.read_only and method != 'GET':
            raise ReleaseError('This helper is running in read-only verification mode.')
        if not path.startswith(('/repos/' + self.repository + '/',)) and path not in ('/user', '/repos/' + self.repository):
            raise ReleaseError('Repository is outside this connection scope.')
        if not self._token:
            env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='Never')
            try:
                result = subprocess.run(['git', 'credential', 'fill'],
                    input='protocol=https\nhost=github.com\n\n', capture_output=True,
                    text=True, env=env, timeout=30)
            except (OSError, subprocess.TimeoutExpired):
                raise ReleaseError('Git is unavailable or its credential helper timed out.') from None
            credential = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
            if result.returncode or not credential.get('password'):
                raise ReleaseError('No saved GitHub login found. Sign in to Git using your normal Git client, then reconnect.')
            self._token = credential['password']
        req = urllib.request.Request('https://api.github.com' + path, method=method,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={'Authorization': 'Bearer ' + self._token, 'Accept': 'application/vnd.github+json',
                     'Content-Type': 'application/json', 'User-Agent': 'Release-Assistant'})
        try:
            with urllib.request.urlopen(req, timeout=60) as response:
                data = response.read()
                return json.loads(data) if data else None
        except urllib.error.HTTPError as error:
            if error.code == 401:
                self._token = None
            try:
                message = json.loads(error.read()).get('message', 'Request failed')
            except (ValueError, UnicodeError):
                message = 'Request failed'
            raise GitHubError(error.code, message) from None
        except urllib.error.URLError:
            raise ReleaseError('Cannot reach GitHub. Check your network, then refresh before retrying.') from None


def normal(value):
    return ' '.join(value.replace('\u00a0', ' ').strip().lower().split())


def parse_table(text, model=None, version=None, settings=None):
    settings = validate_settings(settings)
    models, fields = settings['models'], settings['fields']
    if not isinstance(text, str) or not text.strip() or len(text) > 60000:
        raise ReleaseError('Paste one vehicle version table, including its headers (maximum 60 KB).')
    lines = [line for line in text.lstrip('\ufeff').splitlines() if line.strip()]
    markdown = any(line.lstrip().startswith('|') for line in lines)
    cells = [[c.strip() for c in (line.strip().strip('|').split('|') if markdown else line.split('\t'))] for line in lines]
    headers = [i for i, row in enumerate(cells) if 'function' in [normal(c) for c in row]]
    if len(headers) != 1:
        raise ReleaseError('Include exactly one header row with Function and Target Version.')
    header = [normal(c) for c in cells[headers[0]]]
    if any(header.count(key) != 1 for key in ('function', 'target version')):
        raise ReleaseError('Function and Target Version must each appear once.')
    title = ' '.join(c for row in cells[:headers[0]] for c in row)
    detected = set(re.findall(r'\b(?:' + '|'.join(re.escape(m) for m in models) + r')\b', title.upper()))
    if len(detected) > 1 or (title and not detected):
        raise ReleaseError('Paste one configured vehicle model: ' + ', '.join(models))
    if detected:
        found = detected.pop()
        if model and model != found:
            raise ReleaseError('The table model differs from the selected vehicle model.')
        model = found
    model = model or next(iter(models))
    if model not in models:
        raise ReleaseError('Unsupported vehicle model.')
    names = {normal(n): (n, key) for n, key in fields.items()}
    rows, seen, production, supplied_engineering = [], set(), '', ''
    for row in cells[headers[0] + 1:]:
        if all(not c or re.fullmatch(r':?-+:?', c) for c in row):
            continue
        try:
            name, target = row[header.index('function')], row[header.index('target version')]
        except IndexError:
            raise ReleaseError('A table row is missing its Target Version column.') from None
        key = normal(name)
        if not key or key in seen:
            raise ReleaseError('Missing or duplicate Function: ' + name)
        seen.add(key)
        if key == normal(settings.get('releaseFunction', 'Production version')):
            if re.fullmatch(r'v?\d+\.\d+\.\d+', target):
                production = target.lstrip('v')
            elif re.fullmatch(r'v?\d+\.\d+\.E\d+', target):
                supplied_engineering = 'v' + target.lstrip('v') + '-' + model
            else:
                raise ReleaseError('The release target row must contain a production or engineering version.')
            continue
        if not target:
            # Empty or unimplemented optional rows never clear .inc assignments.
            if key in names:
                name, variable = names[key]
                rows.append({'name': name, 'key': variable, 'target': ''})
            continue
        if key not in names:
            raise ReleaseError('Unknown component with a nonempty target: ' + name)
        if re.search(r'[\x00-\x1f"\\$`]', target) or len(target) > 200:
            raise ReleaseError('Unsupported target version for ' + name)
        name, variable = names[key]
        rows.append({'name': name, 'key': variable, 'target': target})
    version = version or production
    if not version or not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ReleaseError('Enter the target production version, for example 0.8.2.')
    if production and production != version:
        raise ReleaseError('The table production target differs from the selected production version.')
    if not rows:
        raise ReleaseError('No component rows were found.')
    return model, version, rows, supplied_engineering


def assignments(content):
    result = {}
    for match in re.finditer(rb'(?m)^([A-Za-z0-9_-]+)[ \t]*=[ \t]*"([^"\r\n]*)"', content):
        key = match[1].decode()
        if key in result:
            raise ReleaseError('Duplicate .inc assignment: ' + key)
        result[key] = match[2].decode('utf-8')
    return result


def compare_targets(content, rows):
    values, compared = assignments(content), []
    for row in rows:
        key, target = row['key'], row['target']
        if key not in values:
            if target:
                raise ReleaseError(f'{row["name"]} has no version assignment in this .inc file.')
            continue
        current = values[key]
        compared.append(dict(row, current=current, target=target or current,
                             changed=bool(target) and target != current, keep=not target))
    return compared


def patch_versions(content, compared):
    updated = content
    for row in compared:
        if not row['changed']:
            continue
        pattern = rb'(?m)^(' + re.escape(row['key'].encode()) + rb'[ \t]*=[ \t]*")([^"\r\n]*)(")'
        matches = list(re.finditer(pattern, updated))
        if len(matches) != 1 or matches[0][2].decode() != row['current']:
            raise ReleaseError('The .inc baseline changed. Refresh and review again.')
        match = matches[0]
        updated = updated[:match.start(2)] + row['target'].encode() + updated[match.end(2):]
    return updated


def next_engineering(tags, model, version):
    prefix = 'v' + '.'.join(version.split('.')[:2]) + '.E'
    pattern = re.compile(re.escape(prefix) + r'(\d+)-' + re.escape(model) + r'$')
    indices = [int(m[1]) for tag in tags if (m := pattern.fullmatch(tag))]
    return prefix + str(max(indices, default=-1) + 1) + '-' + model


class ReleaseService:
    def __init__(self, github=None, settings=None):
        self.settings = validate_settings(settings)
        self.repository = self.settings['repository']
        self.github = github or GitHub(self.repository)
        self.reviews = {}

    def api(self, method, path='', payload=None):
        return self.github.request(method, '/repos/' + self.repository + path, payload)

    def optional(self, path):
        try:
            return self.api('GET', path)
        except GitHubError as error:
            if error.status == 404:
                return None
            raise

    def pages(self, path):
        output = []
        for page in range(1, 101):
            batch = self.api('GET', path + ('&' if '?' in path else '?') + f'per_page=100&page={page}')
            output.extend(batch)
            if len(batch) < 100:
                return output
        raise ReleaseError('Repository listing exceeded the pagination limit.')

    def login(self):
        user = self.github.request('GET', '/user')
        repo = self.api('GET')
        return {'login': user['login'], 'repository': self.repository, 'models': list(self.settings['models']),
                'releaseFunction': self.settings.get('releaseFunction', 'Production version'),
                'readOnlyMode': bool(getattr(self.github, 'read_only', False)),
                'canWrite': bool(repo.get('permissions', {}).get('push')) and not getattr(self.github, 'read_only', False)}

    def tag_commit(self, tag):
        item = self.optional('/git/ref/tags/' + urllib.parse.quote(tag, safe=''))
        if not item:
            return None
        obj = item['object']
        for _ in range(5):
            if obj['type'] == 'commit':
                return obj['sha']
            if obj['type'] != 'tag':
                break
            obj = self.api('GET', '/git/tags/' + obj['sha'])['object']
        raise ReleaseError('Unsupported tag target: ' + tag)

    @staticmethod
    def owns_release(release, branch):
        if release.get('target_commitish') == branch:
            return True
        match = re.search(r'<!-- release-assistant (\{[^\n]*\}) -->', release.get('body') or '')
        try:
            return bool(match and json.loads(match[1]).get('branch') == branch)
        except ValueError:
            return False

    def context(self, model, version):
        if model not in self.settings['models'] or not re.fullmatch(r'\d+\.\d+\.\d+', version or ''):
            raise ReleaseError('Select a vehicle model and a production version such as 0.8.2.')
        branch, final = f'Release-v{version}-{model}', f'v{version}-{model}'
        ref = self.optional('/git/ref/heads/' + branch)
        default = self.api('GET')['default_branch']
        source = branch if ref else default
        head = ref['object']['sha'] if ref else self.api('GET', '/git/ref/heads/' + default)['object']['sha']
        path = self.settings['models'][model]
        item = self.api('GET', '/contents/' + path + '?ref=' + head)
        content = base64.b64decode(item['content'])
        if len(content) > 128000:
            raise ReleaseError('The .inc file is too large.')
        series = 'v' + '.'.join(version.split('.')[:2])
        refs = self.api('GET', '/git/matching-refs/tags/' + series)
        tag_names = [r['ref'].removeprefix('refs/tags/') for r in refs]
        releases = self.pages('/releases')
        tag_names.extend(r['tag_name'] for r in releases)
        engineering_pattern = re.compile(re.escape(series) + r'\.E\d+-' + re.escape(model) + '$')
        cycle = [r for r in releases if engineering_pattern.fullmatch(r['tag_name'])
                 and not r.get('draft') and r.get('prerelease') and self.owns_release(r, branch)]
        cycle.sort(key=lambda r: int(re.search(r'\.E(\d+)-', r['tag_name'])[1]))
        production = next((r for r in releases if r['tag_name'] == final and not r.get('draft')), None)
        prs = self.pages('/pulls?state=all&head=' + urllib.parse.quote(self.repository.split('/')[0] + ':' + branch) + '&base=' + default)
        public = {'model': model, 'version': version, 'branch': branch, 'branchExists': bool(ref),
                  'source': source, 'head': head, 'path': path, 'blob': item['sha'],
                  'nextTag': next_engineering(tag_names, model, version), 'finalTag': final,
                  'engineering': [{'tag': r['tag_name'], 'url': r['html_url'], 'assets': len(r.get('assets', []))} for r in cycle],
                  'production': {'tag': production['tag_name'], 'url': production['html_url'], 'prerelease': production['prerelease']} if production else None,
                  'pr': {'url': prs[0]['html_url'], 'merged': bool(prs[0].get('merged_at')), 'state': prs[0]['state']} if prs else None,
                  'actionsUrl': f'https://github.com/{self.repository}/actions'}
        return public, {'content': content, 'cycle': cycle, 'default': default}

    def remember(self, kind, public, private):
        self.reviews = {k: v for k, v in self.reviews.items() if time.monotonic() - v['created'] < 1800}
        key = secrets.token_urlsafe(24)
        self.reviews[key] = {'kind': kind, 'created': time.monotonic(), 'public': public, 'private': private}
        return dict(public, reviewId=key)

    def review(self, key, kind):
        review = self.reviews.get(key)
        if not review or review['kind'] != kind or time.monotonic() - review['created'] >= 1800:
            raise ReleaseError('This review expired. Read GitHub and review again.')
        return review

    def preview(self, table, model=None, version=None):
        model, version, rows, _ = parse_table(table, model, version, self.settings)
        public, private = self.context(model, version)
        if public['production']:
            raise ReleaseError('This production release already exists. Use Refresh progress to open its PR.')
        compared = compare_targets(private['content'], rows)
        updated = patch_versions(private['content'], compared)
        public.update({'rows': compared, 'changes': sum(r['changed'] for r in compared)})
        return self.remember('engineering', public, dict(private, updated=updated))

    def check_baseline(self, public):
        ref = self.optional('/git/ref/heads/' + public['branch'])
        if public['branchExists']:
            if not ref or ref['object']['sha'] != public['head']:
                raise ReleaseError('The release branch changed. Refresh and review again.')
        else:
            if ref:
                raise ReleaseError('The release branch was created elsewhere. Refresh and review again.')
            if self.api('GET', '/git/ref/heads/' + public['source'])['object']['sha'] != public['head']:
                raise ReleaseError('The source branch changed. Refresh and review again.')

    def publish_engineering(self, review_id, confirmed_tag, allow_unchanged=False):
        review = self.review(review_id, 'engineering')
        public, private = review['public'], review['private']
        if confirmed_tag != public['nextTag']:
            raise ReleaseError('The confirmed tag does not match the reviewed tag.')
        if not public['changes'] and allow_unchanged is not True:
            raise ReleaseError('Confirm publication without version changes before continuing.')
        self.check_baseline(public)
        latest, _ = self.context(public['model'], public['version'])
        if latest['nextTag'] != public['nextTag'] or latest['production']:
            raise ReleaseError('Release tags changed. Refresh and review the new version number.')
        head = public['head']
        if public['changes']:
            original_commit = self.api('GET', '/git/commits/' + head)
            blob = self.api('POST', '/git/blobs', {'content': base64.b64encode(private['updated']).decode(), 'encoding': 'base64'})
            tree = self.api('POST', '/git/trees', {'base_tree': original_commit['tree']['sha'],
                'tree': [{'path': public['path'], 'mode': '100644', 'type': 'blob', 'sha': blob['sha']}]})
            commit = self.api('POST', '/git/commits', {'message': f'Prepare {public["model"]} {public["nextTag"]}',
                'tree': tree['sha'], 'parents': [head]})
            head = commit['sha']
            if public['branchExists']:
                self.api('PATCH', '/git/refs/heads/' + public['branch'], {'sha': head, 'force': False})
        if not public['branchExists']:
            self.api('POST', '/git/refs', {'ref': 'refs/heads/' + public['branch'], 'sha': head})
        if self.api('GET', '/git/ref/heads/' + public['branch'])['object']['sha'] != head:
            raise ReleaseError('The branch moved before publication. Refresh before retrying.')
        if self.tag_commit(public['nextTag']):
            raise ReleaseError('The reviewed engineering tag now exists. Refresh before retrying.')
        metadata = json.dumps({'branch': public['branch'], 'model': public['model'], 'version': public['version'], 'commit': head}, separators=(',', ':'))
        changes = '\n'.join(f'- {r["name"]}: `{r["current"]}` → `{r["target"]}`' for r in public['rows'] if r['changed'])
        body = f'Engineering release for {public["finalTag"]}.\n\n{changes or "No version changes."}\n\nSource branch: `{public["branch"]}`\n\nVehicle validation is pending.\n\n<!-- release-assistant {metadata} -->'
        release = self.api('POST', '/releases', {'tag_name': public['nextTag'], 'name': public['nextTag'],
            'target_commitish': head, 'body': body, 'prerelease': True, 'draft': False, 'make_latest': 'false'})
        if self.tag_commit(public['nextTag']) != head:
            raise ReleaseError('Published tag verification failed. Inspect GitHub before proceeding.')
        self.reviews.pop(review_id, None)
        return {'tag': release['tag_name'], 'url': release['html_url'], 'head': head, 'branch': public['branch'],
                'actionsUrl': f'https://github.com/{self.repository}/actions?query=' + urllib.parse.quote('branch:' + public['nextTag'])}

    def preview_final(self, model, version):
        public, private = self.context(model, version)
        if not public['branchExists']:
            raise ReleaseError('The release branch does not exist.')
        if public['production']:
            raise ReleaseError('Production already exists. Refresh progress and open its PR.')
        if not private['cycle']:
            raise ReleaseError('No engineering releases can be attributed to this branch. Publish and validate an engineering release first.')
        accepted = private['cycle'][-1]['tag_name']
        if self.tag_commit(accepted) != public['head']:
            raise ReleaseError('The branch differs from the latest engineering release. Publish and validate its current commit first.')
        cleanup = []
        for release in private['cycle']:
            if release.get('immutable'):
                raise ReleaseError('An engineering release is immutable and cannot be cleaned up.')
            sha = self.tag_commit(release['tag_name'])
            if not sha:
                raise ReleaseError('An engineering release is missing its tag. Resolve it in GitHub before proceeding.')
            cleanup.append({'id': release['id'], 'tag': release['tag_name'], 'sha': sha,
                            'updated': release.get('updated_at'), 'assets': len(release.get('assets', []))})
        if self.tag_commit(public['finalTag']):
            raise ReleaseError('The production tag already exists without a matching release. Inspect GitHub before proceeding.')
        public.update({'acceptedTag': accepted, 'cleanup': [{'tag': c['tag'], 'assets': c['assets']} for c in cleanup]})
        return self.remember('final', public, dict(private, cleanup=cleanup, started=False, done=[]))

    def publish_final(self, review_id, accepted_tag, vehicle_validated, confirm_cleanup):
        review = self.review(review_id, 'final')
        public, private = review['public'], review['private']
        if accepted_tag != public['acceptedTag'] or vehicle_validated is not True or confirm_cleanup is not True:
            raise ReleaseError('Confirm vehicle validation and the exact cleanup list.')
        self.check_baseline(public)
        if not private['started']:
            fresh, fresh_private = self.context(public['model'], public['version'])
            if {r['id'] for r in fresh_private['cycle']} != {c['id'] for c in private['cleanup']}:
                raise ReleaseError('Engineering releases changed. Review the cleanup list again.')
            if fresh['production'] or self.tag_commit(public['acceptedTag']) != public['head']:
                raise ReleaseError('Release state changed. Review again before publishing.')
        # Validate every remaining item before deleting anything. Partial retries retain this review in memory.
        for item in private['cleanup']:
            current = self.optional('/releases/' + str(item['id']))
            sha = self.tag_commit(item['tag'])
            if current and (current['tag_name'] != item['tag'] or not current['prerelease'] or current.get('updated_at') != item['updated']):
                raise ReleaseError('An engineering release or its assets changed. Review again.')
            if sha and sha != item['sha']:
                raise ReleaseError('An engineering tag moved. Stop and inspect GitHub.')
        private['started'] = True
        for item in private['cleanup']:
            if self.optional('/releases/' + str(item['id'])):
                self.api('DELETE', '/releases/' + str(item['id']))
            if self.tag_commit(item['tag']):
                self.api('DELETE', '/git/refs/tags/' + item['tag'])
            private['done'].append(item['tag'])
        existing_sha = self.tag_commit(public['finalTag'])
        if existing_sha and existing_sha != public['head']:
            raise ReleaseError('The production tag points to another commit. Stop and inspect GitHub.')
        release = self.optional('/releases/tags/' + public['finalTag'])
        if release and (release['prerelease'] or self.tag_commit(public['finalTag']) != public['head']):
            raise ReleaseError('Unexpected production release. Stop and inspect GitHub.')
        if not release:
            release = self.api('POST', '/releases', {'tag_name': public['finalTag'], 'name': public['finalTag'],
                'target_commitish': public['head'], 'prerelease': False, 'draft': False,
                'body': f'Production release from `{public["branch"]}`, validated as `{public["acceptedTag"]}`.\n\nCommit: `{public["head"]}`'})
        if self.tag_commit(public['finalTag']) != public['head']:
            raise ReleaseError('Production tag verification failed. Inspect GitHub before merging.')
        pr = self.ensure_pr(public['model'], public['version'])
        self.reviews.pop(review_id, None)
        return {'tag': public['finalTag'], 'url': release['html_url'], 'prUrl': pr['html_url'], 'head': public['head']}

    def ensure_pr(self, model, version):
        public, private = self.context(model, version)
        if not public['production'] or public['production']['prerelease']:
            raise ReleaseError('Publish the production release before opening its PR.')
        if self.tag_commit(public['finalTag']) != public['head']:
            raise ReleaseError('The branch changed after production publication. Inspect it in GitHub.')
        query = '/pulls?state=open&head=' + urllib.parse.quote(self.repository.split('/')[0] + ':' + public['branch']) + '&base=' + private['default']
        existing = self.pages(query)
        if existing:
            return existing[0]
        if public['pr'] and public['pr']['merged']:
            return {'html_url': public['pr']['url']}
        return self.api('POST', '/pulls', {'head': public['branch'], 'base': private['default'],
            'title': f'Merge {public["finalTag"]} into {private["default"]}',
            'body': f'Production release: https://github.com/{self.repository}/releases/tag/{public["finalTag"]}\n\nRelease commit: `{public["head"]}`'})
