param location string = resourceGroup().location
param sqlAdminLogin string = 'sqladminuser'
@secure()
param sqlAdminPassword string

var suffix = uniqueString(resourceGroup().id)
var sqlServerName = 'sqlexcel2sql${suffix}'
var dbName = 'exceldb'

//
// SQL Server + Database
//


resource sqlServer 'Microsoft.Sql/servers@2022-05-01-preview' = {
  name: sqlServerName
  location: location
  properties: {
    administratorLogin: sqlAdminLogin
    administratorLoginPassword: sqlAdminPassword
    version: '12.0'
  }
}

resource sqlDb 'Microsoft.Sql/servers/databases@2022-05-01-preview' = {
  name: dbName
  parent: sqlServer
  location: location
  sku: {
    name: 'Basic'
  }
  properties: {}
}

resource firewallRule 'Microsoft.Sql/servers/firewallRules@2022-05-01-preview' = {
  name: 'AllowAzure'
  parent: sqlServer
  properties: {
    startIpAddress: '0.0.0.0'
    endIpAddress: '0.0.0.0'
  }
}

//
// Outputs
//
output sqlServerFQDN string = sqlServer.properties.fullyQualifiedDomainName
output sqlDatabaseName string = sqlDb.name
output sqlAdminLogin string = sqlServer.properties.administratorLogin
