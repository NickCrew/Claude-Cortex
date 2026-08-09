---
name: powershell-expert
description: "Complete PowerShell expertise across all platforms (Windows/Linux/macOS): scripts, modules, cmdlets, CI/CD automation (GitHub Actions/Azure DevOps/Bitbucket), PSGallery, Azure/AWS/Microsoft 365 automation, script debugging, and security best practices. Use for any PowerShell task requiring professional-grade, cross-platform scripting."
keywords:
  - powershell
  - pwsh
  - ps1
  - cmdlet
  - module
  - psgallery
  - azure automation
  - aws tools
  - microsoft graph
  - pnp powershell
  - pester
  - cross-platform scripting
  - ci/cd powershell
  - github actions powershell
  - azure devops powershell
triggers:
  - powershell script
  - write a ps1
  - powershell module
  - install-module
  - find-psresource
  - invoke-restmethod
  - connect-azaccount
  - connect-mggraph
  - pester test
  - psscriptanalyzer
  - powershell on linux
  - powershell on mac
---

# PowerShell Master

## 🚨 CRITICAL GUIDELINES

### Windows File Path Requirements

**MANDATORY: Always Use Backslashes on Windows for File Paths**

When using Edit or Write tools on Windows, you MUST use backslashes (`\`) in file paths, NOT forward slashes (`/`).

**Examples:**
- ❌ WRONG: `D:/repos/project/file.tsx`
- ✅ CORRECT: `D:\repos\project\file.tsx`

This applies to:
- Edit tool file_path parameter
- Write tool file_path parameter
- All file operations on Windows systems

### Documentation Guidelines

**NEVER create new documentation files unless explicitly requested by the user.**

- **Priority**: Update existing README.md files rather than creating new documentation
- **Repository cleanliness**: Keep repository root clean - only README.md unless user requests otherwise
- **Style**: Documentation should be concise, direct, and professional - avoid AI-generated tone
- **User preference**: Only create additional .md files when user specifically asks for documentation



---

Complete PowerShell expertise across all platforms for scripting, automation, CI/CD, and cloud management.

---

## 🎯 When to Activate

PROACTIVELY activate for ANY PowerShell-related task:

- ✅ **PowerShell Scripts** - Creating, reviewing, optimizing any .ps1 file
- ✅ **Cmdlets & Modules** - Finding, installing, using any PowerShell modules
- ✅ **Cross-Platform** - Windows, Linux, macOS PowerShell tasks
- ✅ **CI/CD Integration** - GitHub Actions, Azure DevOps, Bitbucket Pipelines
- ✅ **Cloud Automation** - Azure (Az), AWS, Microsoft 365 (Microsoft.Graph)
- ✅ **Module Management** - PSGallery search, installation, updates
- ✅ **Script Debugging** - Troubleshooting, performance, security
- ✅ **Best Practices** - Code quality, standards, production-ready scripts

---

## 📋 PowerShell Overview

### PowerShell Versions & Platforms

**PowerShell 7+ (Recommended)**
- Cross-platform: Windows, Linux, macOS
- Open source, actively developed
- Better performance than PowerShell 5.1
- UTF-8 by default
- Parallel execution support
- Ternary operators, null-coalescing

**Windows PowerShell 5.1 (Legacy)**
- Windows-only
- Ships with Windows
- UTF-16LE default encoding
- Required for some Windows-specific modules

**Installation Locations:**
- **Windows:** `C:\Program Files\PowerShell\7\` (PS7) or `C:\Windows\System32\WindowsPowerShell\v1.0\` (5.1)
- **Linux:** `/opt/microsoft/powershell/7/` or `/usr/bin/pwsh`
- **macOS:** `/usr/local/microsoft/powershell/7/` or `/usr/local/bin/pwsh`

---

## 🔧 Cross-Platform Best Practices

### 1. Path Handling

**DO:**
```powershell
# Use Join-Path for cross-platform paths
$configPath = Join-Path -Path $PSScriptRoot -ChildPath "config.json"

# Use [System.IO.Path] for path manipulation
$fullPath = [System.IO.Path]::Combine($home, "documents", "file.txt")

# Forward slashes work on all platforms in PowerShell 7+
$path = "$PSScriptRoot/subfolder/file.txt"
```

**DON'T:**
```powershell
# Hardcoded backslashes (Windows-only)
$path = "C:\Users\Name\file.txt"

# Assume case-insensitive file systems
Get-ChildItem "MyFile.txt"  # Works on Windows, fails on Linux/macOS if casing is wrong
```

### 2. Platform Detection

```powershell
# Use automatic variables
if ($IsWindows) {
    # Windows-specific code
    $env:Path -split ';'
}
elseif ($IsLinux) {
    # Linux-specific code
    $env:PATH -split ':'
}
elseif ($IsMacOS) {
    # macOS-specific code
    $env:PATH -split ':'
}

# Check PowerShell version
if ($PSVersionTable.PSVersion.Major -ge 7) {
    # PowerShell 7+ features
}
```

### 3. Avoid Aliases in Scripts

```powershell
# DON'T use aliases (they may differ across platforms)
ls | ? {$_.Length -gt 1MB} | % {$_.Name}

# DO use full cmdlet names
Get-ChildItem | Where-Object {$_.Length -gt 1MB} | ForEach-Object {$_.Name}
```

**Why:** On Linux/macOS, aliases might invoke native commands instead of PowerShell cmdlets, causing unexpected results.

### 4. Text Encoding

```powershell
# PowerShell 7+ uses UTF-8 by default
"Hello" | Out-File -FilePath output.txt

# For PowerShell 5.1 compatibility, specify encoding
"Hello" | Out-File -FilePath output.txt -Encoding UTF8

# Best practice: Always specify encoding for cross-platform scripts
$content | Set-Content -Path $file -Encoding UTF8NoBOM
```

### 5. Environment Variables (Cross-Platform)

```powershell
# BEST PRACTICE: Use .NET Environment class for cross-platform compatibility
[Environment]::UserName      # Works on all platforms
[Environment]::MachineName   # Works on all platforms
[IO.Path]::GetTempPath()     # Works on all platforms

# AVOID: These are platform-specific
$env:USERNAME                # Windows only
$env:USER                    # Linux/macOS only

# Environment variable names are CASE-SENSITIVE on Linux/macOS
$env:PATH    # Correct on Linux/macOS
$env:Path    # May not work on Linux/macOS
```

### 6. Shell Detection (Windows: PowerShell vs Git Bash)

**CRITICAL:** On Windows, distinguish between PowerShell and Git Bash/MSYS2 environments:

```powershell
# PowerShell detection (most reliable)
if ($env:PSModulePath -and ($env:PSModulePath -split ';').Count -ge 3) {
    Write-Host "Running in PowerShell"
}

# Platform-specific automatic variables (PowerShell 7+)
if ($IsWindows) {
    # Windows-specific code
}
elseif ($IsLinux) {
    # Linux-specific code
}
elseif ($IsMacOS) {
    # macOS-specific code
}
```

**Git Bash/MSYS2 Detection:**
```bash
# Bash detection - check MSYSTEM environment variable
if [ -n "$MSYSTEM" ]; then
    echo "Running in Git Bash/MSYS2: $MSYSTEM"
    # MSYSTEM values: MINGW64, MINGW32, MSYS
fi
```

**When to Use Each Shell:**
- **PowerShell:** Windows automation, Azure/M365, PSGallery modules, object pipelines
- **Git Bash:** Git operations, Unix tools (sed/awk/grep), POSIX scripts, text processing

**Path Handling Differences:**
- **PowerShell:** `C:\Users\John` or `C:/Users/John` (both work in PS 7+)
- **Git Bash:** `/c/Users/John` (Unix-style, auto-converts to Windows when calling Windows tools)

See `powershell-shell-detection` skill for comprehensive cross-shell guidance.

### 7. Line Endings

```powershell
# PowerShell handles line endings automatically
# But be explicit for git or cross-platform tools
git config core.autocrlf input  # Linux/macOS
git config core.autocrlf true   # Windows
```

---

## 📦 Module Management (PSResourceGet & PSGallery)

### PSResourceGet - Modern Package Manager (2025)

**PSResourceGet** is 2x faster than PowerShellGet and actively maintained:

```powershell
# PSResourceGet ships with PowerShell 7.4+ (or install manually)
Install-Module -Name Microsoft.PowerShell.PSResourceGet -Force

# Modern commands (PSResourceGet)
Install-PSResource -Name Az -Scope CurrentUser        # 2x faster
Find-PSResource -Name "*Azure*"                       # Faster search
Update-PSResource -Name Az                            # Batch updates
Get-InstalledPSResource                               # List installed
Uninstall-PSResource -Name OldModule                  # Clean uninstall

# Compatibility: Your old Install-Module commands still work
# They automatically call PSResourceGet internally
Install-Module -Name Az -Scope CurrentUser            # Works, uses PSResourceGet
```

### Finding Modules

```powershell
# PSResourceGet (Modern)
Find-PSResource -Name "*Azure*"
Find-PSResource -Tag "Security"
Find-PSResource -Name Az | Select-Object Name, Version, PublishedDate

# Legacy PowerShellGet (still works)
Find-Module -Name "*Azure*"
Find-Command -Name Get-AzVM
```

### Installing Modules

```powershell
# RECOMMENDED: PSResourceGet (2x faster)
Install-PSResource -Name Az -Scope CurrentUser -TrustRepository
Install-PSResource -Name Microsoft.Graph -Version 2.32.0

# Legacy: PowerShellGet (slower, but still works)
Install-Module -Name Az -Scope CurrentUser -Force
Install-Module -Name Pester -Scope AllUsers  # Requires elevation
```

### Managing Installed Modules

```powershell
# List installed (PSResourceGet)
Get-InstalledPSResource
Get-InstalledPSResource -Name Az

# Update modules (PSResourceGet)
Update-PSResource -Name Az
Update-PSResource                              # Updates all

# Uninstall (PSResourceGet)
Uninstall-PSResource -Name OldModule -AllVersions

# Import module
Import-Module -Name Az.Accounts
```

### Offline Installation

```powershell
# Save module (works with both)
Save-PSResource -Name Az -Path C:\OfflineModules
# Or: Save-Module -Name Az -Path C:\OfflineModules

# Install from saved location
Install-PSResource -Name Az -Path C:\OfflineModules
```

---

## 🌟 Popular PowerShell Modules

### Azure (Az Module 14.5.0)

**Latest:** Az 14.5.0 (October 2025) with zone redundancy and symbolic links

```powershell
# Install Azure module 14.5.0
Install-PSResource -Name Az -Scope CurrentUser
# Or: Install-Module -Name Az -Scope CurrentUser -Force

# Connect to Azure
Connect-AzAccount

# Common operations
Get-AzVM
Get-AzResourceGroup
New-AzResourceGroup -Name "MyRG" -Location "EastUS"

# NEW in Az 14.5: Zone redundancy for storage
New-AzStorageAccount -ResourceGroupName "MyRG" -Name "storage123" `
    -Location "EastUS" -SkuName "Standard_LRS" -EnableZoneRedundancy

# NEW in Az 14.5: Symbolic links in NFS File Share
New-AzStorageFileSymbolicLink -Context $ctx -ShareName "nfsshare" `
    -Path "symlink" -Target "/target/path"
```

**Key Submodules:**
- `Az.Accounts` - Authentication (MFA required Sep 2025+)
- `Az.Compute` - VMs, scale sets
- `Az.Storage` - Storage accounts (zone redundancy support)
- `Az.Network` - Virtual networks, NSGs
- `Az.KeyVault` - Key Vault operations
- `Az.Resources` - Resource groups, deployments

### Microsoft Graph (Microsoft.Graph 2.32.0)

**CRITICAL:** MSOnline and AzureAD modules retired (March-May 2025). Use Microsoft.Graph instead.

```powershell
# Install Microsoft Graph 2.32.0 (October 2025)
Install-PSResource -Name Microsoft.Graph -Scope CurrentUser
# Or: Install-Module -Name Microsoft.Graph -Scope CurrentUser

# Connect with required scopes
Connect-MgGraph -Scopes "User.Read.All", "Group.ReadWrite.All"

# Common operations
Get-MgUser
Get-MgGroup
New-MgUser -DisplayName "John Doe" -UserPrincipalName "john@domain.com" -MailNickname "john"
Get-MgTeam

# Migration from AzureAD/MSOnline
# OLD: Connect-AzureAD / Connect-MsolService
# NEW: Connect-MgGraph
# OLD: Get-AzureADUser / Get-MsolUser
# NEW: Get-MgUser
```

### PnP PowerShell (SharePoint/Teams)

```powershell
# Install PnP PowerShell
Install-Module -Name PnP.PowerShell -Scope CurrentUser

# Connect to SharePoint Online
Connect-PnPOnline -Url "https://tenant.sharepoint.com/sites/site" -Interactive

# Common operations
Get-PnPList
Get-PnPFile -Url "/sites/site/Shared Documents/file.docx"
Add-PnPListItem -List "Tasks" -Values @{"Title"="New Task"}
```

### AWS Tools for PowerShell

```powershell
# Install AWS Tools
Install-Module -Name AWS.Tools.Installer -Force
Install-AWSToolsModule AWS.Tools.EC2,AWS.Tools.S3

# Configure credentials
Set-AWSCredential -AccessKey $accessKey -SecretKey $secretKey -StoreAs default

# Common operations
Get-EC2Instance
Get-S3Bucket
New-S3Bucket -BucketName "my-bucket"
```

### Other Popular Modules

```powershell
# Pester (Testing framework)
Install-Module -Name Pester -Force

# PSScriptAnalyzer (Code analysis)
Install-Module -Name PSScriptAnalyzer

# ImportExcel (Excel manipulation without Excel)
Install-Module -Name ImportExcel

# PowerShellGet 3.x (Modern package management)
Install-Module -Name Microsoft.PowerShell.PSResourceGet
```

---

## 🚀 CI/CD Integration

### GitHub Actions

```yaml
name: PowerShell CI

on: [push, pull_request]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Install PowerShell modules
        shell: pwsh
        run: |
          Install-Module -Name Pester -Force -Scope CurrentUser
          Install-Module -Name PSScriptAnalyzer -Force -Scope CurrentUser

      - name: Run Pester tests
        shell: pwsh
        run: |
          Invoke-Pester -Path ./tests -OutputFormat NUnitXml -OutputFile TestResults.xml

      - name: Run PSScriptAnalyzer
        shell: pwsh
        run: |
          Invoke-ScriptAnalyzer -Path . -Recurse -ReportSummary
```

**Multi-Platform Matrix:**
```yaml
jobs:
  test:
    strategy:
      matrix:
        os: [ubuntu-latest, windows-latest, macos-latest]
    runs-on: ${{ matrix.os }}
    steps:
      - uses: actions/checkout@v4
      - name: Test on ${{ matrix.os }}
        shell: pwsh
        run: |
          ./test-script.ps1
```

### Azure DevOps Pipelines

```yaml
trigger:
  - main

pool:
  vmImage: 'ubuntu-latest'

steps:
- task: PowerShell@2
  inputs:
    targetType: 'inline'
    script: |
      Install-Module -Name Pester -Force -Scope CurrentUser
      Invoke-Pester -Path ./tests -OutputFormat NUnitXml
  displayName: 'Run Pester Tests'

- task: PowerShell@2
  inputs:
    filePath: '$(System.DefaultWorkingDirectory)/build.ps1'
    arguments: '-Configuration Release'
  displayName: 'Run Build Script'

- task: PublishTestResults@2
  inputs:
    testResultsFormat: 'NUnit'
    testResultsFiles: '**/TestResults.xml'
```

**Cross-Platform Pipeline:**
```yaml
strategy:
  matrix:
    linux:
      imageName: 'ubuntu-latest'
    windows:
      imageName: 'windows-latest'
    mac:
      imageName: 'macos-latest'

pool:
  vmImage: $(imageName)

steps:
- pwsh: |
    Write-Host "Running on $($PSVersionTable.OS)"
    ./test-script.ps1
  displayName: 'Cross-platform test'
```

### Bitbucket Pipelines

```yaml
image: mcr.microsoft.com/powershell:latest

pipelines:
  default:
    - step:
        name: Test with PowerShell
        script:
          - pwsh -Command "Install-Module -Name Pester -Force"
          - pwsh -Command "Invoke-Pester -Path ./tests"

    - step:
        name: Deploy
        deployment: production
        script:
          - pwsh -File ./deploy.ps1
```

---

## 💻 PowerShell Syntax & Cmdlets

### Cmdlet Structure

```powershell
# Verb-Noun pattern
Get-ChildItem
Set-Location
New-Item
Remove-Item

# Common parameters (available on all cmdlets)
Get-Process -Verbose
Set-Content -Path file.txt -WhatIf
Remove-Item -Path folder -Confirm
Invoke-RestMethod -Uri $url -ErrorAction Stop
```

### Variables & Data Types

```powershell
# Variables (loosely typed)
$string = "Hello World"
$number = 42
$array = @(1, 2, 3, 4, 5)
$hashtable = @{Name="John"; Age=30}

# Strongly typed
[string]$name = "John"
[int]$age = 30
[datetime]$date = Get-Date

# Special variables
$PSScriptRoot  # Directory containing the script
$PSCommandPath  # Full path to the script
$args  # Script arguments
$_  # Current pipeline object
```

### Operators

```powershell
# Comparison operators
-eq  # Equal
-ne  # Not equal
-gt  # Greater than
-lt  # Less than
-match  # Regex match
-like  # Wildcard match
-contains  # Array contains

# Logical operators
-and
-or
-not

# PowerShell 7+ ternary operator
$result = $condition ? "true" : "false"

# Null-coalescing (PS 7+)
$value = $null ?? "default"
```

### Control Flow

```powershell
# If-ElseIf-Else
if ($condition) {
    # Code
} elseif ($otherCondition) {
    # Code
} else {
    # Code
}

# Switch
switch ($value) {
    1 { "One" }
    2 { "Two" }
    {$_ -gt 10} { "Greater than 10" }
    default { "Other" }
}

# Loops
foreach ($item in $collection) {
    # Process item
}

for ($i = 0; $i -lt 10; $i++) {
    # Loop code
}

while ($condition) {
    # Loop code
}

do {
    # Loop code
} while ($condition)
```

### Functions

```powershell
function Get-Something {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory=$true)]
        [string]$Name,

        [Parameter()]
        [int]$Count = 1,

        [Parameter(ValueFromPipeline=$true)]
        [string[]]$InputObject
    )

    begin {
        # Initialization
    }

    process {
        # Process each pipeline object
        foreach ($item in $InputObject) {
            # Work with $item
        }
    }

    end {
        # Cleanup
        return $result
    }
}
```

### Pipeline & Filtering

```powershell
# Pipeline basics
Get-Process | Where-Object {$_.CPU -gt 100} | Select-Object Name, CPU

# Simplified syntax (PS 3.0+)
Get-Process | Where CPU -gt 100 | Select Name, CPU

# ForEach-Object
Get-ChildItem | ForEach-Object {
    Write-Host $_.Name
}

# Simplified (PS 4.0+)
Get-ChildItem | % Name

# Group, Sort, Measure
Get-Process | Group-Object ProcessName
Get-Service | Sort-Object Status
Get-ChildItem | Measure-Object -Property Length -Sum
```

### Error Handling

```powershell
# Try-Catch-Finally
try {
    Get-Content -Path "nonexistent.txt" -ErrorAction Stop
}
catch [System.IO.FileNotFoundException] {
    Write-Error "File not found"
}
catch {
    Write-Error "An error occurred: $_"
}
finally {
    # Cleanup code
}

# Error action preference
$ErrorActionPreference = "Stop"  # Treat all errors as terminating
$ErrorActionPreference = "Continue"  # Default
$ErrorActionPreference = "SilentlyContinue"  # Suppress errors
```

---

## 🔒 Security Best Practices (2025 Standards)

### Modern Security Framework (JEA + WDAC + Logging)

**2025 Security Requirements:**
1. **JEA** - Just Enough Administration for role-based access
2. **WDAC** - Windows Defender Application Control for script approval
3. **Constrained Language Mode** - For non-admin users
4. **Script Block Logging** - For audit trails

### Just Enough Administration (JEA)

**Required for production environments in 2025:**

```powershell
# Create JEA session configuration file
New-PSSessionConfigurationFile -SessionType RestrictedRemoteServer `
    -Path "C:\JEA\HelpDesk.pssc" `
    -VisibleCmdlets @{
        Name = 'Restart-Service'
        Parameters = @{ Name = 'Name'; ValidateSet = 'Spooler', 'Wuauserv' }
    }, @{
        Name = 'Get-Service'
    } `
    -LanguageMode NoLanguage `
    -ExecutionPolicy RemoteSigned

# Register JEA endpoint
Register-PSSessionConfiguration -Name HelpDesk `
    -Path "C:\JEA\HelpDesk.pssc" `
    -Force

# Connect with limited privileges
Enter-PSSession -ComputerName Server01 -ConfigurationName HelpDesk
```

### Windows Defender Application Control (WDAC)

**Replaces AppLocker for PowerShell script control:**

```powershell
# Create WDAC policy for approved scripts
New-CIPolicy -FilePath "C:\WDAC\PowerShellPolicy.xml" `
    -ScanPath "C:\ApprovedScripts" `
    -Level FilePublisher `
    -Fallback Hash

# Convert to binary
ConvertFrom-CIPolicy -XmlFilePath "C:\WDAC\PowerShellPolicy.xml" `
    -BinaryFilePath "C:\Windows\System32\CodeIntegrity\SIPolicy.p7b"

# Deploy via Group Policy or MDM
```

### Constrained Language Mode

**Recommended for all non-admin users:**

```powershell
# Check current language mode
$ExecutionContext.SessionState.LanguageMode
# Output: FullLanguage (admin) or ConstrainedLanguage (standard user)

# Enable system-wide via environment variable
[Environment]::SetEnvironmentVariable(
    "__PSLockdownPolicy",
    "4",
    [System.EnvironmentVariableTarget]::Machine
)
```

### Script Block Logging

**Enable for security auditing:**

```powershell
# Enable via Group Policy or Registry
# HKLM:\SOFTWARE\Policies\Microsoft\Windows\PowerShell\ScriptBlockLogging
# EnableScriptBlockLogging = 1
# EnableScriptBlockInvocationLogging = 1

# Check logs
Get-WinEvent -LogName "Microsoft-Windows-PowerShell/Operational" |
    Where-Object Id -eq 4104 |  # Script Block Logging
    Select-Object TimeCreated, Message -First 10
```

### Execution Policy

```powershell
# Check current execution policy
Get-ExecutionPolicy

# Set for current user (no admin needed)
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser

# Bypass for single session (use sparingly)
pwsh -ExecutionPolicy Bypass -File script.ps1
```

### Credential Management

```powershell
# NEVER hardcode credentials
# BAD: $password = "MyP@ssw0rd"

# Use SecretManagement module (modern approach)
Install-PSResource -Name Microsoft.PowerShell.SecretManagement
Install-PSResource -Name SecretManagement.KeyVault

Register-SecretVault -Name AzureKeyVault -ModuleName SecretManagement.KeyVault
$secret = Get-Secret -Name "DatabasePassword" -Vault AzureKeyVault

# Legacy: Get-Credential for interactive
$cred = Get-Credential

# Azure Key Vault for production
$vaultName = "MyKeyVault"
$secret = Get-AzKeyVaultSecret -VaultName $vaultName -Name "DatabasePassword"
$secret.SecretValue
```

### Input Validation

```powershell
function Do-Something {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory=$true)]
        [ValidateNotNullOrEmpty()]
        [string]$Name,

        [Parameter()]
        [ValidateRange(1, 100)]
        [int]$Count,

        [Parameter()]
        [ValidateSet("Option1", "Option2", "Option3")]
        [string]$Option,

        [Parameter()]
        [ValidatePattern('^\d{3}-\d{3}-\d{4}$')]
        [string]$PhoneNumber
    )
}
```

### Code Signing (Production)

```powershell
# Get code signing certificate
$cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert

# Sign script
Set-AuthenticodeSignature -FilePath script.ps1 -Certificate $cert
```

---

## ⚠️ Destructive Operations & Confirmation

Any script that deletes, overwrites, or pushes to a remote needs `-WhatIf` and a confirmation path. PowerShell gives you four mechanisms with genuinely different semantics, and picking the wrong one produces either a script nobody can automate or a prompt that approves itself.

### Start here

```powershell
[CmdletBinding(SupportsShouldProcess)]
param(
    [switch]$Force
)
```

`SupportsShouldProcess` alone buys you the built-in `-WhatIf` and `-Confirm` common parameters. Never declare a custom `[switch]$WhatIf`: it collides with the built-in and the built-in stops working. Read `$WhatIfPreference` in the body, not `$WhatIf`.

### The four mechanisms

| Mechanism | Prompts when | Honors `-Confirm:$false` | Default answer | Use for |
|---|---|---|---|---|
| `$PSCmdlet.ShouldProcess()` | `ConfirmImpact` >= `$ConfirmPreference` | Yes | n/a | Gating each mutation, and getting `-WhatIf` for free |
| `ConfirmImpact = 'High'` | Every `ShouldProcess` call | Yes | Yes | Single-action cmdlets |
| `$PSCmdlet.ShouldContinue()` | Always | **No** | **Yes** | Rarely: see below |
| `$Host.UI.PromptForChoice()` | Always | No, guard it yourself | **Whatever you set** | Bulk destructive work |

### ConfirmImpact is per-call, not per-run

`ConfirmImpact = 'High'` prompts on *every* `ShouldProcess` call, because the default `$ConfirmPreference` is `High`. That is right for `Remove-Item`. It is wrong for a script looping over 30 servers: the operator gets 30 prompts and starts hitting Enter to get through them, which is worse than one prompt they actually read.

For anything that loops, prompt once before the loop with the full scope in the message, and leave the per-item `ShouldProcess` calls unprompted so `-WhatIf` still works.

### A custom -Force does not suppress ConfirmImpact

This is the trap that produces unautomatable scripts:

```powershell
# BROKEN: -Force does nothing to the prompt
[CmdletBinding(SupportsShouldProcess, ConfirmImpact = 'High')]
param([switch]$Force)

foreach ($x in $items) {
    if ($PSCmdlet.ShouldProcess($x)) { ... }   # prompts even with -Force
}
```

`$Force` is your parameter. PowerShell has never heard of it. To make it suppress the built-in prompt you have to set the preference variable yourself:

```powershell
if ($Force) { $ConfirmPreference = 'None' }
```

### ShouldContinue defaults to Yes and cannot be changed

`ShouldContinue` renders `[Y] Yes [N] No [S] Suspend [?] Help (default is "Y")` and returns `$true` on Enter. There is no parameter to change that default. It also ignores `-Confirm:$false` entirely.

For a confirmation that guards a fleet-wide delete, both properties are wrong: a stray keypress approves everything, and the idiomatic "don't ask me" flag does nothing. Use `PromptForChoice` with an explicit default index instead:

```powershell
function Confirm-Action {
    <#
    .SYNOPSIS
        Asks the operator to confirm a destructive operation, defaulting to No

    .DESCRIPTION
        Call once per run, after the work list is built and printed, so the operator
        sees the full scope before answering. Do not call it inside a loop.

        Uses PromptForChoice rather than $PSCmdlet.ShouldContinue, which always defaults
        to Yes and cannot be changed. Here Enter selects No.

        Returns $true without prompting when -Force was passed, when -Confirm:$false set
        $ConfirmPreference to None, or when -WhatIf is in effect. On a host with no console
        the prompt throws; that is caught and treated as No, so an unattended run stops with
        an actionable warning rather than an exception.

    .PARAMETER Message
        Body text stating what is about to happen, including the scope. Name the counts:
        "This will delete 'release/26.4.0' from 32 repositories."

    .PARAMETER Caption
        Short title shown above the message.

    .PARAMETER Force
        Pass the calling script's own -Force switch as -Force:$Force. Skips the prompt.
        Omitting the forward is the usual reason an outer -Force stops working.

    .INPUTS
        None. This function does not accept pipeline input.

    .OUTPUTS
        System.Boolean

        True to proceed, False to abort.

    .EXAMPLE
        PS> if (-not (Confirm-Action -Message "Delete 32 branches." -Caption "Confirm")) {
        PS>     Write-Host "Aborted."
        PS>     exit 0
        PS> }

        The standard call. Prompts, and Enter aborts.

    .EXAMPLE
        PS> Confirm-Action -Message "..." -Caption "..." -Force:$Force

        Forwards the caller's switch so one -Force covers the whole run.

    .EXAMPLE
        PS> $ConfirmPreference = 'None'
        PS> Confirm-Action -Message "..." -Caption "..."
        True

        What -Confirm:$false sets. Returns immediately without prompting.

    .NOTES
        Every prompt is a potential unattended hang. Verify both bypasses before shipping:
        the script must complete with no prompt under -Force and under -Confirm:$false.

    .LINK
        about_Preference_Variables

    .LINK
        about_Functions_CmdletBindingAttribute
    #>
    [CmdletBinding()]
    [OutputType([bool])]
    param(
        [Parameter(Mandatory)][string]$Message,
        [Parameter(Mandatory)][string]$Caption,
        [switch]$Force
    )

    if ($Force) { return $true }
    if ($WhatIfPreference) { return $true }
    if ($ConfirmPreference -eq 'None') { return $true }   # this is what -Confirm:$false sets

    $choices = [System.Management.Automation.Host.ChoiceDescription[]]@(
        [System.Management.Automation.Host.ChoiceDescription]::new('&Yes', 'Proceed.'),
        [System.Management.Automation.Host.ChoiceDescription]::new('&No', 'Abort without changing anything.')
    )

    try {
        # Index 1 is the default, so Enter selects No.
        return ($Host.UI.PromptForChoice($Caption, $Message, $choices, 1) -eq 0)
    }
    catch {
        # A console-less host (cron, CI, redirected stdin) throws rather than prompting.
        Write-Warning "Cannot prompt on this host. Re-run with -Force (or -Confirm:`$false)."
        return $false
    }
}
```

Call it once, after the work list is built and printed, so the operator sees the scope before answering:

```powershell
if (-not (Confirm-Action -Force:$Force `
        -Message "This will delete '$Branch' from $($repos.Count) repositories." `
        -Caption "Confirm branch deletion")) {
    Write-Host "Aborted."
    exit 0
}
```

### PromptForChoice, not Read-Host

`Read-Host` is the wrong tool for any question with a known set of answers. It cannot be bypassed by `-Force` or `-Confirm:$false` unless you hand-roll the guard, takes no part in `-WhatIf`, accepts any string so you own the validation and the retry loop, has no default, and blocks forever on a host with no console instead of failing.

`PromptForChoice` fixes all of that: fixed answers, a default you choose, accelerator keys, free `?` help text, and a clean exception when there is no console to prompt on.

```powershell
# BAD: unvalidated, unbypassable, no default, hangs headless
$answer = Read-Host "Delete everything? (y/N)"
if ($answer -ne 'y') { exit }

# BAD: hand-rolled menu, needs its own validation and retry loop
Write-Host "1) int  2) stage  3) prod"
$n = Read-Host "Select environment"
```

Both become `PromptForChoice`. It is not limited to yes/no: pass as many choices as you need and it validates the input for you.

```powershell
$choices = [System.Management.Automation.Host.ChoiceDescription[]]@(
    [System.Management.Automation.Host.ChoiceDescription]::new('&int',   'Integration. Safe to redeploy at will.')
    [System.Management.Automation.Host.ChoiceDescription]::new('&stage', 'Staging. Shared with QA.')
    [System.Management.Automation.Host.ChoiceDescription]::new('&prod',  'Production. Requires a change record.')
)

# Final argument is the zero-based default index. 0 selects the safest option here.
$index = $Host.UI.PromptForChoice(
    'Select environment',
    'Which environment should this deploy to?',
    $choices,
    0)

$environment = @('int', 'stage', 'prod')[$index]
```

The `&` marks the accelerator key, so `s` selects `stage`. The second string of each choice is what `?` prints, which is where the consequence of each option belongs.

**Always pass the default index deliberately.** It is the answer an operator gives by reflex, so it should be the safe one: No for a destructive confirmation, the lowest-consequence environment for a target picker.

Keep `Read-Host` for the two cases `PromptForChoice` genuinely cannot express:

```powershell
# Free-text with no known answer set
$message = Read-Host "Commit message"

# Secrets: -AsSecureString keeps it off the screen and out of history
$token = Read-Host "Personal access token" -AsSecureString
```

Even then, prefer a parameter or an environment variable so the script can run unattended, and fall back to the prompt only when the value is absent.

### Unattended runs

Every prompt is a potential 3 AM hang. Before shipping, confirm the automation path end to end:

```powershell
# Should complete with no prompt
pwsh ./script.ps1 -Force
pwsh ./script.ps1 -Confirm:$false
```

If a helper function also prompts, the caller must forward its own `-Force` (`-Force:$Force`), or the outer flag stops at the function boundary.

Worth testing structurally rather than by review: parse the script's AST and assert every prompt is reachable past a `-Force` check. Prompts are added one at a time by different people, and an unguarded one is invisible until it hangs.

---

## ⚡ Performance Optimization

### PowerShell 7+ Features

```powershell
# Parallel ForEach (PS 7+)
1..10 | ForEach-Object -Parallel {
    Start-Sleep -Seconds 1
    "Processed $_"
} -ThrottleLimit 5

# Ternary operator
$result = $value ? "true" : "false"

# Null-coalescing
$name = $userName ?? "default"

# Null-conditional member access
$length = $string?.Length
```

### Efficient Filtering

```powershell
# Use .NET methods for performance
# Instead of: Get-Content large.txt | Where-Object {$_ -match "pattern"}
[System.IO.File]::ReadLines("large.txt") | Where-Object {$_ -match "pattern"}

# Use -Filter parameter when available
Get-ChildItem -Path C:\ -Filter *.log -Recurse
# Instead of: Get-ChildItem -Path C:\ -Recurse | Where-Object {$_.Extension -eq ".log"}
```

### ArrayList vs Array

```powershell
# Arrays are immutable - slow for additions
$array = @()
1..1000 | ForEach-Object { $array += $_ }  # SLOW

# Use ArrayList for dynamic collections
$list = [System.Collections.ArrayList]::new()
1..1000 | ForEach-Object { [void]$list.Add($_) }  # FAST

# Or use generic List
$list = [System.Collections.Generic.List[int]]::new()
1..1000 | ForEach-Object { $list.Add($_) }
```

---

## 🧪 Testing with Pester

```powershell
# Install Pester
Install-Module -Name Pester -Force

# Basic test structure
Describe "Get-Something Tests" {
    Context "When input is valid" {
        It "Should return expected value" {
            $result = Get-Something -Name "Test"
            $result | Should -Be "Expected"
        }
    }

    Context "When input is invalid" {
        It "Should throw an error" {
            { Get-Something -Name $null } | Should -Throw
        }
    }
}

# Run tests
Invoke-Pester -Path ./tests
Invoke-Pester -Path ./tests -OutputFormat NUnitXml -OutputFile TestResults.xml

# Code coverage
Invoke-Pester -Path ./tests -CodeCoverage ./src/*.ps1
```

---

## 📝 Script Requirements & Versioning

```powershell
# Require specific PowerShell version
#Requires -Version 7.0

# Require modules
#Requires -Modules Az.Accounts, Az.Compute

# Require admin/elevated privileges (Windows)
#Requires -RunAsAdministrator

# Combine multiple requirements
#Requires -Version 7.0
#Requires -Modules @{ModuleName='Pester'; ModuleVersion='5.0.0'}

# Use strict mode
Set-StrictMode -Version Latest
```

---

## 🎓 Common Cmdlets Reference

### File System
```powershell
Get-ChildItem (gci, ls, dir)
Set-Location (cd, sl)
New-Item (ni)
Remove-Item (rm, del)
Copy-Item (cp, copy)
Move-Item (mv, move)
Rename-Item (rn, ren)
Get-Content (gc, cat, type)
Set-Content (sc)
Add-Content (ac)
```

### Process Management
```powershell
Get-Process (ps, gps)
Stop-Process (kill, spps)
Start-Process (start, saps)
Wait-Process
```

### Service Management
```powershell
Get-Service (gsv)
Start-Service (sasv)
Stop-Service (spsv)
Restart-Service (srsv)
Set-Service
```

### Network
```powershell
Test-Connection (ping)
Test-NetConnection
Invoke-WebRequest (curl, wget, iwr)
Invoke-RestMethod (irm)
```

### Object Manipulation
```powershell
Select-Object (select)
Where-Object (where, ?)
ForEach-Object (foreach, %)
Sort-Object (sort)
Group-Object (group)
Measure-Object (measure)
Compare-Object (compare, diff)
```

---

## 🌐 REST API & Web Requests

```powershell
# GET request
$response = Invoke-RestMethod -Uri "https://api.example.com/data" -Method Get

# POST with JSON body
$body = @{
    name = "John"
    age = 30
} | ConvertTo-Json

$response = Invoke-RestMethod -Uri "https://api.example.com/users" `
    -Method Post -Body $body -ContentType "application/json"

# With headers and authentication
$headers = @{
    "Authorization" = "Bearer $token"
    "Accept" = "application/json"
}

$response = Invoke-RestMethod -Uri $url -Headers $headers

# Download file
Invoke-WebRequest -Uri $url -OutFile "file.zip"
```

---

## 📖 Comment-Based Help

Every script and every exported function gets a complete help block. This is not decoration: it is what `Get-Help` reads, what `Get-Help -Full` renders, and in most shops the only documentation the thing will ever have. A half-filled block is worse than none, because `Get-Help` reports it as complete.

### Required keywords

| Keyword | Rule |
|---|---|
| `.SYNOPSIS` | One line, verb first, no trailing period. What it does, not how. |
| `.DESCRIPTION` | The full behavior: side effects, defaults, prerequisites, what it will not do. Anything surprising belongs here, not in a code comment. |
| `.PARAMETER <Name>` | **One per parameter, no exceptions.** Name must match exactly, including case. Give the default, the accepted values, and what happens when it is omitted. |
| `.INPUTS` | The .NET types accepted from the pipeline, or `None` explicitly. Never leave it off. |
| `.OUTPUTS` | The .NET type emitted, or `None`. Pair it with `[OutputType()]` on the function so the type is machine-readable too. |
| `.EXAMPLE` | **At least three**, ordered simplest to most complete. |
| `.NOTES` | Author, prerequisites, permissions, known limitations, exit codes. |
| `.LINK` | One URI per keyword, repeated. Convention is for the first to read `Online version: <uri>`, which is what `Get-Help -Online` opens. |

Situational keywords: `.COMPONENT`, `.ROLE`, `.FUNCTIONALITY` (searchable categories), `.EXTERNALHELP` (point at an XML help file instead, required for localization), and `.FORWARDHELPTARGETNAME` / `.FORWARDHELPCATEGORY` (redirect to another topic, as the built-in `help` function does to `Get-Help`).

### There is no .SYNTAX keyword

`Get-Help -Full` prints a SYNTAX section, but you never write it. It is generated from the `param` block, which is why it shows resolved types and positions like `[-InputPath] <String> [<CommonParameters>]`. Authoring `.SYNTAX` does nothing; the text is ignored.

The way to fix a wrong-looking SYNTAX is to fix the parameter declarations: add `[Parameter(Mandatory)]`, type the parameters, set `Position`, declare parameter sets. Same goes for the per-parameter Required/Position/Default value table under PARAMETERS, which also comes from the declarations rather than from `.PARAMETER` text.

### Rules that catch people out

- A `.PARAMETER` whose name does not match a real parameter is silently dropped from `Get-Help`. Rename a parameter, rename its help block.
- Every keyword must be at the start of its own line. Leading whitespace is fine; anything else on the line is not.
- **A `#` line directly above `<#` silently kills the whole block.** This is the one that bites cross-platform scripts, because `#!/usr/bin/env pwsh` and `#Requires` are both `#` lines and both usually sit right there. PowerShell reads the run of comments as one unit and stops treating it as script help. `Get-Help` then falls back to printing the filename and generated syntax, which looks like output rather than an error.

  ```powershell
  #!/usr/bin/env pwsh
  <#                      # <- help is invisible to Get-Help
  .SYNOPSIS
  ...

  #!/usr/bin/env pwsh
  #Requires -Version 7
                          # <- one blank line, help binds
  <#
  .SYNOPSIS
  ...
  ```

  One blank line is enough, and neither directive is affected: the shebang stays on line 1, and `#Requires` is honored anywhere in the file.

- **A script whose first construct is a `function` needs at least two blank lines after `#>`.** With none or one, the block binds to the function and the script gets no help. Verified: zero and one both fail, two works. A script with a `param` statement binds with no blank line, but leave one in anyway so the rule is uniform.
- An ordinary `#` comment *between* `#>` and `param` does not detach the help, it gets absorbed into it and appears appended to your synopsis. Keep the gap blank.
- In a function, the block may sit above the `function` keyword, at the top of the body, or at the bottom of the body. Microsoft's own example puts it last. Pick one and be consistent; top of body is the most common.
- `.EXAMPLE` takes no title. The first line is the command, the rest is the explanation.
- Give each example a distinct purpose: the common case, the flag that changes behavior, the unattended invocation, the pipeline form.
- Parameter descriptions can also be written as `#` comments inside the `param` block, and `Get-Help` reads them as `.PARAMETER`. It works, but it splits the documentation across two places. Prefer the help block.

### Full template

```powershell
<#
.SYNOPSIS
    Removes a release branch from every repository where it is fully merged

.DESCRIPTION
    Iterates the repositories in config.json and deletes the named branch from each
    one, skipping any repository where the branch still carries unmerged commits.

    Prompts once before the first deletion, listing the full scope. The prompt
    defaults to No. Pass -Force or -Confirm:$false to run unattended.

    Requires GITLAB_PERSONAL_ACCESS_TOKEN in the environment. Never deletes a
    default or protected branch, regardless of -Force.

.PARAMETER Branch
    Branch to delete, without the refs/heads prefix. Required.

.PARAMETER RepositoryFilter
    Regex limiting which repository slugs are touched. Omitted, every repository
    in config.json is considered.

.PARAMETER Force
    Skips the confirmation prompt. Required for unattended runs; -Confirm:$false
    has the same effect. Does not override the merged-state or protected-branch checks.

.INPUTS
    None. This script does not accept pipeline input.

.OUTPUTS
    System.Management.Automation.PSCustomObject

    One object per repository, with Slug, Deleted, and Reason properties.

.EXAMPLE
    PS> ./Remove-ReleaseBranch.ps1 -Branch release/26.4.0 -WhatIf

    Lists what would be deleted without touching anything. Always start here.

.EXAMPLE
    PS> ./Remove-ReleaseBranch.ps1 -Branch release/26.4.0

    Deletes across every repository, prompting once first.

.EXAMPLE
    PS> ./Remove-ReleaseBranch.ps1 -Branch release/26.4.0 -RepositoryFilter '^compass'

    Restricts the run to repositories whose slug starts with "compass".

.EXAMPLE
    PS> ./Remove-ReleaseBranch.ps1 -Branch release/26.4.0 -Force |
    PS>     Where-Object { -not $_.Deleted }

    Unattended form with no prompt, reporting only the repositories that were skipped.

.NOTES
    Author:  Platform Engineering
    Version: 2.1.0
    Requires GITLAB_PERSONAL_ACCESS_TOKEN with api scope.

    Exit codes: 0 success, 1 token missing or invalid, 2 aborted at the prompt.

.LINK
    Online version: https://docs.gitlab.com/ee/api/branches.html

.LINK
    Remove-Item
#>
```

Verify it renders before shipping. A help block that silently failed to bind looks identical to one you never wrote:

```powershell
Get-Help ./Remove-ReleaseBranch.ps1 -Full
Get-Help ./Remove-ReleaseBranch.ps1 -Examples

# Did the block bind at all? Empty or filename-only means it did not.
(Get-Help ./Remove-ReleaseBranch.ps1).Synopsis

# Catches a .PARAMETER block whose name no longer matches a real parameter
(Get-Help ./Remove-ReleaseBranch.ps1).parameters.parameter.name
```

Reference: [Examples of Comment-based Help](https://learn.microsoft.com/en-us/powershell/scripting/developer/help/examples-of-comment-based-help)

---

## 🏗️ Script Structure Best Practices

```powershell
<#
.SYNOPSIS
    Greets a user by name

.DESCRIPTION
    Writes a greeting for the supplied name. See the Comment-Based Help section
    above for the full set of required keywords.

.PARAMETER Name
    Name to greet. Required.

.INPUTS
    None.

.OUTPUTS
    System.String

.EXAMPLE
    PS> .\script.ps1 -Name "John"

    Writes "Hello, John".

.EXAMPLE
    PS> .\script.ps1 -Name "John" -Verbose

    Same, with progress written to the verbose stream.

.NOTES
    Author: Your Name
    Version: 1.0.0

.LINK
    Write-Output
#>

[CmdletBinding()]
[OutputType([string])]
param(
    [Parameter(Mandatory=$true)]
    [string]$Name
)

# Script-level error handling
$ErrorActionPreference = "Stop"

# Use strict mode
Set-StrictMode -Version Latest

try {
    # Main script logic
    Write-Verbose "Starting script"

    # ... script code ...

    Write-Verbose "Script completed successfully"
}
catch {
    Write-Error "Script failed: $_"
    exit 1
}
finally {
    # Cleanup
}
```

---

## 📚 Additional Resources

### Official Documentation
- PowerShell Docs: https://learn.microsoft.com/powershell
- PowerShell Gallery: https://www.powershellgallery.com
- Az Module Docs: https://learn.microsoft.com/powershell/azure
- Microsoft Graph Docs: https://learn.microsoft.com/graph/powershell

### Module Discovery
```powershell
# Find modules by keyword
Find-Module -Tag "Azure"
Find-Module -Tag "Security"

# Explore commands in a module
Get-Command -Module Az.Compute
Get-Command -Verb Get -Noun *VM*

# Get command help
Get-Help Get-AzVM -Full
Get-Help Get-AzVM -Examples
Get-Help Get-AzVM -Online
```

### Update Help System
```powershell
# Update help files (requires internet)
Update-Help -Force -ErrorAction SilentlyContinue

# Update help for specific modules
Update-Help -Module Az -Force
```

---

## 🎯 Quick Decision Guide

**Use PowerShell 7+ when:**
- Cross-platform compatibility needed
- New projects or scripts
- Performance is important
- Modern language features desired

**Use Windows PowerShell 5.1 when:**
- Windows-specific modules required (WSUS, GroupPolicy legacy)
- Corporate environments with strict version requirements
- Legacy script compatibility needed

**Choose Azure CLI when:**
- Simple one-liners needed
- JSON output preferred
- Bash scripting integration

**Choose PowerShell Az module when:**
- Complex automation required
- Object manipulation needed
- PowerShell scripting expertise available
- Reusable scripts and modules needed

---

## ✅ Pre-Flight Checklist for Scripts

Before running any PowerShell script, ensure:

1. ✅ **Platform Detection** - Use `$IsWindows`, `$IsLinux`, `$IsMacOS`
2. ✅ **Version Check** - `#Requires -Version 7.0` if needed
3. ✅ **Module Requirements** - `#Requires -Modules` specified
4. ✅ **Error Handling** - `try/catch` blocks in place
5. ✅ **Input Validation** - Parameter validation attributes used
6. ✅ **No Aliases** - Full cmdlet names in scripts
7. ✅ **Path Handling** - Use `Join-Path` or `[IO.Path]::Combine()`
8. ✅ **Encoding Specified** - UTF-8 for cross-platform
9. ✅ **Credentials Secure** - Never hardcoded
10. ✅ **Verbose Logging** - `Write-Verbose` for debugging
11. ✅ **Destructive Ops Gated** - `SupportsShouldProcess`, a confirmation that defaults to No, and a `-Force` path verified to run with no prompt
12. ✅ **Prompts Use PromptForChoice** - `Read-Host` only for free text and secrets (`-AsSecureString`)
13. ✅ **Help Complete** - `.SYNOPSIS`, `.DESCRIPTION`, one `.PARAMETER` per parameter, `.INPUTS`, `.OUTPUTS`, 3+ `.EXAMPLE`, `.NOTES`, `.LINK`; verified with `Get-Help -Full`

---

## 🚨 Common Pitfalls & Solutions

### Pitfall: Out-GridView Search Broken in 7.5
```powershell
# Known Issue: Out-GridView search doesn't work in PowerShell 7.5 due to .NET 9 changes
# Workaround: Use Where-Object or Select-Object for filtering
Get-Process | Where-Object CPU -gt 100 | Format-Table

# Or export to CSV and use external tools
Get-Process | Export-Csv processes.csv -NoTypeInformation
```

### Pitfall: Case Sensitivity
```powershell
# Linux/macOS are case-sensitive
# This fails on Linux if file is "File.txt"
Get-Content "file.txt"

# Solution: Use exact casing or Test-Path first
if (Test-Path "file.txt") {
    Get-Content "file.txt"
}
```

### Pitfall: Execution Policy
```powershell
# Solution: Set for current user
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser

# Or bypass for session
powershell.exe -ExecutionPolicy Bypass -File script.ps1
```

### Pitfall: Module Import Failures
```powershell
# Solution: Check module availability and install
if (-not (Get-Module -ListAvailable -Name Az)) {
    Install-Module -Name Az -Force -Scope CurrentUser
}
Import-Module -Name Az
```

### Pitfall: -Force Does Not Skip a Built-In Confirmation

```powershell
# A custom [switch]$Force is your parameter, not PowerShell's. It has no effect on
# prompts raised by ConfirmImpact, and none on ShouldContinue either.

# Symptom: the script hangs in CI despite being invoked with -Force.

# Fix 1: make -Force set the preference the engine actually reads
if ($Force) { $ConfirmPreference = 'None' }

# Fix 2: for a hand-rolled prompt, check every bypass yourself
if ($Force -or $WhatIfPreference -or $ConfirmPreference -eq 'None') { $confirmed = $true }
```

### Pitfall: ShouldContinue Approves on Enter

```powershell
# ShouldContinue always renders (default is "Y") and returns $true on Enter.
# There is no parameter to change it, and it ignores -Confirm:$false.

# Fix: use PromptForChoice with an explicit default index of 1 (= No)
$Host.UI.PromptForChoice($caption, $message, $choices, 1)
```

### Pitfall: Array Concatenation Performance
```powershell
# Bad: $array += $item (recreates array each time)

# Good: Use ArrayList or List
$list = [System.Collections.Generic.List[object]]::new()
$list.Add($item)
```

---

Remember: ALWAYS research latest PowerShell documentation and module versions before implementing solutions. The PowerShell ecosystem evolves rapidly, and best practices are updated frequently.
