// Stage 2 of 2 (5D): everything TestHub runs on. Deploy base.bicep, run scripts/first-setup.sh
// and build the first image before this (see infra/README.md). Re-running is safe: it updates
// in place.
//
//   az deployment group create -g <rg> -f infra/main.bicep -p infra/main.parameters.json -p imageTag=<tag>

@description('Short lowercase prefix for every resource name. Must match base.bicep.')
@minLength(3)
@maxLength(12)
param namePrefix string = 'testhub'

@description('Azure region. Defaults to the resource group\'s.')
param location string = resourceGroup().location

@description('Image tag in the registry (built with infra/scripts/build-image.sh), e.g. a commit id.')
param imageTag string

@description('TestHub\'s address, e.g. testhub.cloudlex.com. Required: the browser extension and the sign-in links are built for it.')
param customDomain string

@description('false on the very first deployment: everything except the app, so the migrate job can prepare the database before the app first starts. Then deploy again with true.')
param deployApp bool = true

@description('Set to true after the DNS records exist (see README), to issue the free managed certificate.')
param customDomainCertificate bool = false

@description('Who gets the alert emails.')
param adminAlertEmail string

@description('Sender of TestHub emails; must be a verified sender in SendGrid.')
param emailFrom string

@description('Keep one replica warm during office hours instead of sleeping (avoids the morning cold start).')
param warmOfficeHours bool = false

@description('Most replicas when busy (more than 50 requests at once each). 1-3: the database (B1ms) has room for 3.')
@minValue(1)
@maxValue(3)
param maxReplicas int = 3

@description('Time zone for office hours, e.g. "Asia/Kolkata" or "America/New_York".')
param timeZone string = 'Asia/Kolkata'

@description('Cron for the start and end of office hours (minute hour day month weekday).')
param officeHoursStart string = '0 9 * * 1-5'
param officeHoursEnd string = '0 19 * * 1-5'

param orgName string = 'cloudlex'
param orgAdminEmail string = 'admin@cloudlex.com'
param devOrgName string = 'cloudlex-dev'
param devOrgAdminEmail string = 'devadmin@cloudlex.com'

@description('TestHub\'s browser extension IDs, trusted by storage CORS (the API has the same list).')
param extensionIds array = ['lkapmgfianiihmcdmjdeilfbppihnmbk']

var suffix = uniqueString(resourceGroup().id)
var dbName = 'testhub'
var dbOwnerUser = 'testhubowner'
var appDbRole = 'testhub_app'

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' existing = {
  name: '${namePrefix}-id'
}

resource vault 'Microsoft.KeyVault/vaults@2023-07-01' existing = {
  name: take('${namePrefix}-kv-${suffix}', 24)
}

resource workspace 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${namePrefix}-logs'
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
    workspaceCapping: { dailyQuotaGb: 1 } // a runaway log loop can't run up the bill
  }
}

resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = {
  #disable-next-line BCP334 // namePrefix has at least 3 letters and the suffix 13
  name: take(toLower(replace('${namePrefix}acr${suffix}', '-', '')), 50)
}

module network 'modules/network.bicep' = {
  name: 'network'
  params: { namePrefix: namePrefix, location: location }
}

module postgres 'modules/postgres.bicep' = {
  name: 'postgres'
  params: {
    namePrefix: namePrefix
    location: location
    subnetId: network.outputs.dbSubnetId
    privateDnsZoneId: network.outputs.dbZoneId
    adminLogin: dbOwnerUser
    adminPassword: vault.getSecret('postgres-admin-password')
    databaseName: dbName
  }
}

module environment 'modules/environment.bicep' = {
  name: 'environment'
  params: {
    namePrefix: namePrefix
    location: location
    appsSubnetId: network.outputs.appsSubnetId
    workspaceCustomerId: workspace.properties.customerId
    workspaceSharedKey: workspace.listKeys().primarySharedKey
  }
}

var webUrl = 'https://${customDomain}'

module storage 'modules/storage.bicep' = {
  name: 'storage'
  params: {
    namePrefix: namePrefix
    location: location
    identityPrincipalId: identity.properties.principalId
    allowedOrigins: concat([webUrl], map(extensionIds, id => 'chrome-extension://${id}'))
  }
}

module app 'modules/app.bicep' = {
  name: 'app'
  params: {
    deployApp: deployApp
    namePrefix: namePrefix
    location: location
    environmentName: environment.outputs.name
    webUrl: webUrl
    identityId: identity.id
    identityClientId: identity.properties.clientId
    registryServer: registry.properties.loginServer
    image: '${registry.properties.loginServer}/testhub:${imageTag}'
    vaultUri: vault.properties.vaultUri
    customDomain: customDomain
    customDomainCertificate: customDomainCertificate
    warmOfficeHours: warmOfficeHours
    maxReplicas: maxReplicas
    timeZone: timeZone
    officeHoursStart: officeHoursStart
    officeHoursEnd: officeHoursEnd
    dbHost: postgres.outputs.host
    dbName: dbName
    dbOwnerUser: dbOwnerUser
    appDbRole: appDbRole
    storageAccountUrl: storage.outputs.accountUrl
    storageContainer: storage.outputs.containerName
    emailFrom: emailFrom
    orgName: orgName
    orgAdminEmail: orgAdminEmail
    devOrgName: devOrgName
    devOrgAdminEmail: devOrgAdminEmail
  }
}

module alerts 'modules/alerts.bicep' = if (deployApp) {
  name: 'alerts'
  params: {
    namePrefix: namePrefix
    location: location
    adminAlertEmail: adminAlertEmail
    appId: app.outputs.appId
    postgresId: postgres.outputs.serverId
    workspaceId: workspace.id
  }
}

output webUrl string = webUrl
output registryServer string = registry.properties.loginServer
output appName string = '${namePrefix}-app'
output migrateJobName string = app.outputs.migrateJobName
@description('For the custom domain: a CNAME from customDomain to this, plus a TXT record asuid.<customDomain> with customDomainVerificationId.')
output appHostname string = '${namePrefix}-app.${environment.outputs.defaultDomain}'
output customDomainVerificationId string = environment.outputs.customDomainVerificationId
