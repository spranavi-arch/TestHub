# TestHub on Azure

Everything TestHub runs on, written as Bicep. Nothing here has been deployed yet; the first
deployment (slice 5F) needs an Azure subscription and the owner's OK.

## What gets created

| Resource | Why | Rough cost a month |
|---|---|---|
| Container App `testhub-app`: two containers from one image, `web` (API, sign-in, Claude/MCP, the web app, the extension download) and `worker` (emails, imports, PDF reports) | Runs TestHub. **Scales to zero**: no replica while nobody uses it, 1 while they do, up to `maxReplicas` (3) when more than 50 requests are in flight at once | $5–15 (about $45 if always on); an extra replica adds about $0.08 an hour, only while it runs |
| Container Apps Job `testhub-migrate` | Prepares the database once per release, before the new version starts | pennies |
| PostgreSQL Flexible Server B1ms, 32 GB, 7-day backups | The data. On a private network, no public address, TLS only | $15–20 |
| Storage account | Attachments, PDFs, imports. Account keys turned off; links are signed through the app's identity | $1–3 |
| Key Vault | Every password and key | under $1 |
| Container Registry (Basic) | TestHub's images | $5 |
| Log Analytics (1 GB/day cap) + alerts | Logs, and emails to the admins when something is wrong | $0–5 |
| Virtual network + private DNS zone | Keeps the database private | under $1 |
| SendGrid | Email, through the company's existing account | nothing new |

Total: about **$30–50 a month**, most of it the database.

**Scale to zero.** After 5 minutes without requests, the app stops. The next request starts it
again, which takes about 10–20 seconds (usually the first person each morning). While a
background job runs, the worker keeps the app awake. Every job has a time limit (email 2 min,
PDF 10, purge 30, import 60), so a stuck job can't keep it awake for long: it is stopped,
marked failed, and the admins get an alert. To avoid the morning wait, set `warmOfficeHours`
to true; the app then stays warm on weekdays 09:00–19:00 (`timeZone`) and sleeps the rest of the
time.

**More than one replica.** `maxReplicas` (1–3, default 3) caps how far the app scales out when
busy; for about 20 people it rarely goes past 1. Every replica runs a web process and a worker:
jobs are claimed with `SKIP LOCKED`, so a job never runs twice, and sign-ins, rate limits and
Claude (MCP) requests keep no state in memory. The database is the limit: B1ms allows 35
connections for applications and has no PgBouncer, so each replica opens at most 10
(`DB_POOL_SIZE` / `DB_MAX_OVERFLOW`, set in `modules/app.bicep`). Going above 3 needs a bigger
database (B2s allows 414). When a replica is stopped, a running job gets up to 10 minutes to
finish; a longer import cut off by a scale-in is marked failed and can be retried.

**Nothing secret leaves Key Vault.** The app reads its secrets through a managed identity. No
password or key is in the code, the image, the repository, the pipelines or these files.

## Files

- `base.bicep`, stage 1: the app's identity, Key Vault and the container registry.
- `main.bicep`, stage 2: everything else (`modules/`).
- `main.parameters.example.json`: copy it to `main.parameters.json` and fill it in. It holds no secrets.
- `scripts/first-setup.sh`: generates the passwords straight into Key Vault.
- `scripts/build-image.sh`: builds the image in the registry, with the extension built for TestHub's address.

## The first deployment

You need the Azure CLI (`az`) signed in with rights on the subscription, and the DNS for the
chosen address, for example `testhub.cloudlex.com`.

```sh
# 0. A resource group in the chosen region.
az group create -n testhub-prod -l <region>

# 1. Identity, Key Vault and registry. Your object id lets first-setup write the secrets.
az deployment group create -g testhub-prod -f infra/base.bicep \
  -p setupPrincipalId=$(az ad signed-in-user show --query id -o tsv)

# 2. Passwords into Key Vault (the vault name is in step 1's output).
sh infra/scripts/first-setup.sh <vault-name>
#    Add the SendGrid key yourself (a key with "Mail Send" only, from the existing account):
az keyvault secret set --vault-name <vault-name> --name smtp-password --file <file holding the key>

# 3. The image, with the extension built for TestHub's address. Prints the tag.
sh infra/scripts/build-image.sh <registry-name> https://testhub.cloudlex.com

# 4. Everything except the app (deployApp=false), then prepare the database.
cp infra/main.parameters.example.json infra/main.parameters.json   # then fill it in
az deployment group create -g testhub-prod -f infra/main.bicep \
  -p @infra/main.parameters.json -p imageTag=<tag> deployApp=false
az containerapp job start -g testhub-prod -n testhub-migrate     # creates the app role, runs migrations
az containerapp job execution list -g testhub-prod -n testhub-migrate -o table   # wait for Succeeded

# 5. The app itself.
az deployment group create -g testhub-prod -f infra/main.bicep \
  -p @infra/main.parameters.json -p imageTag=<tag>

# 6. DNS, using the outputs appHostname and customDomainVerificationId:
#      CNAME  testhub              -> <appHostname>
#      TXT    asuid.testhub        -> <customDomainVerificationId>
#    then issue the free certificate:
az deployment group create -g testhub-prod -f infra/main.bicep \
  -p @infra/main.parameters.json -p imageTag=<tag> customDomainCertificate=true
```

Then open the address. The two organisations and their built-in admins exist; the first
sign-in asks for a new password. Read a built-in admin's first password with
`az keyvault secret show --vault-name <vault-name> --name org-admin-password --query value -o tsv`.

## Each release (until the Azure Pipelines release in 5E does it)

```sh
sh infra/scripts/build-image.sh <registry-name> https://testhub.cloudlex.com      # prints <tag>
az containerapp job update -g testhub-prod -n testhub-migrate --image <registry>.azurecr.io/testhub:<tag>
az containerapp job start  -g testhub-prod -n testhub-migrate                    # wait for Succeeded
az deployment group create -g testhub-prod -f infra/main.bicep \
  -p @infra/main.parameters.json -p imageTag=<tag> customDomainCertificate=true   # web + worker together
```

The migrations run first, while the old version still serves people. Then the deployment
starts one new revision with both containers on the new image. A bad release is undone by
reactivating the previous revision (`az containerapp revision list` / `activate`), as long as
the release's migrations didn't remove anything the old version needs.

## Changing settings

Edit `main.parameters.json` and run step 5 again. It updates in place. For example, set
`warmOfficeHours` to true, or change the alert email.
