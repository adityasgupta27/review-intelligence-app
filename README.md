# Review Intelligence

A beginner-friendly Streamlit dashboard for collecting Google Play reviews and examining review sentiment. The app stores review data in local SQLite by default or in your Supabase Postgres project when configured. Sentiment, keyword, theme, and anomaly analysis run locally.

## Channels in this version

- **Google Play:** Active. Paste a Play Store listing URL or upload a CSV. The app automatically requests India-English, US-English, UK-English, and India-Hindi feeds. Hinglish is not a separate Play Store feed; Hinglish wording may occur in those reviews and is handled by the local sentiment model.
- **Google Business Profile:** Paste a Google Maps business URL. The app calls the separately running Google Reviews Scraper Pro API, copies returned written reviews into the app's configured database, and analyzes that saved copy. CSV import is not enabled for this channel.
- **Justdial:** Displayed as a placeholder. URL fetching and CSV import are not enabled yet.

Google Play review collection uses an unofficial open-source scraper and an undocumented endpoint. It may be blocked, change, or stop working, and may conflict with Google's instructions. The app does not hide or bypass blocks.

## Using the dashboard

1. Choose Google Play or Google Business Profile. Justdial remains a placeholder.
2. For Google Play, provide either a listing URL/package ID or a CSV file, then click **Use source**. Use one input at a time.
3. Set the review count from zero to the maximum available. For a URL, the limit is **500 newest reviews per feed** across four automatic Play Store requests (India-English, US-English, UK-English, and India-Hindi), or up to **2,000 feed results** in a fetch. The same review can appear in more than one feed, so the number of unique saved reviews can be lower. This does not guarantee the full lifetime history. For a CSV, **All uploaded reviews** means every usable row in the file; there is no app-side row cap.
4. Click **Fetch reviews and analyze** or **Import reviews and analyze**. The app stores the reviews and automatically runs the local sentiment analysis.

For CSV imports, a review-text column such as review_text or content is required. review_id, rating or stars, review_date or date, and language are optional. Rows with real review IDs are more reliable on repeat imports.

## Dashboard figures

- **Play Store installs** uses the public install range, for example 1,000,000+; it is not an exact download count.
- **Average store rating**, **All star ratings**, and the star histogram come from the India-English Play Store listing summary. They include people who left a rating without writing a review.
- **Collected written reviews** counts distinct saved reviews, with overlapping Play Store feeds deduplicated.
- **English, Hindi, and Hinglish written reviews** are grouped by review text. India, US, and UK English feeds all contribute to the single English count. Hindi and Hinglish labels are heuristic: Hinglish is recognized from mixed Devanagari/Latin script or the supplied Romanized Hindi markers.
- **Positive and negative keywords** uses the supplied curated lists, including English and Romanized Hindi terms. Each keyword count is the number of distinct saved reviews containing that word or phrase; repeating it in the same review counts once. Counts are also split into English, Hindi, and Hinglish. A list match is not a model sentiment judgment; negation and context can change meaning.
- **Keyword search** returns all saved reviews for the selected app that contain the entered word or phrase.
- **Compare multiple companies** is available for Google Play. Enter two or more listing URLs, one per line; an optional company label can precede a URL as `Company | URL`. Choose a newest-review limit per feed, then fetch and compare each app's written-review sentiment, store-wide star-rating counts and histogram, and supplied keyword matches by URL. Search a keyword to see the matching reviews for each app. Each app is stored under its own package ID and deduplicated independently.
- **Compare multiple Google Business profiles** is available in the Google Business channel. Enter two or more Google Maps listing URLs, optionally labeled as `Company | URL`, then choose a per-profile review cap. The app requests each profile from the configured scraper API and compares saved-review sentiment, average written-review rating, star counts, curated keyword counts, and search matches. Google Business rating metrics use only written reviews returned by the scraper; they do not include rating-only submissions or represent Google's overall listing rating. This comparison requires the scraper service to be running and configured as described below.
- For Play Store comparison, the selected review limit applies to each of four feeds for each URL (up to 2,000 feed results per company). Justdial comparison remains unavailable.
- For Google Business Profile, set a maximum of up to 5,000 reviews for a fetch. The actual number may be lower because Google can limit the visible review list or the scraper may already have a smaller collection. Each fetched review is stored in this app's database and later dashboard visits read the stored copy; a later fetch refreshes/updates it. The rating average and histogram are calculated only from the collected written reviews. They do not represent Google's overall listing rating or rating-only submissions.
- **Key phrases and themes** continues to use the caregiving-focused starter library. **Review excerpts and context** remains available in its expander.
- Individual review tables are hidden to reduce clutter. A collapsed export section is available if you need the collected text.

## Supabase database setup

Supabase is optional. Without a .env file, the app uses the local SQLite database. To use Supabase:

1. Create a Supabase project. Its free plan has storage and inactivity limits; check [current pricing](https://supabase.com/pricing) before relying on it for long-term storage.
2. In the Supabase dashboard, open **Connect** and copy the **Session pooler** connection string. It uses port 5432 and is suitable for local Windows networks that use IPv4.
3. Copy .env.example to .env in the project folder, then replace the example SUPABASE_DB_URL with your full connection string. Keep .env private; it is excluded from Git. Do not paste the database password into chat or commit it to GitHub.
4. Install the requirements and start Streamlit using the project's single existing environment:

       .\.venv-1\Scripts\python.exe -m pip install -r requirements.txt
       .\.venv-1\Scripts\python.exe -m streamlit run app.py

The app creates its tables in Supabase at startup. Its sidebar shows which database is active.

### Copy existing SQLite data to Supabase

The app does not upload old data automatically. After setting up .env, run:

       .\.venv-1\Scripts\python.exe -m review_intel.migrate_sqlite

This copies your sources, written reviews, saved sentiment, feed memberships, refresh history, and Play Store listing metrics. It keeps the original SQLite file. Repeating the migration does not overwrite rows already in Supabase.

This local app uses a database connection string with database-level access. Keep its password private and do not place it in browser code or a public deployment.

## Google Business scraper service

Google Business review collection is provided by the separate `google-reviews-scraper-pro` project. This app acts as its client; it does not embed the browser scraper. Start that service first, then set these variables in this app's `.env` (or in Railway's app service variables):

    GOOGLE_BUSINESS_API_URL=http://127.0.0.1:8000
    GOOGLE_BUSINESS_API_KEY=your-service-api-key

The API key is optional only when the scraper API has no active keys configured. If the service is hosted, use its reachable HTTPS URL and configure a key on the scraper service. Do not expose an unauthenticated scraper API to the public internet. The scraper service itself needs a persistent review database and a browser-capable host with Chrome/Selenium dependencies; a normal Streamlit deployment does not provide those by itself. Keep Google scraper account and platform restrictions in mind, since scraping can be limited, changed, or blocked by Google. This project stores a copy of fetched review fields; it does not mirror review images or owner-response history.

For this integration, the review app asks the scraper API to skip image downloads and its duplicate per-place CSV export. Those optional post-scrape tasks are not used by the sentiment dashboard. This reduces extra work after reviews have been collected; the time Google Maps takes to load and reveal reviews can still vary by listing, browser, and network.

## Deploying both services on Railway

Deploy this dashboard and `google-reviews-scraper-pro` as two services in the same Railway project and environment. Give only the dashboard a public domain. Keep the scraper service private; dashboard users open one dashboard URL and Google Business requests are sent to the scraper over Railway private networking.

On the dashboard service, configure `REVIEW_DB_BACKEND=supabase`, `SUPABASE_DB_URL`, and `GOOGLE_BUSINESS_API_URL` as Railway variables. Set `GOOGLE_BUSINESS_API_URL` to `http://${{GoogleScraper.RAILWAY_PRIVATE_DOMAIN}}:${{GoogleScraper.PORT}}` if the scraper service is named `GoogleScraper` and its `PORT` is `8000`. The Supabase connection string is a secret: enter it in Railway's variable editor and never commit it. The scraper service needs a Railway volume mounted at `/data` and `SCRAPER_DB_PATH=/data/reviews.db`. Do not generate a public domain for that service.

The scraper image includes headless Chromium. Railway's free service memory limits may be too small for Chromium scraping or for loading the local sentiment model; monitor deployment logs and usage. Google may limit or block scraping, and the scraper service must be restarted or redeployed after configuration changes.

## Deploying both services on Oracle Always Free

The `deploy/oracle` folder contains a single-VM Docker Compose setup for Oracle's Linux ARM64 A1 Always Free instance. It runs the dashboard, Google Business scraper, and Caddy HTTPS gateway together. Only the gateway publishes ports 80 and 443; the scraper stays private to the Docker network. Caddy also protects the dashboard with a username and password. Supabase remains the durable review database, while Docker volumes persist the scraper database, downloaded sentiment model, and TLS certificates.

Follow [`deploy/oracle/README.md`](deploy/oracle/README.md) for the VM, DNS, secrets, and launch steps. Create an A1.Flex VM only within Oracle's Always Free allowance. The dashboard image uses CPU PyTorch and downloads the MuRIL model on first use, so the first build and first analysis take longer. The scraper repository's `testing` branch pins SeleniumBase 4.57.1 for Linux ARM64 driver support. Browser startup on the actual Oracle VM still needs verification after deployment. Google can change or block the pages the scraper relies on.

## Run in VS Code

Open the project folder in VS Code, select **Terminal → New Terminal**, then run:

       .\.venv-1\Scripts\python.exe -m streamlit run app.py

Keep the terminal open while using the dashboard. Stop the app with Ctrl+C. The project keeps .venv-1 as its one virtual environment; do not create another environment for this checkout.

## Project layout

    app.py                         Streamlit interface
    review_intel/play_store.py     Google Play review and listing-metric collector
    review_intel/comparison.py     Multi-listing input parsing and comparison summaries
    review_intel/keywords.py       English/Hindi/Hinglish keyword counts
    review_intel/database.py       SQLite/Supabase storage and schema setup
    review_intel/migrate_sqlite.py One-time copy from SQLite to Supabase
    review_intel/sentiment.py      Local sentiment model wrapper
    review_intel/themes.py         Caregiving phrase categories and context cues
    review_intel/anomalies.py      Human-review pattern signals
