# Atoms Demo deployment

## Architecture

Production uses one public FastAPI port. Generated applications are built into their project `dist/` directory and served through an authenticated same-origin route:

```text
Requirement → Workspace → npm build → Browser Runtime Validation
            → /generated-preview/{projectId}/
```

The public browser never connects to the internal temporary Vite validation port.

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
