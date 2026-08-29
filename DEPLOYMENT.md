# Atoms Demo deployment

## Architecture

Production uses one public FastAPI port. Generated applications are built into their project `dist/` directory and served through an authenticated same-origin route:

```text
Requirement → Workspace → npm build → Browser Runtime Validation
            → /generated-preview/{projectId}/
```

The public browser never connects to the internal temporary Vite validation port.

## Current Tencent Cloud deployment

The v1.0 instance is deployed on Tencent Cloud Ubuntu and is currently available at:

```text
https://43.132.193.36
```

The production topology is:

```text
Internet :443 → Caddy HTTPS → 127.0.0.1:10000 → Atoms Docker container
                                              ↘ /var/data persistent mount
```

### 1. Prepare production configuration

Create `.env.production` on the server. Never add this file to Git:

```dotenv
APP_ENV=production
DATA_ROOT=/var/data
DATABASE_PATH=/var/data/atoms.db
GENERATED_ROOT=/var/data/generated

JWT_SECRET=replace-with-a-long-random-secret
JWT_TTL_SECONDS=604800

DEEPSEEK_API_KEY=replace-with-your-key
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-v4-flash

SMTP_HOST=smtp.qq.com
SMTP_PORT=465
SMTP_USERNAME=your-sender-email
SMTP_PASSWORD=your-smtp-authorization-code
SMTP_FROM=your-sender-email
SMTP_USE_SSL=true
```

### 2. Build and run the service

```bash
sudo mkdir -p /opt/atoms-data
sudo docker build -t atoms-demo:1.0 .
sudo docker run -d \
  --name atoms-demo \
  --restart unless-stopped \
  --env-file .env.production \
  -p 127.0.0.1:10000:10000 \
  -v /opt/atoms-data:/var/data \
  atoms-demo:1.0
```

Verify the application before configuring the public proxy:

```bash
curl http://127.0.0.1:10000/api/health
```

### 3. Configure Caddy for an IP certificate

The current server uses a Let's Encrypt short-lived IP certificate. Replace the IP if the server changes:

```caddyfile
{
    default_sni 43.132.193.36
}

43.132.193.36 {
    tls {
        issuer acme {
            profile shortlived
        }
    }
    encode zstd gzip
    reverse_proxy 127.0.0.1:10000
}
```

Then validate and reload:

```bash
sudo caddy validate --config /etc/caddy/Caddyfile
sudo systemctl reload caddy
curl -vk https://43.132.193.36/api/health
```

The cloud security group and Ubuntu firewall must allow inbound TCP 443. Port 10000 remains bound to localhost and should not be exposed publicly.

Short-lived IP certificates depend on automatic renewal. Keep Caddy running, monitor `journalctl -u caddy`, and prefer a normal domain certificate for long-term production use.

### 4. Update an existing deployment

After pushing a new version to GitHub:

```bash
git pull origin master
sudo docker build -t atoms-demo:1.0 .
sudo docker stop atoms-demo
sudo docker rm atoms-demo
sudo docker run -d \
  --name atoms-demo \
  --restart unless-stopped \
  --env-file .env.production \
  -p 127.0.0.1:10000:10000 \
  -v /opt/atoms-data:/var/data \
  atoms-demo:1.0
curl http://127.0.0.1:10000/api/health
```

Recreating the container does not delete `/opt/atoms-data`. Back up that directory before schema changes or major releases.

## Render deployment

1. Push the repository to GitHub.
2. In Render, create a Blueprint from `render.yaml`.
3. Choose the paid `starter` service because persistent disks are not available on the free service.
4. Set all `sync: false` secrets in the Render dashboard:

   - `JWT_SECRET`: a long random production secret.
   - `DEEPSEEK_API_KEY`.
   - `SMTP_HOST`, `SMTP_USERNAME`, `SMTP_PASSWORD`, and `SMTP_FROM`.

5. Keep the persistent disk mounted at `/var/data`.
6. Deploy and wait for `/api/health` to report all checks as `ok`.

The service stores persistent state under:

```text
/var/data/atoms.db
/var/data/generated/
```

## Required environment variables

```dotenv
APP_ENV=production
DATA_ROOT=/var/data
DATABASE_PATH=/var/data/atoms.db
GENERATED_ROOT=/var/data/generated
JWT_SECRET=replace-with-a-long-random-secret
DEEPSEEK_API_KEY=replace-with-your-key
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-v4-flash
```

SMTP variables are required for real email verification. Without SMTP, the application uses its local development verification-code behavior and must not be considered production-ready.

## Local Docker verification

Start Docker Desktop, then run:

```powershell
docker build -t atoms-demo .
docker volume create atoms-data
docker run --rm -p 10000:10000 `
  -e JWT_SECRET="replace-with-a-long-random-secret" `
  -e DEEPSEEK_API_KEY="your-key" `
  -v atoms-data:/var/data `
  atoms-demo
```

Open `http://127.0.0.1:10000` and check:

```text
http://127.0.0.1:10000/api/health
```

## Operational constraints

- SQLite and the attached disk require a single service instance.
- Generated builds install npm packages at runtime and therefore require outbound package-registry access.
- Back up `/var/data/atoms.db` and `/var/data/generated` regularly.
- Do not commit `.env`, database files, generated workspaces, or API keys.
