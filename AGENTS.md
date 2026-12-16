# Lunchdejt releases

For every update published to production, including styling-only changes, increment
the user-visible `VERSION` in `app.py` in the same release commit. Keep the Git
build ID for automatic update detection; it is not a substitute for the visible
version. After deployment, verify that `/api/version` and the homepage show the
new version.
