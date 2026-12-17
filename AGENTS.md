# Lunchdejt releases

For every update published to production, including styling-only changes, increment
the user-visible `VERSION` in `app.py` in the same release commit. Keep the Git
build ID for automatic update detection; it is not a substitute for the visible
version. After deployment, verify that `/api/version` and the homepage show the
new version.

When adding a restaurant or fixing its scraper, check the registration ID and
existing public URL, then verify its street address, area and municipality
against the restaurant and a local source. Preserve existing profile URLs.
Before release, verify the area on the restaurant profile, the homepage card
before and after JavaScript loads, and the area guide. If the area cannot be
confirmed, flag it explicitly instead of guessing or silently omitting it.
