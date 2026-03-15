param(
  [string]$PsqlPath = "C:\Program Files\PostgreSQL\17\bin\psql.exe",
  [string]$DbName = "postgres",
  [string]$DbUser = "postgres",
  [string]$DbHost = "localhost"
)

if (-not (Test-Path $PsqlPath)) {
  throw "psql not found at $PsqlPath"
}

Write-Host "Running baseline problem flow..."
& $PsqlPath -h $DbHost -U $DbUser -d $DbName -f "scripts/live_problem_flow.sql"

Write-Host "Starting two-session deadlock simulation..."
$jobA = Start-Job -ScriptBlock {
  param($psql, $host, $user, $db)
  & $psql -h $host -U $user -d $db -f "scripts/deadlock_session_a.sql"
} -ArgumentList $PsqlPath, $DbHost, $DbUser, $DbName

$jobB = Start-Job -ScriptBlock {
  param($psql, $host, $user, $db)
  & $psql -h $host -U $user -d $db -f "scripts/deadlock_session_b.sql"
} -ArgumentList $PsqlPath, $DbHost, $DbUser, $DbName

Wait-Job $jobA, $jobB | Out-Null
Receive-Job $jobA
Receive-Job $jobB

Write-Host "Live demo workload completed."
