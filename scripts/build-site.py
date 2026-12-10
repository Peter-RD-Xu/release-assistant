"""Build the static site and a credential-free, dependency-free connection ZIP."""
from pathlib import Path
import shutil
import hashlib
import zipfile

root = Path(__file__).resolve().parents[1]
output = root / 'pages-upload'
output.mkdir(exist_ok=True)
for name in ('index.html', 'app.js', 'style.css'):
    shutil.copyfile(root / 'web' / name, output / name)
index = (output / 'index.html').read_text(encoding='utf-8')
for name in ('app.js', 'style.css'):
    digest = hashlib.sha256((output / name).read_bytes()).hexdigest()[:12]
    index = index.replace('"' + name + '"', '"' + name + '?v=' + digest + '"')
(output / 'index.html').write_text(index, encoding='utf-8')
with zipfile.ZipFile(output / 'release-assistant-connection.zip', 'w', compression=zipfile.ZIP_DEFLATED) as bundle:
    for name in ('helper.py', 'release_core.py', 'Start Release Assistant.cmd', 'README.md', 'settings.example.json'):
        bundle.write(root / 'connection' / name, 'release-assistant-connection/' + name)
    for name in ('index.html', 'app.js', 'style.css'):
        bundle.write(root / 'web' / name, 'release-assistant-connection/site/' + name)
(output / '.nojekyll').touch()
(output / 'README.md').write_text('''# Release Assistant

Live site: https://peter-rd-xu.github.io/release-assistant/

Connect using the local helper and your existing Git login. No new token or
release database is required. Download and extract release-assistant-connection.zip,
then run Start Release Assistant.cmd and select your private local settings JSON.
Git and Python 3.9+ are required. Project names, file paths and component mappings
are configured locally; no private project configuration is included here.

The helper keeps credentials local. The website reads the real .inc, compares
Target Version, and requires your confirmation before each actual publication.
Empty targets keep the file value; spreadsheet Current Version is ignored.
Engineering numbering comes from GitHub tags and Releases. Production cleanup
lists the exact Release/tag pairs and assets; production publication precedes
the PR into main. PR review and merge take place in GitHub.

The helper opens the same interface locally by default. Use --pages to open the
hosted interface instead. Keep the helper window open while using the application.

See connection/README.md for recovery and connection details.
''', encoding='utf-8')
print('Built pages-upload: index.html, app.js, style.css and connection ZIP')
