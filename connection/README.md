# Release Assistant connection

Requirements: Windows, Git with your existing saved GitHub login, Python 3.9+.
No pip packages, Docker, new personal token or workflow database are required.

1. Extract the complete ZIP into a folder on your computer.
2. Double-click **Start Release Assistant.cmd**. If prompted, select the private
   settings JSON provided by your project maintainer. Repository names, model
   file paths and version-field mappings stay in that local file.
3. Keep the connection window open. It opens the same web interface locally,
   avoiding cross-site connection restrictions in embedded or managed browsers.
4. If prompted, allow the Release Assistant site to connect to your local network.
   The destination is the helper on 127.0.0.1, not another computer.
5. If the browser cannot connect, open the **Local interface** link printed in
   the connection window. It serves the same interface from this helper.
6. Close the connection window or press Ctrl+C when finished.

To use the hosted page with a local connection, run `python helper.py --pages`.
To verify read-only behavior, run `python helper.py --read-only --local`.
If port 8765 is busy, close the previous helper or run with `--port 8766`.

The connection uses a random, per-launch session in the URL fragment. The web
page immediately removes it from the address bar and keeps it only in memory.
Reloading requires reopening the helper's connection link. GitHub credentials
are obtained through `git credential fill`, remain in this local process and
are never returned to the web page. Do not share the temporary connection link.

The helper is scoped to the repository in your private local settings and accepts browser origins only
from the owner's GitHub Pages site or its own loopback interface. It does not
install a service, listen on the network, or store release or vehicle-test data.

## Workflow

- Select a configured model and production version, or paste a table with a model
  title and the configured production-target row.
- **Read GitHub and preview** reads the existing release branch, or the default
  branch when starting a cycle. Compare Target Version against the actual .inc.
  Spreadsheet Current Version and Release status never affect changes. Empty
  targets keep existing values, including optional components.
- Review highlighted changes and the next engineering tag, calculated from tags
  and Releases in that model's major/minor series. Confirm before publication.
- **Refresh progress** re-reads GitHub when returning after vehicle validation.
- **Prepare production release** lists the exact engineering Releases, attached
  assets and tags to remove. Confirm vehicle validation and cleanup to publish
  the production version from the accepted commit, then open the PR into main.
- Review and merge the PR in GitHub. The helper never merges automatically.

GitHub permissions and branch protections still apply. On failure, use Refresh
progress before repeating a publication. A commit, tag or release may already
exist even if a later step failed. An unchanged engineering publication requires
an additional checkbox. The helper rechecks commit and tag state before writes.

If production cleanup partially fails, keep the helper and page open and retry
the same confirmed step to continue missing operations. If the helper is closed
after engineering tags were deleted but before production publication succeeds,
the tested engineering tag cannot be recovered from a separate database: inspect
GitHub and establish the accepted commit again before continuing. An existing
production release can recover a missing PR with **Create missing PR to main**.
