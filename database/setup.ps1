$ErrorActionPreference = 'Stop'

$pgBin = Join-Path $env:ProgramFiles 'PostgreSQL\19\bin'
$psql = Join-Path $pgBin 'psql.exe'
$createdb = Join-Path $pgBin 'createdb.exe'
$pgIsReady = Join-Path $pgBin 'pg_isready.exe'
$projectRoot = Split-Path -Parent $PSScriptRoot

foreach ($requiredFile in @($psql, $createdb, $pgIsReady)) {
    if (-not (Test-Path -LiteralPath $requiredFile)) {
        throw "PostgreSQL tool not found: $requiredFile"
    }
}

$securePassword = Read-Host 'Enter the PostgreSQL postgres password' -AsSecureString
$passwordPointer = [IntPtr]::Zero

try {
    $passwordPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
    $env:PGPASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($passwordPointer)
    $env:PGCLIENTENCODING = 'UTF8'

    & $pgIsReady -h 127.0.0.1 -p 5432
    if ($LASTEXITCODE -ne 0) {
        throw 'PostgreSQL is not accepting connections on 127.0.0.1:5432.'
    }

    [string]$databaseExists = & $psql -X -w -h 127.0.0.1 -p 5432 -U postgres -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = 'tablebook'"
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not authenticate to PostgreSQL as postgres.'
    }

    if ((@($databaseExists) -join '').Trim() -ne '1') {
        & $createdb -h 127.0.0.1 -p 5432 -U postgres tablebook
        if ($LASTEXITCODE -ne 0) {
            throw 'Could not create database tablebook.'
        }
    }

    & $psql -X -w -h 127.0.0.1 -p 5432 -U postgres -d tablebook -v ON_ERROR_STOP=1 -f (Join-Path $projectRoot 'database\schema.sql')
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not apply database/schema.sql.'
    }

    & $psql -X -w -h 127.0.0.1 -p 5432 -U postgres -d tablebook -v ON_ERROR_STOP=1 -f (Join-Path $projectRoot 'database\seed.sql')
    if ($LASTEXITCODE -ne 0) {
        throw 'Could not apply database/seed.sql.'
    }

    Write-Host 'TableBook database is ready.'
}
finally {
    Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue
    if ($passwordPointer -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPointer)
    }
    if ($null -ne $securePassword) {
        $securePassword.Dispose()
    }
}
