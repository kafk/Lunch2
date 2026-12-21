# Backside Instagram menus through Apify

The optional Apify path reads the latest **successful run of a saved task**.
Lunchdejt never starts an Actor or a paid run. The existing daily menu cache
still applies. If Apify cannot provide a verified menu, the direct Instagram
scraper and then the current-week saved backup are tried as before.

## Apify

1. Save an `apify/instagram-scraper` task with **Posts**, profile
   `https://www.instagram.com/restaurangbackside/`, and **5 results per URL**.
2. Keep the date filter empty. Set the task's maximum cost per run to **$0.10**
   and timeout to **120 seconds**.
3. Add both saved tasks (Backside and Kvartersmenyn) to the same three
   schedules, all in **Europe/Stockholm**: Monday 09:06 (`6 9 * * 1`),
   Monday 10:10 (`10 10 * * 1`), and Tuesday 08:10 (`10 8 * * 2`).
   No other automatic Apify runs are scheduled for the week.
4. Run the task once to populate its dataset.

At the console price of $2.70/1,000 results, three five-result Backside runs
cost about $0.04/week, excluding other fees and OCR usage. Review pricing and account
limits in Apify. Schedule only this saved task, not both the task and Actor.

## Vercel

Nya Lunchexperten uses the separate `apify/facebook-posts-scraper` task
`KjEgqbqbW6bmkdkyI` on those same three schedules (5 posts, $0.10 cap).
Lunchdejt reads its latest successful dataset using `APIFY_API_TOKEN`. Only
recent posts (from the preceding Friday onward) belonging to Facebook page
`61568058688807` are considered, even without menu keywords in the caption.
Up to two distinct Facebook CDN photos (`photo_image.uri` or album `image.uri`)
are checked, newest post first. The image must verify the current week and at
least two weekday menus (supporting short holiday weeks).

Set these project environment variables for **Production**, then deploy:

| Variable | Value |
| --- | --- |
| `APIFY_API_TOKEN` | Private Apify API token with permission to read the task's dataset |
| `APIFY_BACKSIDE_TASK_ID` | Saved task ID from its console URL, not an Actor ID or run ID |
| `GEMINI_API_KEY` | Existing Gemini OCR key (`GOOGLE_API_KEY` is also supported) |

Enter tokens directly in Vercel's environment settings. Never commit them,
paste them in chat, or include them in URLs. Removing both Apify variables
disables the provider; partial configuration produces an explicit reason.

## Validation and troubleshooting

The response must belong to the requested restaurant. Results are sorted by
publication time rather than dataset order. Posts from the preceding Sunday
are allowed, but OCR must verify the image's current ISO year/week and source.
Old, future-dated, wrong-account, or wrong-week posts are rejected.
If the image's week heading is wrong, a current-week caption and all five
printed weekday dates must independently match the current week instead.
Only Instagram CDN image URLs are accepted, and at most two images are sent
to OCR per refresh. Carousel images are supported.

After deployment, refresh `/api/menus?refresh=true` and inspect Backside:
`source` should be `Apify Instagram image OCR`, `menu_source_url` should point
to the verified post, and `menu_week`/`menu_year` should match today.
Failures appear in `scrape_reasons`; a fallback is not proof of Apify success.
Expired image links require a fresh scheduled task run.

## Kvartersmenyn and Saras: Ferraris Kök, Arya and Saras Husmanskost

Kvartersmenyn weekday headings are case-insensitive (`TISDAG` and `Tisdag`
are equivalent). Saved menus still require the current week and all five weekdays.

The optional Kvartersmenyn provider reads the latest successful run of a
separate `apify/website-content-crawler` task. It does not start paid runs
from visitor requests. Configure the task with the Ferraris and Arya subdomain
URLs and `https://sarashusmanskost.com/ringon-lunch/`, maximum depth 0,
maximum 3 pages, Swedish residential proxy, HTML
transformer `None`, and **Save HTML to key-value store**. Limit retries and
session rotations, and set a run timeout and spending limit in Apify.
Set **Keep HTML elements (CSS selector)** to `.large-8.columns, #content`.
This keeps the week heading, weekday labels and dishes together. Selecting
`*` instead separates nested elements and breaks the weekday-to-dish mapping.

Set `APIFY_KVARTERSMENYN_TASK_ID` in Vercel alongside the existing
`APIFY_API_TOKEN`. Use the same three schedules as Backside (see above).
Apify updates its dataset; Lunchdejt reads it on a separate refresh.
Vercel uses Monday 07:15 and 08:15 UTC slots; only the slot matching Sweden's
current UTC offset refreshes the menus. A menu published after the Apify run will not be
retrieved by Apify until another task run; a manual run can update it sooner.
Costs depend on compute, residential proxy traffic and storage.

Lunchdejt matches the exact restaurant URL and retrieves the saved HTML only
from Apify. Saras’ current menu page uses Elementor containers; its parser
requires the current ISO week and five populated weekday sections. The
successful Apify run must be no more than seven days old. The page’s modified
timestamp is not retained in the crawler output, so freshness is based on the
explicit menu week and crawl time. The previous `/kolgruvegatan1/` page path is
also accepted for existing saved Apify runs.

Saras is read from its own page, not Kvartersmenyn. The heading must explicitly
identify the current ISO week and all five weekday sections must contain
dishes. The page does not identify the menu year; the recent successful Apify
run is an additional freshness check, not proof that the menu itself changed
on the crawl date.
