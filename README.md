# Release Assistant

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
