@description('Region of the existing Container Apps environment and app (policy-approved: uaenorth).')
param location string = 'uaenorth'

@description('Name of the existing Container Apps managed environment.')
param existingEnvironmentName string = 'finproof-env'

@description('Name of the existing Container App to update in place.')
param containerAppName string = 'finproof-backend'

@description('Name of the existing Azure Container Registry (reused; never recreated).')
param existingAcrName string = 'finproofacr'

@description('Resource group of the existing Azure Container Registry.')
param existingAcrResourceGroup string = resourceGroup().name

@description('Versioned FinProof backend image pushed to the existing ACR (use login server discovered via az acr show).')
param containerImage string

@allowed([
  '0.25'
  '0.5'
  '1.0'
  '2.0'
])
@description('vCPU allocation per replica. Sparse baseline: 1.0 vCPU.')
param cpuCores string = '1.0'

@allowed([
  '0.5Gi'
  '1Gi'
  '2Gi'
  '4Gi'
])
@description('Memory allocation per replica (must match Container Apps Consumption pair). Sparse baseline: 2Gi.')
param memorySize string = '2Gi'

@minValue(0)
@maxValue(1)
@description('Minimum replicas (0 enables scale-to-zero to eliminate idle cost).')
param minReplicas int = 0

@minValue(1)
@maxValue(2)
@description('Maximum replicas (keep 1 without Redis so in-memory rate limits remain consistent).')
param maxReplicas int = 1

@minValue(1)
@maxValue(50)
@description('Conservative HTTP concurrency scaling rule threshold.')
param httpConcurrentRequests int = 5

@description('Explicit comma-separated CORS origins (must not contain "*").')
param allowedOrigins string = 'https://finproof-one.vercel.app'

@allowed([
  'none'
  'gemini'
])
@description('LLM provider mode. Baseline default is "none" (zero API cost).')
param llmProvider string = 'none'

@description('Enable optional dense retrieval (experimental ML mode only; default false).')
param enableDenseRetrieval bool = false

@description('Enable optional reranker (experimental ML mode only; default false).')
param enableReranker bool = false

@description('Keep false for existing Supabase DBs to avoid startup seeding writes.')
param seedOnStart bool = false

@allowed([
  'supabase'
  'local'
])
@description('Storage backend: "supabase" (existing private bucket) or "local" (ephemeral test only).')
param storageBackend string = 'supabase'

@description('Supabase project URL (https://<ref>.supabase.co).')
param supabaseUrl string = ''

@description('Private Supabase bucket name.')
param supabaseBucket string = ''

@secure()
@description('PostgreSQL connection string (Supabase pooler URI). Never commit real values.')
param databaseUrl string

@secure()
@description('Supabase service role / secret key. Never commit real values.')
param supabaseServiceKey string = ''

@secure()
@description('Optional Redis URL for multi-replica rate limiting.')
param redisUrl string = ''

@description('Optional ACR repository-scoped pull token username (required on Express environments where system-assigned registry identity is unsupported).')
param registryUsername string = ''

@secure()
@description('Optional ACR repository-scoped pull token password. Never commit real values.')
param registryPassword string = ''

@secure()
@description('Optional Gemini API key (only used when llmProvider == "gemini").')
param llmApiKey string = ''

@description('Optional model identifier when llmProvider == "gemini".')
param llmModel string = 'gemini-3.5-flash-lite'

// Reuse existing resources — do NOT create Log Analytics, ACR, or Managed Environment.
resource existingEnv 'Microsoft.App/managedEnvironments@2024-03-01' existing = {
  name: existingEnvironmentName
}

resource existingAcr 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = {
  name: existingAcrName
  scope: resourceGroup(existingAcrResourceGroup)
}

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

var registrySecrets = (!empty(registryUsername) && !empty(registryPassword)) ? [
  {
    name: 'acr-pull-password'
    value: registryPassword
  }
] : []

var allSecrets = concat(baseSecrets, supabaseSecrets, redisSecrets, llmSecrets, registrySecrets)

var baseEnv = [
  { name: 'PORT', value: '10000' }
  { name: 'PYTHON_DOTENV_DISABLED', value: '1' }
  { name: 'TRUST_PROXY', value: 'true' }
  { name: 'ALLOWED_ORIGINS', value: allowedOrigins }
  { name: 'STORAGE_BACKEND', value: storageBackend }
  { name: 'MAX_UPLOAD_BYTES', value: '26214400' }
  { name: 'CALCULATION_MAX_DEPTH', value: '12' }
  { name: 'SEED_ON_START', value: string(seedOnStart) }
  { name: 'LLM_PROVIDER', value: llmProvider }
  { name: 'ENABLE_DENSE_RETRIEVAL', value: string(enableDenseRetrieval) }
  { name: 'ENABLE_RERANKER', value: string(enableReranker) }
  { name: 'DATABASE_URL', secretRef: 'database-url' }
]

var supabaseEnv = storageBackend == 'supabase' ? concat([
  { name: 'SUPABASE_URL', value: supabaseUrl }
  { name: 'SUPABASE_BUCKET', value: supabaseBucket }
], !empty(supabaseServiceKey) ? [
  { name: 'SUPABASE_SERVICE_KEY', secretRef: 'supabase-service-key' }
] : []) : []

var redisEnv = !empty(redisUrl) ? [
  { name: 'REDIS_URL', secretRef: 'redis-url' }
] : []

var llmEnv = llmProvider != 'none' ? concat([
  { name: 'LLM_MODEL', value: llmModel }
], !empty(llmApiKey) ? [
  { name: 'LLM_API_KEY', secretRef: 'llm-api-key' }
] : []) : []

// Update existing finproof-backend in place.
// Express environments do not support system-assigned identity for ACR pull
// (ExpressRegistrySystemIdentityNotSupported); use a least-privilege read-only
// ACR repository-scoped pull token while keeping adminUserEnabled=false.
resource finproofBackend 'Microsoft.App/containerApps@2024-03-01' = {
  name: containerAppName
  location: location
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    managedEnvironmentId: existingEnv.id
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
      registries: (!empty(registryUsername) && !empty(registryPassword)) ? [
        {
          server: existingAcr.properties.loginServer
          username: registryUsername
          passwordSecretRef: 'acr-pull-password'
        }
      ] : []
    }
    template: {
      containers: [
        {
          name: containerAppName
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
              initialDelaySeconds: 15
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
                concurrentRequests: string(httpConcurrentRequests)
              }
            }
          }
        ]
      }
    }
  }
}

output appUrl string = 'https://${finproofBackend.properties.configuration.ingress.fqdn}'
output containerAppName string = finproofBackend.name
output acrLoginServer string = existingAcr.properties.loginServer
output principalId string = finproofBackend.identity.principalId
