// The Container Apps environment on the private network, logging to Log Analytics. Separate from
// the app so its address (needed for storage CORS) is known before the app is defined.

param namePrefix string
param location string
param appsSubnetId string
param workspaceCustomerId string
@secure()
param workspaceSharedKey string

resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: '${namePrefix}-env'
  location: location
  properties: {
    vnetConfiguration: { infrastructureSubnetId: appsSubnetId, internal: false }
    workloadProfiles: [{ name: 'Consumption', workloadProfileType: 'Consumption' }]
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: { customerId: workspaceCustomerId, sharedKey: workspaceSharedKey }
    }
  }
}

output name string = env.name
output id string = env.id
output defaultDomain string = env.properties.defaultDomain
output customDomainVerificationId string = env.properties.customDomainConfiguration.customDomainVerificationId
