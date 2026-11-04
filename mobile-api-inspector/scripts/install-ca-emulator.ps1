# Installs the proxy's CA into the SYSTEM trust store of a rooted Android emulator (or rooted device) so that
# apps which ignore user-installed CAs still trust the proxy and their HTTPS traffic can be decrypted, giving
# full URLs, headers and bodies in the dashboard.
#
# Requirements
#   - adb (Android SDK platform-tools) on PATH or under %LOCALAPPDATA%\Android\Sdk\platform-tools.
#   - An emulator image WITHOUT Google Play ("Google APIs" or "AOSP"), or a rooted device. `adb root` must work.
#     Google Play images refuse `adb root`; create a Google APIs AVD in Android Studio > Device Manager.
#   - The proxy must have been started at least once (that generates data\mitmproxy\mitmproxy-ca-cert.pem).
#
# What it does (on the device)
#   1. Copies the existing system CAs plus the proxy CA into a tmpfs mounted over /system/etc/security/cacerts.
#   2. On Android 14+ (system CAs live in the conscrypt APEX) bind-mounts that directory into the zygote and
#      every running app so they see the new store immediately.
#   3. Optionally sets the device-wide HTTP proxy to the PC address/port used by the dashboard.
# Nothing is written to the system partition; a reboot of the emulator restores the original store, so re-run
# this script after every emulator boot. Use only on devices and apps you are authorized to test.
#
# Usage
#   scripts\install-ca-emulator.ps1                       # install CA only
#   scripts\install-ca-emulator.ps1 -ProxyHost 192.168.0.120 -ProxyPort 8080   # ...and point the emulator at the proxy
#   scripts\install-ca-emulator.ps1 -Serial emulator-5554  # when more than one device is attached
#   scripts\install-ca-emulator.ps1 -RemoveProxy           # clear the device-wide proxy again

[CmdletBinding()]
param(
    [string]$Serial,
    [string]$ProxyHost,
    [int]$ProxyPort = 8080,
    [switch]$RemoveProxy
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $repoRoot '.venv\Scripts\python.exe'
$caPem = Join-Path $repoRoot 'data\mitmproxy\mitmproxy-ca-cert.pem'

function Fail($message) {
    Write-Host "ERROR: $message" -ForegroundColor Red
    exit 1
}

# --- locate adb ---------------------------------------------------------------------------------------------
$adbCommand = Get-Command adb -ErrorAction SilentlyContinue
if ($adbCommand) {
    $adb = $adbCommand.Source
} else {
    $adb = Join-Path $env:LOCALAPPDATA 'Android\Sdk\platform-tools\adb.exe'
    if (-not (Test-Path $adb)) { Fail 'adb was not found. Install Android SDK platform-tools or add adb to PATH.' }
}
$adbArgs = @()
if ($Serial) { $adbArgs = @('-s', $Serial) }

function Adb {
    param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments)
    $output = & $adb @adbArgs @Arguments 2>&1
    if ($LASTEXITCODE -ne 0) { throw "adb $($Arguments -join ' ') failed: $($output -join "`n")" }
    return ($output | Out-String).Trim()
}

# --- device checks ------------------------------------------------------------------------------------------
$devices = (& $adb devices) -split "`n" | Where-Object { $_ -match "`tdevice$" }
if (-not $devices) { Fail 'No Android device/emulator is connected (adb devices shows none). Start the emulator first.' }
if ($devices.Count -gt 1 -and -not $Serial) {
    Fail "More than one device is attached. Re-run with -Serial <id>:`n$($devices -join "`n")"
}

if ($RemoveProxy) {
    Adb shell settings put global http_proxy :0 | Out-Null
    Write-Host 'Device-wide HTTP proxy cleared.' -ForegroundColor Green
    exit 0
}

if (-not (Test-Path $caPem)) { Fail "CA file not found at $caPem. Start the proxy once from the dashboard first." }
if (-not (Test-Path $venvPython)) { Fail "Project Python not found at $venvPython. Run run.cmd once to create it." }

$sdk = [int](Adb shell getprop ro.build.version.sdk)
$release = Adb shell getprop ro.build.version.release
$model = Adb shell getprop ro.product.model
Write-Host "Device: $model, Android $release (API $sdk)"

$rootOutput = & $adb @adbArgs root 2>&1 | Out-String
Start-Sleep -Seconds 2
& $adb @adbArgs wait-for-device | Out-Null
$whoami = Adb shell id -u
if ($whoami -ne '0') {
    Fail ("adb root is not available on this image ($($rootOutput.Trim())). Use a 'Google APIs' or AOSP emulator image " +
          "(not 'Google Play'), or a rooted device. Create one in Android Studio > Device Manager > New device, " +
          "and pick a system image whose Target column does not say 'Google Play'.")
}

# --- CA file name = OpenSSL subject_hash_old + ".0" --------------------------------------------------------
$hash = & $venvPython -I -c @"
import hashlib, sys
from cryptography import x509
cert = x509.load_pem_x509_certificate(open(sys.argv[1], 'rb').read())
h = hashlib.md5(cert.subject.public_bytes()).digest()
print('%02x%02x%02x%02x' % (h[3], h[2], h[1], h[0]))
"@ $caPem
if ($LASTEXITCODE -ne 0 -or -not $hash) { Fail 'Could not compute the certificate hash.' }
$hash = $hash.Trim()
$remoteCa = "/data/local/tmp/$hash.0"
Adb push $caPem $remoteCa | Out-Null

# --- install into the system store (tmpfs overlay; Android 14+ needs the APEX bind mounts) ------------------
$remoteScript = @"
set -e
HASH=$hash
SRC=/system/etc/security/cacerts
if [ -d /apex/com.android.conscrypt/cacerts ]; then SRC=/apex/com.android.conscrypt/cacerts; fi
TMP=/data/local/tmp/ca-store-copy
rm -rf "`$TMP"; mkdir -p -m 700 "`$TMP"
cp "`$SRC"/* "`$TMP"/
mount -t tmpfs tmpfs /system/etc/security/cacerts
mv "`$TMP"/* /system/etc/security/cacerts/
cp /data/local/tmp/`$HASH.0 /system/etc/security/cacerts/`$HASH.0
chown root:root /system/etc/security/cacerts/*
chmod 644 /system/etc/security/cacerts/*
chcon u:object_r:system_file:s0 /system/etc/security/cacerts/* 2>/dev/null || true
if [ -d /apex/com.android.conscrypt/cacerts ]; then
  ZYGOTES="`$(pidof zygote 2>/dev/null) `$(pidof zygote64 2>/dev/null)"
  for Z in `$ZYGOTES; do
    nsenter --mount=/proc/`$Z/ns/mnt -- /bin/mount --bind /system/etc/security/cacerts /apex/com.android.conscrypt/cacerts || true
    for P in `$(ps -o PID -P `$Z 2>/dev/null | grep -v PID); do
      nsenter --mount=/proc/`$P/ns/mnt -- /bin/mount --bind /system/etc/security/cacerts /apex/com.android.conscrypt/cacerts 2>/dev/null || true
    done
  done
fi
ls /system/etc/security/cacerts/`$HASH.0
"@ -replace "`r`n", "`n"

$remoteScriptPath = '/data/local/tmp/install-proxy-ca.sh'
$tempLocal = Join-Path $env:TEMP 'install-proxy-ca.sh'
[IO.File]::WriteAllText($tempLocal, $remoteScript, (New-Object System.Text.UTF8Encoding $false))
Adb push $tempLocal $remoteScriptPath | Out-Null
Remove-Item $tempLocal -ErrorAction SilentlyContinue
$result = Adb shell sh $remoteScriptPath
if ($result -notmatch "$hash\.0") { Fail "Installation did not complete:`n$result" }

$visible = Adb shell ls /system/etc/security/cacerts/
if ($visible -notmatch "$hash\.0") { Fail 'The CA is not visible in the system store after installation.' }
Write-Host "Proxy CA installed into the system trust store as $hash.0 (valid until the emulator reboots)." -ForegroundColor Green

# --- optional: point the whole device at the proxy ----------------------------------------------------------
if ($ProxyHost) {
    Adb shell settings put global http_proxy "${ProxyHost}:${ProxyPort}" | Out-Null
    Write-Host "Device-wide HTTP proxy set to ${ProxyHost}:${ProxyPort}. Clear it later with -RemoveProxy." -ForegroundColor Green
} else {
    Write-Host 'Now set the emulator proxy: Settings > Network & internet > Internet > (network) > edit > Proxy > Manual,'
    Write-Host 'or re-run this script with -ProxyHost <PC LAN IP> -ProxyPort 8080.'
}
Write-Host 'Apps already running must be restarted (force stop or reboot the app) to pick up the new trust store.'
