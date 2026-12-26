@description('Azure region (must match your Azure for Students Allowed resource deployment regions policy).')
param location string = resourceGroup().location

@description('Base prefix for created Azure resources.')
@minLength(3)
@maxLength(24)
param namePrefix string = 'finproof'

@description('Full container image reference (default: free GitHub Container Registry image built from backend/Dockerfile).')
param containerImage string

@description('Optional registry server if pulling from a private registry (e.g. myregistry.azurecr.io or ghcr.io). Leave empty for public images.')
param registryServer string = ''

@description('Optional registry username when registryServer is set.')
param registryUsername string = ''

@secure()
@description('Optional registry password or read-only PAT when registryServer is set.')
param registryPassword string = ''

@description('Create an optional Azure Container Registry (Basic tier ~$5/month). Keep false to use free GHCR and preserve student credits.')
param enableAcr bool = false

@allowed([
  '0.5'
  '1.0'
  '2.0'
  '4.0'
])
@description('vCPU allocation per replica. Recommended baseline: 1.0 vCPU.')
param cpuCores string = '1.0'

@allowed([
  '1Gi'
  '2Gi'
  '4Gi'
  '8Gi'
])
@description('Memory allocation per replica (must match Container Apps valid CPU/memory pairs). Recommended baseline: 2Gi.')
param memorySize string = '2Gi'

@minValue(0)
@maxValue(3)
@description('Minimum replicas (0 enables scale-to-zero to eliminate idle cost).')
param minReplicas int = 0

@minValue(1)
@maxValue(5)
@description('Maximum replicas (keep 1 for baseline without Redis so in-memory rate limits stay consistent).')
param maxReplicas int = 1

@description('Explicit comma-separated CORS origins (must not contain "*").')
param allowedOrigins string = 'https://finproof-one.vercel.app'

@description('LLM provider mode. Baseline production default is "none" (zero API cost).')
@allowed([
  'none'
  'gemini'
])
param llmProvider string = 'none'

@description('Enable optional dense retrieval (experimental ML mode only).')
param enableDenseRetrieval bool = false

@description('Enable optional reranker (experimental ML mode only).')
param enableReranker bool = false

@description('Run demo seed on startup (keep false for existing Supabase DBs).')
param seedOnStart bool = false

@description('Storage backend: "supabase" for existing private bucket or "local" for ephemeral smoke tests.')
@allowed([
  'supabase'
  'local'
])
param storageBackend string = 'supabase'

@description('Supabase project URL (https://<ref>.supabase.co). Required when storageBackend == "supabase".')
param supabaseUrl string = ''

@description('Private Supabase bucket name.')
param supabaseBucket string = ''

@secure()
@description('PostgreSQL connection string (e.g. Supabase pooler URI). Never commit real values.')
param databaseUrl string

@secure()
@description('Supabase service role / secret key. Never commit real values.')
param supabaseServiceKey string = ''

@secure()
@description('Optional Redis URL for multi-replica rate limiting.')
param redisUrl string = ''

@secure()
@description('Optional Gemini API key (only used when llmProvider == "gemini").')
param llmApiKey string = ''

@description('Optional model identifier when llmProvider == "gemini".')
param llmModel string = 'gemini-3.5-flash-lite'

var appName = '${namePrefix}-api'
var envName = '${namePrefix}-env'
var lawName = '${namePrefix}-logs'
var acrName = toLower(replace('${namePrefix}${uniqueString(resourceGroup().id)}acr', '-', ''))

var baseSecrets = [
  {
    name: 'database-url'
    value: databaseUrl
  }
]

var supabaseSecrets = !empty(supabaseServiceKey) ? [
  {
    name: 'supabase-service-key'
    value: supabaseServiceKey
  }
] : []

var redisSecrets = !empty(redisUrl) ? [
  {
    name: 'redis-url'
    value: redisUrl
  }
] : []

var llmSecrets = !empty(llmApiKey) ? [
  {
    name: 'llm-api-key'
    value: llmApiKey
  }
] : []

var registrySecrets = (!empty(registryServer) && !empty(registryPassword)) ? [
  {
    name: 'registry-password'
    value: registryPassword
  }
] : []

var allSecrets = concat(baseSecrets, supabaseSecrets, redisSecrets, llmSecrets, registrySecrets)

var baseEnv = [
  {
    name: 'PORT'
    value: '10000'
  }
  {
    name: 'PYTHON_DOTENV_DISABLED'
    value: '1'
  }
  {
    name: 'TRUST_PROXY'
    value: 'true'
  }
  {
    name: 'ALLOWED_ORIGINS'
    value: allowedOrigins
  }
  {
    name: 'STORAGE_BACKEND'
    value: storageBackend
  }
  {
    name: 'MAX_UPLOAD_BYTES'
    value: '26214400'
  }
  {
    name: 'CALCULATION_MAX_DEPTH'
    value: '12'
  }
  {
    name: 'SEED_ON_START'
    value: string(seedOnStart)
  }
  {
    name: 'LLM_PROVIDER'
    value: llmProvider
  }
  {
    name: 'ENABLE_DENSE_RETRIEVAL'
    value: string(enableDenseRetrieval)
  }
  {
    name: 'ENABLE_RERANKER'
    value: string(enableReranker)
  }
  {
    name: 'DATABASE_URL'
    secretRef: 'database-url'
  }
]

var supabaseEnv = storageBackend == 'supabase' ? concat([
  {
    name: 'SUPABASE_URL'
    value: supabaseUrl
  }
  {
    name: 'SUPABASE_BUCKET'
    value: supabaseBucket
  }
], !empty(supabaseServiceKey) ? [
  {
    name: 'SUPABASE_SERVICE_KEY'
    secretRef: 'supabase-service-key'
  }
] : []) : []

var redisEnv = !empty(redisUrl) ? [
  {
    name: 'REDIS_URL'
    secretRef: 'redis-url'
  }
] : []

var llmEnv = llmProvider != 'none' ? concat([
  {
    name: 'LLM_MODEL'
    value: llmModel
  }
], !empty(llmApiKey) ? [
  {
    name: 'LLM_API_KEY'
    secretRef: 'llm-api-key'
  }
] : []) : []

resource logAnalytics 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: lawName
  location: location
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
  }
}

resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = if (enableAcr) {
  name: take(acrName, 50)
  location: location
  sku: {
    name: 'Basic'
  }
  properties: {
    adminUserEnabled: false
  }
}

resource containerAppEnv 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: envName
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logAnalytics.properties.customerId
        sharedKey: logAnalytics.listKeys().primarySharedKey
      }
    }
    workloadProfiles: [
      {
        name: 'Consumption'
        workloadProfileType: 'Consumption'
      }
    ]
  }
}

resource apiApp 'Microsoft.App/containerApps@2024-03-01' = {
  name: appName
  location: location
  properties: {
    managedEnvironmentId: containerAppEnv.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 10000
        transport: 'http'
        allowInsecure: false
      }
      secrets: allSecrets
      registries: (!empty(registryServer) && !empty(registryUsername) && !empty(registryPassword)) ? [
        {
          server: registryServer
          username: registryUsername
          passwordSecretRef: 'registry-password'
        }
      ] : []
    }
    template: {
      containers: [
        {
          name: 'finproof-api'
          image: containerImage
          resources: {
            cpu: json(cpuCores)
            memory: memorySize
          }
          env: concat(baseEnv, supabaseEnv, redisEnv, llmEnv)
          probes: [
            {
              type: 'Startup'
              httpGet: {
                path: '/health'
                port: 10000
              }
              initialDelaySeconds: 2
              periodSeconds: 5
              timeoutSeconds: 3
              failureThreshold: 12
            }
            {
              type: 'Liveness'
              httpGet: {
                path: '/health'
                port: 10000
              }
              initialDelaySeconds: 10
              periodSeconds: 30
              timeoutSeconds: 5
              failureThreshold: 3
            }
            {
              type: 'Readiness'
              httpGet: {
                path: '/health/ready'
                port: 10000
              }
              initialDelaySeconds: 10
              periodSeconds: 15
              timeoutSeconds: 5
              failureThreshold: 3
            }
          ]
        }
      ]
      scale: {
        minReplicas: minReplicas
        maxReplicas: maxReplicas
        rules: [
          {
            name: 'http-concurrency'
            http: {
              metadata: {
                concurrentRequests: '10'
              }
            }
          }
        ]
      }
    }
  }
}

output appUrl string = 'https://${apiApp.properties.configuration.ingress.fqdn}'
output containerAppName string = apiApp.name
output managedEnvironmentName string = containerAppEnv.name
output acrLoginServer string = enableAcr ? acr.properties.loginServer : ''
