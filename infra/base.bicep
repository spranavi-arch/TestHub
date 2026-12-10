// Stage 1 of 2 (5D): the app's identity, its Key Vault and the container registry. Deployed
// before main.bicep, because main.bicep reads the database password from the vault (filled in by
// scripts/first-setup.sh) and runs an image that must already be in the registry. Deleting the
// vault is protected (purge protection), so secrets can't be lost by mistake.
//
//   az deployment group create -g <rg> -f infra/base.bicep -p setupPrincipalId=<your object id>

@description('Short lowercase prefix for every resource name, e.g. "testhub".')
@minLength(3)
@maxLength(12)
param namePrefix string = 'testhub'

@description('Azure region. Defaults to the resource group\'s.')
param location string = resourceGroup().location

@description('Object ID of the person or group running the first setup (gets "Key Vault Secrets Officer" so first-setup.sh can write the secrets). Find yours with: az ad signed-in-user show --query id -o tsv')
param setupPrincipalId string

@description('Type of setupPrincipalId.')
@allowed(['User', 'Group', 'ServicePrincipal'])
param setupPrincipalType string = 'User'

var suffix = uniqueString(resourceGroup().id)

// One identity for everything the app does in Azure: pull its image, read its secrets, sign
// blob links. No passwords or keys for any of these.
resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${namePrefix}-id'
  location: location
}

resource vault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: take('${namePrefix}-kv-${suffix}', 24)
  location: location
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 30
    enablePurgeProtection: true
    publicNetworkAccess: 'Enabled' // Container Apps reads it through the identity; RBAC guards it
  }
}

var secretsUser = '4633458b-17de-408a-b874-0445c86b69e6' // Key Vault Secrets User
var secretsOfficer = 'b86a8fe4-44ce-4948-aee5-eccb2c155cd7' // Key Vault Secrets Officer

resource appReads 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(vault.id, identity.id, secretsUser)
  scope: vault
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', secretsUser)
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource setupWrites 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(vault.id, setupPrincipalId, secretsOfficer)
  scope: vault
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', secretsOfficer)
    principalId: setupPrincipalId
    principalType: setupPrincipalType
  }
}

resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  #disable-next-line BCP334 // namePrefix has at least 3 letters and the suffix 13
  name: take(toLower(replace('${namePrefix}acr${suffix}', '-', '')), 50)
  location: location
  sku: { name: 'Basic' }
  properties: { adminUserEnabled: false } // no registry password: the app pulls with its identity
}

var acrPull = '7f951dda-4ed3-4680-a7ca-43fe172d538d' // AcrPull

resource appPulls 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(registry.id, identity.id, acrPull)
  scope: registry
  properties: {
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', acrPull)
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

output vaultName string = vault.name
output registryName string = registry.name
output registryServer string = registry.properties.loginServer
output identityName string = identity.name
