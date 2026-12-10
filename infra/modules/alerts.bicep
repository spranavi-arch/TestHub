// Email alerts to the admins. None fires just because the app is asleep (scale to zero is normal).

param namePrefix string
param adminAlertEmail string
param appId string
param postgresId string
param workspaceId string
param location string

resource admins 'Microsoft.Insights/actionGroups@2023-01-01' = {
  name: '${namePrefix}-admins'
  location: 'global'
  properties: {
    groupShortName: take(namePrefix, 12)
    enabled: true
    emailReceivers: [{ name: 'admins', emailAddress: adminAlertEmail, useCommonAlertSchema: true }]
  }
}

var actions = [{ actionGroupId: admins.id }]

resource restartLoop 'Microsoft.Insights/metricAlerts@2018-03-01' = {
  name: '${namePrefix}-restart-loop'
  location: 'global'
  properties: {
    description: 'TestHub restarted more than 3 times in 15 minutes: it is probably failing to start.'
    severity: 1
    enabled: true
    scopes: [appId]
    evaluationFrequency: 'PT5M'
    windowSize: 'PT15M'
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [{ criterionType: 'StaticThresholdCriterion', name: 'restarts', metricName: 'RestartCount', operator: 'GreaterThan', threshold: 3, timeAggregation: 'Total' }]
    }
    actions: actions
  }
}

resource serverErrors 'Microsoft.Insights/metricAlerts@2018-03-01' = {
  name: '${namePrefix}-server-errors'
  location: 'global'
  properties: {
    description: 'More than 20 server errors (5xx) in 15 minutes.'
    severity: 2
    enabled: true
    scopes: [appId]
    evaluationFrequency: 'PT5M'
    windowSize: 'PT15M'
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [
        {
          criterionType: 'StaticThresholdCriterion'
          name: 'errors5xx'
          metricName: 'Requests'
          dimensions: [{ name: 'statusCodeCategory', operator: 'Include', values: ['5xx'] }]
          operator: 'GreaterThan'
          threshold: 20
          timeAggregation: 'Total'
        }
      ]
    }
    actions: actions
  }
}

resource dbStorage 'Microsoft.Insights/metricAlerts@2018-03-01' = {
  name: '${namePrefix}-db-storage'
  location: 'global'
  properties: {
    description: 'The database is over 80% of its storage.'
    severity: 2
    enabled: true
    scopes: [postgresId]
    evaluationFrequency: 'PT15M'
    windowSize: 'PT30M'
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [{ criterionType: 'StaticThresholdCriterion', name: 'storage', metricName: 'storage_percent', operator: 'GreaterThan', threshold: 80, timeAggregation: 'Average' }]
    }
    actions: actions
  }
}

resource dbCpu 'Microsoft.Insights/metricAlerts@2018-03-01' = {
  name: '${namePrefix}-db-cpu'
  location: 'global'
  properties: {
    description: 'The database CPU has been over 90% for 30 minutes (B1ms may be too small).'
    severity: 3
    enabled: true
    scopes: [postgresId]
    evaluationFrequency: 'PT15M'
    windowSize: 'PT30M'
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [{ criterionType: 'StaticThresholdCriterion', name: 'cpu', metricName: 'cpu_percent', operator: 'GreaterThan', threshold: 90, timeAggregation: 'Average' }]
    }
    actions: actions
  }
}

// The worker logs "job_time_limit" when a job runs past its limit and is stopped (it would
// otherwise have kept the app awake). Someone should look at why.
resource stuckJob 'Microsoft.Insights/scheduledQueryRules@2023-03-15-preview' = {
  name: '${namePrefix}-job-time-limit'
  location: location
  properties: {
    description: 'A background job ran past its time limit and was stopped.'
    severity: 2
    enabled: true
    scopes: [workspaceId]
    evaluationFrequency: 'PT15M'
    windowSize: 'PT15M'
    criteria: {
      allOf: [
        {
          query: 'ContainerAppConsoleLogs_CL | where Log_s has "job_time_limit"'
          timeAggregation: 'Count'
          operator: 'GreaterThan'
          threshold: 0
          failingPeriods: { numberOfEvaluationPeriods: 1, minFailingPeriodsToAlert: 1 }
        }
      ]
    }
    actions: { actionGroups: [admins.id] }
  }
}
