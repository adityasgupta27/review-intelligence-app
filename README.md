# Review Intelligence

A dashboard for sentiment and review-pattern analysis. It keeps Google Play collection, adds Apple App Store Connect reviews for apps in your account, and supports CSV imports for Google Business Profile, Reddit, and other public sources. It can save data to a local SQLite database or your own Supabase Postgres project; no paid review-data provider is used.

## Supabase database setup

Supabase is optional. Without a `.env` file, the app continues to use the existing local SQLite database. To store new reviews in Supabase:

1. Create a Supabase project. Its free plan is suitable for a small personal MVP, but has database size and inactivity limits; check [current Supabase pricing](https://supabase.com/pricing) before relying on it for long-term storage.
2. In the Supabase dashboard, open **Connect** and copy the **Session pooler** connection string. This connection type works well from a local Windows computer and uses port `5432`. The code requires an encrypted connection.
3. In VS Code, copy `.env.example` to a new file named `.env` in the project folder. Replace the example `SUPABASE_DB_URL` with the complete connection string from Supabase, including the actual password. If the password contains special URL characters, URL-encode it. Keep `.env` private; it is excluded from Git. Do not paste the database password into chat or commit it to GitHub.
4. Install the added packages and start the app in the same virtual environment you normally use:

   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\python.exe -m streamlit run app.py
   ```

   If your environment is named `.venv-1`, replace `.venv` with `.venv-1` in both commands. The app creates its tables in Supabase on its first launch. The sidebar shows whether the active database is local SQLite or Supabase.

### Copy your existing SQLite data to Supabase

The app does not automatically upload old local data. To copy the local sources, reviews, saved sentiment, feed memberships, and refresh history once, first complete the `.env` setup above, then run this from the project folder:

```powershell
.\.venv\Scripts\python.exe -m review_intel.migrate_sqlite
```

Use `.venv-1` in the command if that is your environment name. The migration is safe to repeat: rows already present in Supabase are left as they are, and the local SQLite file is kept. The app then reads and writes Supabase while the `.env` file selects it. To switch back to local SQLite, change `REVIEW_DB_BACKEND=sqlite` in `.env` (or remove the Supabase settings) and restart the app.

This is a local app using a database connection string with database-level access. Keep that password secret and do not deploy this setup by putting the connection string in browser code. For a future hosted/public version, use a server-side service with restricted database permissions and an access-control plan.

## Sources

- **Google Play:** Paste an app listing URL or package ID, then select one or more feeds: English (India), English (United States), English (United Kingdom), and Hindi (India). English is the review language (`en`); India/US/UK are separate storefronts. The scraper fetches the selected number of newest written reviews per feed, up to 500 each; it cannot guarantee all historical or worldwide reviews. It uses an undocumented endpoint under a path disallowed by Google's [robots.txt](https://play.google.com/robots.txt), so collection may conflict with Google's instructions, may be blocked, and can stop working. The app does not hide or bypass blocks. CSV import is available if you don't want automated Play Store requests.
- **Duplicate reviews across Google Play feeds:** The same Play review ID can appear in more than one country/language feed. The app now stores and analyzes that ID once, lists all feeds where it was found, and counts it once in the dashboard. On the next launch, existing duplicate copies are collapsed while their feed associations and any matching sentiment result are retained. Repeated-text signals still count distinct review IDs, so genuinely separate reviews with identical wording remain visible as a pattern.
- **Google Business Profile:** There is no URL scraper in this app. Google prohibits scraping Maps content for use outside its services ([Maps terms](https://cloud.google.com/maps-platform/terms)). The official [Business Profile API](https://developers.google.com/my-business/content/review-data) is limited to listings you own or are authorized to manage and requires project approval ([prerequisites](https://developers.google.com/my-business/content/prereqs)). Its [content policy](https://developers.google.com/my-business/content/policies) allows only temporary storage of API content for up to 30 days and prohibits manipulating or aggregating that content. Those rules conflict with this app's stored sentiment history and summaries, so an official connector would not make the requested dashboard compliant. Import only data you are permitted to analyze and retain; CSV does not override platform terms.
- **Apple App Store:** Choose **Apple App Store (managed app)** to fetch reviews for apps available in your App Store Connect account, or **Apple App Store (CSV import)** for public apps outside your account. The API requires an API key and signed requests; Apple App Store Connect access may require [Apple Developer Program membership](https://developer.apple.com/help/account/membership/program-enrollment), currently listed at USD 99/year or local pricing. The app itself is free. It requests up to 500 recent reviews from the selected territory.
- **Reddit:** There is no page scraper in this app. Reddit's [User Agreement](https://redditinc.com/policies/user-agreement) prohibits scraping without prior written consent. External Data API access requires approval ([developer FAQ](https://developers.reddit.com/docs/guides/faq)), and the [Data API Terms](https://redditinc.com/policies/data-api-terms) restrict use of retrieved content to the approved app use case and limit modification. This app's sentiment analysis and saved refresh history therefore need explicit written authorization from Reddit before an API connector is appropriate. Reddit says remaining public API access will end in March 2027 ([registration/update page](https://developers.reddit.com/app-registration)). If you receive written approval covering collection, sentiment analysis, and retention, we can implement that approved integration. Until then, import only data you are permitted to use; CSV does not override Reddit's terms.

## Apple App Store Connect setup

1. In App Store Connect, request access to the App Store Connect API and create an API key with review access. Apple explains the process in its [API setup guide](https://developer.apple.com/help/app-store-connect/get-started/app-store-connect-api). API access is for apps in your account, and membership fees may apply if you do not already have access.
2. Keep the **Issuer ID**, **Key ID**, and downloaded `.p8` private-key file.
3. In this app, choose **Apple App Store (managed app)**, enter the app's App Store URL or numeric ID, then save those three credentials in the app.
4. Choose **Fetch recent reviews**. The API key is saved under `data/secrets/` so you don't need to upload it each time. That file is not encrypted; anyone with access to this Windows account can read it. Revoke the key in App Store Connect if it is lost or exposed.

## CSV format

Choose the source type and paste its public URL, then use **Download a blank CSV template**. The file needs a review-text column such as `review_text` or `content`. These optional columns are recognized:

- `review_id` or `id`
- `rating`, `score`, or `stars` (1–5; optional for Reddit or sources without ratings)
- `review_date`, `date`, or `created_at`
- `language` or `lang`
- `title` or `review_title`

If a review ID is missing, the app derives one from its text, rating, and date. Supplying real IDs makes refreshes more reliable.

For Reddit CSV files, use `rating` or `stars` only if the source truly contains a star rating. A Reddit `score` column usually means votes; the Reddit importer ignores that column so votes are not mistaken for stars.

## Analysis and limitations

- Sentiment runs locally using the existing English, Hindi, and Hinglish-capable model. The model describes wording, not a reviewer's intent.
- **Key phrases and themes:** A local caregiving-focused starter library groups candidate phrases into fraud/honesty, safety/trust, caregiver quality, attendance, refunds, placement, support, replacement, promises, pricing, and app issues. The dashboard counts distinct saved reviews per theme and phrase, shows each theme's share of the current sample, separates positive, negative, mixed, and unclear context, and shows excerpts with likely target and resolution cues. A review may count under multiple themes. These are explainable heuristics, not verified allegations or a complete complaint detector. Expand the phrase lists in `review_intel/themes.py` as you review real examples. Theme results are calculated from saved reviews on each page load and are not stored in the database.
- Sources without star ratings, such as Reddit, show text-sentiment counts and omit star charts.
- A star/text mismatch, repeated text, or volume spike is a clue for human review, not proof of manipulation.
- Rating charts describe reviews with written text that were collected or imported. They do not represent all rating-only submissions.
- The existing SQLite database is updated on the next app launch so ratings can be blank for sources that have no star system. Existing collected reviews are retained.

## Install and run in VS Code

In the project folder, open **Terminal → New Terminal** and run:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

If you already have `.venv`, don't recreate it; run the `pip install -r requirements.txt` command to install the current packages, then run Streamlit. Keep the terminal open while using the dashboard. Stop the app with **Ctrl+C**.

## Project layout

```text
app.py                       Streamlit interface
review_intel/play_store.py   Google Play collector and review normalization
review_intel/app_store.py    App Store Connect API collector
review_intel/source_urls.py  URL validation for review sources
review_intel/database.py     SQLite/Supabase storage and schema setup
review_intel/migrate_sqlite.py One-time copy from SQLite to Supabase
review_intel/sentiment.py    Local sentiment model wrapper
review_intel/themes.py       Caregiving phrase categories and context cues
review_intel/anomalies.py    Human-review pattern signals
```
