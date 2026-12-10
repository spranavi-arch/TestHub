// The TestHub app (two containers from one image: the web/API process and the background worker)
// and the "migrate" job that runs once per release.
//
// Scale to zero: no replica runs while nobody uses TestHub; the first request starts one again
// (a cold start of about 10-20 s). Up to maxReplicas (1-3) when more than 50 requests are in
// flight at once; extra replicas cost only while they run. Every replica has a worker too: jobs
// are claimed with SKIP LOCKED, so no job runs twice. While a job runs, the worker pings the site
// (KEEP_AWAKE_URL) so the app doesn't sleep mid-job; every job kind has a time limit, so a stuck
// job can't keep it awake.
//
// Database connections: B1ms allows 35 for applications and has no PgBouncer. Each replica opens
// at most 10 (web: 2 pools x (2 + 2 overflow); worker: 2 pools x 1), so 3 replicas use <= 30 and
// the migrate job and an admin's psql still fit.

param namePrefix string
param location string
@description('false: only the migrate job (first deployment); true: the app too.')
param deployApp bool
param environmentName string
param webUrl string
param identityId string
param identityClientId string
param registryServer string
param image string
param vaultUri string
param customDomain string
param customDomainCertificate bool
param warmOfficeHours bool
param timeZone string
param officeHoursStart string
param officeHoursEnd string
param dbHost string
param dbName string
param dbOwnerUser string
param appDbRole string
param storageAccountUrl string
param storageContainer string
param emailFrom string
param orgName string
param orgAdminEmail string
param devOrgName string
param devOrgAdminEmail string
@minValue(1)
@maxValue(3)
param maxReplicas int

resource env 'Microsoft.App/managedEnvironments@2024-03-01' existing = {
  name: environmentName
}

// Every secret is a reference into Key Vault, read with the app's identity. Nothing secret is
// stored in the app definition, the image or the repository.
var secrets = [
  { name: 'db-owner-password', keyVaultUrl: '${vaultUri}secrets/postgres-admin-password', identity: identityId }
  { name: 'app-db-password', keyVaultUrl: '${vaultUri}secrets/app-db-password', identity: identityId }
  { name: 'smtp-password', keyVaultUrl: '${vaultUri}secrets/smtp-password', identity: identityId }
  { name: 'org-admin-password', keyVaultUrl: '${vaultUri}secrets/org-admin-password', identity: identityId }
  { name: 'dev-org-admin-password', keyVaultUrl: '${vaultUri}secrets/dev-org-admin-password', identity: identityId }
]

var databaseEnv = [
  { name: 'DB_HOST', value: dbHost }
  { name: 'DB_NAME', value: dbName }
  { name: 'DB_OWNER_USER', value: dbOwnerUser }
  { name: 'DB_OWNER_PASSWORD', secretRef: 'db-owner-password' }
  { name: 'APP_DB_ROLE', value: appDbRole }
  { name: 'APP_DB_PASSWORD', secretRef: 'app-db-password' }
  { name: 'AZURE_CLIENT_ID', value: identityClientId } // which identity DefaultAzureCredential uses
]

var commonEnv = concat(databaseEnv, [
  { name: 'ENVIRONMENT', value: 'production' }
  { name: 'WEB_URL', value: webUrl }
  { name: 'CORS_ORIGINS', value: '["${webUrl}"]' }
  { name: 'COOKIE_SECURE', value: 'true' }
  { name: 'STORAGE_ACCOUNT_URL', value: storageAccountUrl }
  { name: 'BLOB_PUBLIC_ENDPOINT', value: storageAccountUrl }
  { name: 'STORAGE_CONTAINER', value: storageContainer }
  { name: 'SMTP_HOST', value: 'smtp.sendgrid.net' }
  { name: 'SMTP_PORT', value: '587' }
  { name: 'SMTP_USERNAME', value: 'apikey' } // SendGrid's fixed SMTP user name; the key is the password
  { name: 'SMTP_PASSWORD', secretRef: 'smtp-password' }
  { name: 'SMTP_STARTTLS', value: 'true' }
  { name: 'EMAIL_FROM', value: emailFrom }
  { name: 'ORG_NAME', value: orgName }
  { name: 'ORG_ADMIN_EMAIL', value: orgAdminEmail }
  { name: 'ORG_ADMIN_PASSWORD', secretRef: 'org-admin-password' }
  { name: 'DEV_ORG_NAME', value: devOrgName }
  { name: 'DEV_ORG_ADMIN_EMAIL', value: devOrgAdminEmail }
  { name: 'DEV_ORG_ADMIN_PASSWORD', secretRef: 'dev-org-admin-password' }
  { name: 'STATIC_DIR', value: '/app/static' }
  { name: 'EXTENSION_DIR', value: '/app/static/extension' }
])

var officeHoursRule = {
  name: 'office-hours'
  custom: {
    type: 'cron'
    metadata: { timezone: timeZone, start: officeHoursStart, end: officeHoursEnd, desiredReplicas: '1' }
  }
}
var httpRule = { name: 'http', http: { metadata: { concurrentRequests: '50' } } }

resource certificate 'Microsoft.App/managedEnvironments/managedCertificates@2024-03-01' = if (deployApp && customDomainCertificate) {
  parent: env
  name: '${namePrefix}-cert'
  location: location
  properties: { subjectName: customDomain, domainControlValidation: 'CNAME' }
}

resource app 'Microsoft.App/containerApps@2024-03-01' = if (deployApp) {
  name: '${namePrefix}-app'
  location: location
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identityId}': {} } }
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8000
        transport: 'auto'
        allowInsecure: false
        customDomains: [
          customDomainCertificate
            ? { name: customDomain, bindingType: 'SniEnabled', certificateId: certificate.id }
            : { name: customDomain, bindingType: 'Disabled' } // add DNS first, then deploy again with the certificate
        ]
      }
      registries: [{ server: registryServer, identity: identityId }]
      secrets: secrets
    }
    template: {
      containers: [
        {
          name: 'web'
          image: image
          resources: { cpu: json('0.5'), memory: '1Gi' }
          env: concat(commonEnv, [
            { name: 'DB_POOL_SIZE', value: '2' }
            { name: 'DB_MAX_OVERFLOW', value: '2' }
          ])
          probes: [
            // /health also checks the database. Liveness is a plain TCP check, so a short
            // database outage doesn't make the platform restart the app over and over.
            { type: 'Startup', httpGet: { path: '/health', port: 8000 }, periodSeconds: 2, failureThreshold: 30 }
            { type: 'Readiness', httpGet: { path: '/health', port: 8000 }, periodSeconds: 10, failureThreshold: 3 }
            { type: 'Liveness', tcpSocket: { port: 8000 }, periodSeconds: 30, failureThreshold: 3 }
          ]
        }
        {
          name: 'worker'
          image: image
          command: ['python', '-m', 'app.worker']
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
          env: concat(commonEnv, [
            { name: 'KEEP_AWAKE_URL', value: '${webUrl}/health' }
            { name: 'DB_POOL_SIZE', value: '1' } // one job at a time
            { name: 'DB_MAX_OVERFLOW', value: '0' }
          ])
        }
      ]
      // When a replica is stopped (scale-in, release, sleep), give a running job up to 10 minutes
      // (the platform's maximum) to finish. Longer imports that are cut off are marked failed by
      // another worker's heartbeat check, and their owner can retry.
      terminationGracePeriodSeconds: 600
      scale: {
        minReplicas: 0
        maxReplicas: maxReplicas
        // The platform waits 300 s after the last request before stopping the replica.
        rules: warmOfficeHours ? [httpRule, officeHoursRule] : [httpRule]
      }
    }
  }
}

// Run once per release, before the new revision: creates the restricted database role if it's
// missing, then applies migrations. `az containerapp job start -g <rg> -n <namePrefix>-migrate`.
resource migrate 'Microsoft.App/jobs@2024-03-01' = {
  name: '${namePrefix}-migrate'
  location: location
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identityId}': {} } }
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 900
      replicaRetryLimit: 0
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      registries: [{ server: registryServer, identity: identityId }]
      secrets: [secrets[0], secrets[1]]
    }
    template: {
      containers: [
        {
          name: 'migrate'
          image: image
          command: ['sh', '-c', 'python -m app.admin_cli ensure-db-role && alembic upgrade head']
          resources: { cpu: json('0.5'), memory: '1Gi' }
          env: concat(databaseEnv, [{ name: 'ENVIRONMENT', value: 'production' }])
        }
      ]
    }
  }
}

output appId string = deployApp ? app.id : ''
output migrateJobName string = migrate.name
