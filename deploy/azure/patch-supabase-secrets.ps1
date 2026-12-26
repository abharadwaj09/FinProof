<#
.SYNOPSIS
  Securely add/update Supabase secrets and env vars on finproof-backend (Azure Express)
  via ARM REST PATCH (api-version=2025-07-01), omitting top-level `identity` and
  preserving all existing secrets and container settings in memory.

.NOTES
  - Never prints, logs, or writes secret values, access tokens, or payloads to disk or CLI args.
  - Aborts if a conflicting SystemAssigned identity is present or another deployment is in flight.
  - Does NOT modify registries, ACR pull tokens, image, ingress, scaling, resources, or DB schema.
#>
[CmdletBinding()]
param(
  [string]$SubscriptionId = "84090787-8831-4f8c-8ff3-2435ff97c618",
  [string]$ResourceGroup = "finproof-rg",
  [string]$AppName = "finproof-backend",
  [string]$ApiVersion = "2025-07-01",
  [string]$AzPath = "C:\Program Files\Microsoft SDKs\Azure\CLI2\wbin\az.cmd"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$VerbosePreference = "SilentlyContinue"
$DebugPreference = "SilentlyContinue"
$InformationPreference = "SilentlyContinue"

function ConvertFrom-SecureStringPlain {
  param([Parameter(Mandatory)][Security.SecureString]$Secure)
  $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure)
  try {
    return [Runtime.InteropServices.Marshal]::PtrToStringUni($bstr)
  } finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
  }
}

function Sanitize-ErrorText {
  param([string]$Text)
  if (-not $Text) { return "" }
  $clean = $Text -replace 'postgres(?:ql(?:\+psycopg)?)?://[^\s"''<>]+', '[REDACTED_DB_URI]'
  $clean = $clean -replace 'sb_secret_[^\s"''<>]+', '[REDACTED_KEY]'
  $clean = $clean -replace 'eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', '[REDACTED_JWT]'
  $clean = $clean -replace '(?i)Bearer\s+[^\s"''<>]+', 'Bearer [REDACTED]'
  return $clean
}

$baseUri = "https://management.azure.com/subscriptions/$SubscriptionId/resourceGroups/$ResourceGroup/providers/Microsoft.App/containerApps/$AppName"
$appUri = "${baseUri}?api-version=$ApiVersion"
$secretsUri = "${baseUri}/listSecrets?api-version=$ApiVersion"

$armToken = $null
$headers = $null
$listResp = $null
$secretMap = $null
$mergedSecrets = $null
$envMap = $null
$patchObj = $null
$patchJson = $null
$dbSecure = $null
$keySecure = $null
$dbPlain = $null
$keyPlain = $null
$afterToken = $null
$afterHeaders = $null

try {
  # 1. Acquire ARM token strictly in memory.
  $armToken = (& $AzPath account get-access-token --resource "https://management.azure.com/" --query accessToken -o tsv)
  if ($LASTEXITCODE -ne 0 -or -not $armToken) {
    throw "Failed to acquire ARM access token. Run 'az login' first."
  }
  $headers = @{
    Authorization = "Bearer $armToken"
    "Content-Type" = "application/json"
  }

  # 2. Read current metadata (no secret values returned by GET).
  $before = Invoke-RestMethod -Method Get -Uri $appUri -Headers $headers -TimeoutSec 60
  if ($before.properties.provisioningState -ne "Succeeded") {
    throw "Concurrency guard: provisioningState is '$($before.properties.provisioningState)' (expected 'Succeeded'). Wait for in-flight operations to complete."
  }

  $beforeIdentityType = $null
  if ($before.PSObject.Properties['identity'] -and $before.identity -and $before.identity.PSObject.Properties['type']) {
    $beforeIdentityType = [string]$before.identity.type
  }
  if ($beforeIdentityType -and $beforeIdentityType -ne "None") {
    throw "Express safety abort: identity.type is '$beforeIdentityType'. Remove SystemAssigned identity before patching secrets."
  }

  $beforeSecretNames = @($before.properties.configuration.secrets | ForEach-Object { [string]$_.name })
  $beforeImage = [string]$before.properties.template.containers[0].image
  $beforeRevision = [string]$before.properties.latestRevisionName
  $beforeIngress = $before.properties.configuration.ingress | ConvertTo-Json -Depth 6 -Compress
  $beforeRegistries = $before.properties.configuration.registries | ConvertTo-Json -Depth 6 -Compress
  $beforeScale = $before.properties.template.scale | ConvertTo-Json -Depth 6 -Compress
  $beforeResources = $before.properties.template.containers[0].resources | ConvertTo-Json -Depth 6 -Compress

  Write-Host "BEFORE: state=$($before.properties.provisioningState) identityType=$(if ($beforeIdentityType) { $beforeIdentityType } else { 'absent' })"
  Write-Host "BEFORE: secretNames=[$($beforeSecretNames -join ', ')] image=$beforeImage rev=$beforeRevision"

  # 3. Fetch existing secrets strictly in memory via POST listSecrets (values never displayed).
  $listResp = Invoke-RestMethod -Method Post -Uri $secretsUri -Headers $headers -TimeoutSec 60
  $secretMap = [ordered]@{}
  foreach ($s in @($listResp.value)) {
    if ($s.name) {
      $secretMap[[string]$s.name] = [ordered]@{ name = [string]$s.name; value = [string]$s.value }
    }
  }
  if (-not $secretMap.Contains('acr-pull-password')) {
    throw "Safety abort: existing 'acr-pull-password' secret was not returned by listSecrets."
  }
  Write-Host "Fetched $($secretMap.Count) existing secret(s) in memory (values hidden)."

  # 4. Collect Supabase credentials interactively (no plaintext CLI args, no temp files).
  $supabaseUrl = (Read-Host "Enter SUPABASE_URL (https://<ref>.supabase.co)").Trim().TrimEnd('/')
  if ($supabaseUrl -notmatch '^https://[A-Za-z0-9.-]+$') {
    throw "Invalid SUPABASE_URL format. Expected https://<host> without path or query."
  }
  $supabaseBucket = (Read-Host "Enter SUPABASE_BUCKET (private bucket name)").Trim()
  if ($supabaseBucket -notmatch '^[A-Za-z0-9_-]+$') {
    throw "Invalid SUPABASE_BUCKET format."
  }

  $dbSecure = Read-Host "Enter Supabase pooler DATABASE_URL (hidden)" -AsSecureString
  $keySecure = Read-Host "Enter SUPABASE_SERVICE_KEY (hidden)" -AsSecureString
  $dbPlain = (ConvertFrom-SecureStringPlain -Secure $dbSecure).Trim()
  $keyPlain = (ConvertFrom-SecureStringPlain -Secure $keySecure).Trim()
  if ($dbPlain -notmatch '^postgres(ql(\+psycopg)?)?://') {
    throw "DATABASE_URL must start with postgresql:// or postgres://."
  }
  if (-not $keyPlain) {
    throw "SUPABASE_SERVICE_KEY cannot be empty."
  }

  # 5. Merge secrets atomically (JSON Merge Patch replaces arrays wholesale).
  $secretMap['database-url'] = [ordered]@{ name = 'database-url'; value = $dbPlain }
  $secretMap['supabase-service-key'] = [ordered]@{ name = 'supabase-service-key'; value = $keyPlain }
  $mergedSecrets = @($secretMap.Values)

  # 6. Merge container env vars atomically while preserving container image/resources/probes.
  $container = $before.properties.template.containers[0]
  $envMap = [ordered]@{}
  foreach ($e in @($container.env)) {
    if ($e.PSObject.Properties['secretRef'] -and $e.secretRef) {
      $envMap[[string]$e.name] = [ordered]@{ name = [string]$e.name; secretRef = [string]$e.secretRef }
    } else {
      $envMap[[string]$e.name] = [ordered]@{ name = [string]$e.name; value = [string]$e.value }
    }
  }
  $envMap['STORAGE_BACKEND'] = [ordered]@{ name = 'STORAGE_BACKEND'; value = 'supabase' }
  $envMap['SEED_ON_START'] = [ordered]@{ name = 'SEED_ON_START'; value = 'false' }
  $envMap['SUPABASE_URL'] = [ordered]@{ name = 'SUPABASE_URL'; value = $supabaseUrl }
  $envMap['SUPABASE_BUCKET'] = [ordered]@{ name = 'SUPABASE_BUCKET'; value = $supabaseBucket }
  $envMap['DATABASE_URL'] = [ordered]@{ name = 'DATABASE_URL'; secretRef = 'database-url' }
  $envMap['SUPABASE_SERVICE_KEY'] = [ordered]@{ name = 'SUPABASE_SERVICE_KEY'; secretRef = 'supabase-service-key' }

  $patchedContainer = [ordered]@{
    name = $container.name
    image = $container.image
    resources = $container.resources
    env = @($envMap.Values)
  }
  if ($container.PSObject.Properties['probes'] -and $container.probes) {
    $patchedContainer['probes'] = $container.probes
  }

  # 7. Construct JSON Merge Patch body — EXPLICITLY OMIT top-level `identity`.
  $patchObj = [ordered]@{
    properties = [ordered]@{
      configuration = [ordered]@{
        secrets = $mergedSecrets
      }
      template = [ordered]@{
        containers = @($patchedContainer)
      }
    }
  }
  if ($patchObj.Contains('identity')) {
    throw "Safety abort: top-level identity must never be present in Express PATCH body."
  }

  Write-Host "Sending atomic ARM REST PATCH ($ApiVersion) WITHOUT top-level identity..."
  Write-Host "Merged secret names: [$(($mergedSecrets | ForEach-Object { $_.name }) -join ', ')]"
  $patchJson = $patchObj | ConvertTo-Json -Depth 15 -Compress

  try {
    $null = Invoke-RestMethod -Method Patch -Uri $appUri -Headers $headers -Body $patchJson -TimeoutSec 120
  } catch {
    $status = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { -1 }
    $detail = if ($_.ErrorDetails -and $_.ErrorDetails.Message) { $_.ErrorDetails.Message } else { $_.Exception.Message }
    Write-Error "ARM PATCH REJECTED (HTTP $status): $(Sanitize-ErrorText $detail)"
    exit 1
  }

  # 8. Re-fetch metadata and verify nothing unintended changed.
  $afterToken = (& $AzPath account get-access-token --resource "https://management.azure.com/" --query accessToken -o tsv)
  $afterHeaders = @{ Authorization = "Bearer $afterToken" }
  $after = Invoke-RestMethod -Method Get -Uri $appUri -Headers $afterHeaders -TimeoutSec 60

  $afterIdentityType = if ($after.PSObject.Properties['identity'] -and $after.identity -and $after.identity.PSObject.Properties['type']) { [string]$after.identity.type } else { 'absent' }
  $afterSecretNames = @($after.properties.configuration.secrets | ForEach-Object { [string]$_.name })
  $afterImage = [string]$after.properties.template.containers[0].image
  $afterIngress = $after.properties.configuration.ingress | ConvertTo-Json -Depth 6 -Compress
  $afterRegistries = $after.properties.configuration.registries | ConvertTo-Json -Depth 6 -Compress
  $afterScale = $after.properties.template.scale | ConvertTo-Json -Depth 6 -Compress
  $afterResources = $after.properties.template.containers[0].resources | ConvertTo-Json -Depth 6 -Compress

  $missingSecrets = @($beforeSecretNames | Where-Object { $afterSecretNames -notcontains $_ })
  Write-Host "AFTER: state=$($after.properties.provisioningState) identityType=$afterIdentityType"
  Write-Host "AFTER: secretNames=[$($afterSecretNames -join ', ')] missingPriorSecrets=$($missingSecrets.Count)"
  Write-Host "AFTER: imageUnchanged=$($afterImage -eq $beforeImage) registriesUnchanged=$($afterRegistries -eq $beforeRegistries)"
  Write-Host "AFTER: ingressUnchanged=$($afterIngress -eq $beforeIngress) scaleUnchanged=$($afterScale -eq $beforeScale) resourcesUnchanged=$($afterResources -eq $beforeResources)"
  if ($missingSecrets.Count -gt 0) {
    throw "Post-check warning: missing prior secret(s): $($missingSecrets -join ', ')"
  }
} finally {
  $armToken = $null
  $afterToken = $null
  $headers = $null
  $afterHeaders = $null
  $listResp = $null
  $secretMap = $null
  $mergedSecrets = $null
  $envMap = $null
  $patchObj = $null
  $patchJson = $null
  $dbPlain = $null
  $keyPlain = $null
  if ($dbSecure) { $dbSecure.Dispose() }
  if ($keySecure) { $keySecure.Dispose() }
}
