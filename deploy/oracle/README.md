# Oracle Always Free deployment

This setup runs the Review Intelligence dashboard and Google Reviews Scraper Pro on one Oracle Linux ARM64 VM. It keeps the scraper private inside Docker, places Caddy in front of the dashboard for HTTPS and password protection, and uses Supabase for the dashboard database.

## Oracle VM requirements

In the Oracle Cloud Console, create an **Always Free eligible** `VM.Standard.A1.Flex` instance in your home region. Use an Ubuntu ARM64 image, allocate no more than **2 OCPUs and 12 GB RAM total**, and keep the boot disk within the Always Free block-volume total. Do not select paid shapes or upgrade the account. Always Free capacity can be temporarily unavailable in some regions.

Oracle generally asks for a phone number and a credit/debit card for identity verification. Oracle says it may place a temporary authorization hold and will not charge the card unless you upgrade the account. If you do not want to provide a card for verification, stop here.

Create or use a DNS name with an A record pointing to the VM's public IP. This can be a domain you own or a free dynamic DNS hostname. Allow inbound **TCP 80 and 443** in the VM's Oracle network security rules; allow **UDP 443** optionally for HTTP/3. Restrict SSH (TCP 22) to your own IP address. Do not open TCP 8000 or 8501: those are internal Docker service ports.

Install Docker Engine and the Docker Compose plugin for Ubuntu using Docker's official instructions. Confirm that `docker compose version` works and that your login can run `docker` commands.

## Put the two repositories side by side

The scraper is a separate repository. On the VM, make a parent folder and clone the two repositories into these exact sibling directory names:

```text
/opt/review-intelligence/
  review-intelligence-app/       # this repository, branch testing-2
  google-reviews-scraper-pro/    # scraper fork, branch testing
```

For example, from `/opt/review-intelligence`, clone your GitHub dashboard repository into `review-intelligence-app` at `testing-2`, and your `adityasgupta27/google-reviews-scraper-pro` fork into `google-reviews-scraper-pro` at `testing`. If either repository is private, authenticate with GitHub during the clone. Do not save a GitHub token in either repository or in this deployment's `.env` file.

The Compose file builds from the sibling checkout paths. Keep the names and layout above unchanged.

## Configure secrets and dashboard login

From the dashboard repository root:

```bash
cp deploy/oracle/.env.example deploy/oracle/.env
chmod 600 deploy/oracle/.env
```

Generate a hash for the dashboard password. Caddy reads the password without echoing it when run with an interactive terminal:

```bash
docker run --rm -it caddy:2-alpine caddy hash-password
```

Edit `deploy/oracle/.env` and set:

- `DOMAIN`: your DNS hostname pointing to the VM.
- `DASHBOARD_USER`: the username for the dashboard login prompt.
- `DASHBOARD_PASSWORD_HASH`: the full hash printed by Caddy.
- `SUPABASE_DB_URL`: the Supabase PostgreSQL connection URI. Treat it as a password; never commit the real `.env` file.
- `GOOGLE_BUSINESS_API_KEY`: leave blank unless the scraper has API keys enabled. The scraper is not published to the Internet by this Compose setup.

Do not put the plain dashboard password or Supabase URI into `Caddyfile`, GitHub, or chat. The app and scraper communicate over Docker's private service network, so the dashboard uses `http://scraper:8000` internally.

## Start the services

From the dashboard repository root, validate the Compose file without printing secret values, then build and start the services:

```bash
docker compose --env-file deploy/oracle/.env -f deploy/oracle/compose.yaml config --quiet
docker compose --env-file deploy/oracle/.env -f deploy/oracle/compose.yaml up -d --build
docker compose --env-file deploy/oracle/.env -f deploy/oracle/compose.yaml ps
```

Open `https://YOUR_DOMAIN` and sign in with the username and password you configured. Caddy obtains and renews the TLS certificate automatically when public DNS is correct and ports 80/443 are reachable. The first image build and first sentiment analysis can take several minutes. Review the service logs if a container is unhealthy:

```bash
docker compose --env-file deploy/oracle/.env -f deploy/oracle/compose.yaml logs --tail=100 dashboard scraper gateway
```

The scraper's SQLite database is stored in a Docker volume. The dashboard's review records live in Supabase. The sentiment-model cache is also in a volume, avoiding a full model download on every container rebuild.

## ARM64 verification and limits

Both images use ARM-capable base images. The dashboard requirements include CPU PyTorch, whose Linux ARM64 wheels support this architecture. The scraper pins SeleniumBase 4.57.1, which added Linux `aarch64` driver support. However, an x86 development computer cannot prove the browser launches on the Oracle ARM VM. After startup, check logs and run a small Google Business scrape from the dashboard before relying on it.

Oracle may reclaim Always Free instances that meet its documented idle thresholds, and free A1 capacity is not guaranteed to be available in every home region at all times. The VM also has no high-availability guarantee. Google may change or block the web pages used by the scraper. This deployment does not change Google's platform instructions or guarantee scraper availability.
