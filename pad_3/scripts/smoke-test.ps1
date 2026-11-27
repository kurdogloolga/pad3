# End-to-end check of the Learn Platform API through the gateway.
# Works for Docker Compose and Kubernetes (Windows PowerShell 5.1 and PowerShell 7); only the base URL differs:
#   .\scripts\smoke-test.ps1                                  # Docker Compose (http://localhost:8000)
#   .\scripts\smoke-test.ps1 -BaseUrl http://localhost:8080   # Kubernetes via kubectl port-forward
# Administrator credentials are read from .env (never hard-coded).
param(
    [string]$BaseUrl = "http://localhost:8000",
    [string]$EnvFile = (Join-Path $PSScriptRoot "../.env")
)

$ErrorActionPreference = "Stop"

function Read-EnvFile([string]$Path) {
    $values = @{}
    foreach ($line in Get-Content $Path) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$') { $values[$Matches[1]] = $Matches[2].Trim() }
    }
    return $values
}

function Invoke-Api([string]$Method, [string]$Path, $Body = $null, [string]$Token = "") {
    $headers = @{}
    if ($Token) { $headers["Authorization"] = "Bearer $Token" }
    $params = @{ Method = $Method; Uri = "$BaseUrl$Path"; Headers = $headers; UseBasicParsing = $true }
    if ($null -ne $Body) {
        $params["ContentType"] = "application/json; charset=utf-8"
        $params["Body"] = [System.Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Compress))
    }
    try {
        $response = Invoke-WebRequest @params
        $text = [System.Text.Encoding]::UTF8.GetString($response.RawContentStream.ToArray())
        $data = $null
        if ($text) { $data = $text | ConvertFrom-Json }
        return [pscustomobject]@{ Status = [int]$response.StatusCode; Data = $data }
    } catch {
        # Windows PowerShell 5.1 throws WebException, PowerShell 7 throws HttpResponseException;
        # both carry the HTTP response. No response at all (connection refused) is a real failure.
        if (-not $_.Exception.Response) { throw }
        return [pscustomobject]@{ Status = [int]$_.Exception.Response.StatusCode; Data = $null }
    }
}

function Test-Step([string]$Name, $Result, [int]$Expected) {
    if ($Result.Status -ne $Expected) {
        Write-Host ("[FAIL] {0}: expected {1}, got {2}" -f $Name, $Expected, $Result.Status) -ForegroundColor Red
        exit 1
    }
    Write-Host ("[ OK ] {0} -> {1}" -f $Name, $Result.Status) -ForegroundColor Green
}

$envValues = Read-EnvFile $EnvFile
$suffix = Get-Random -Maximum 1000000
$studentEmail = "student$suffix@example.com"
$studentPassword = "student-password-$suffix"

Write-Host "Gateway: $BaseUrl"
Test-Step "GET /health" (Invoke-Api GET "/health") 200
Test-Step "GET /ready (all six services ready)" (Invoke-Api GET "/ready") 200

Test-Step "POST /api/auth/register (student)" (Invoke-Api POST "/api/auth/register" @{ email = $studentEmail; password = $studentPassword }) 201
$login = Invoke-Api POST "/api/auth/login" @{ email = $studentEmail; password = $studentPassword }
Test-Step "POST /api/auth/login (student)" $login 200
$student = $login.Data.access_token

$adminLogin = Invoke-Api POST "/api/auth/login" @{ email = $envValues["ADMIN_EMAIL"]; password = $envValues["ADMIN_PASSWORD"] }
Test-Step "POST /api/auth/login (admin)" $adminLogin 200
$admin = $adminLogin.Data.access_token

Test-Step "GET /api/courses/courses without token" (Invoke-Api GET "/api/courses/courses") 401
Test-Step "POST /api/courses/courses as student (forbidden)" (Invoke-Api POST "/api/courses/courses" @{ title = "Hack"; description = "x" } $student) 403

$course = Invoke-Api POST "/api/courses/courses" @{ title = "Kubernetes basics $suffix"; description = "Lab 3 demo course" } $admin
Test-Step "POST /api/courses/courses (admin)" $course 201
$courseId = $course.Data.id
$lesson = Invoke-Api POST "/api/courses/courses/$courseId/lessons" @{ title = "Pods and Deployments"; content = "Intro" } $admin
Test-Step "POST /api/courses/courses/$courseId/lessons (admin)" $lesson 201

Test-Step "GET /api/courses/courses (student)" (Invoke-Api GET "/api/courses/courses" $null $student) 200
Test-Step "POST /api/enrollments/enrollments" (Invoke-Api POST "/api/enrollments/enrollments" @{ course_id = $courseId } $student) 201
Test-Step "PUT /api/progress/progress" (Invoke-Api PUT "/api/progress/progress" @{ course_id = $courseId; lesson_id = "$($lesson.Data.id)"; completed = $true } $student) 200

# The notification arrives asynchronously: Enrollment outbox -> RabbitMQ -> Notification Service.
$notifications = $null
for ($i = 0; $i -lt 15; $i++) {
    $notifications = Invoke-Api GET "/api/notifications/notifications/me" $null $student
    if ($notifications.Status -eq 200 -and @($notifications.Data).Count -gt 0) { break }
    Start-Sleep -Seconds 1
}
if (@($notifications.Data).Count -eq 0) {
    Write-Host "[FAIL] notification was not delivered through RabbitMQ" -ForegroundColor Red
    exit 1
}
Test-Step "GET /api/notifications/notifications/me (via RabbitMQ)" $notifications 200
Write-Host ("       notification: {0}" -f @($notifications.Data)[0].message)

$dashboard = Invoke-Api GET "/api/dashboard" $null $student
Test-Step "GET /api/dashboard (aggregation of five services)" $dashboard 200

Write-Host "All checks passed." -ForegroundColor Green
