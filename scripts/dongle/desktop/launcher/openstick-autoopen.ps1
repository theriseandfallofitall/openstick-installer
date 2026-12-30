# Opens the dongle's desktop when its USB drive appears, whatever the drive is called. Installed for one user by
# "Open automatically (Windows).cmd". It never runs anything from the drive: it only reads
# the password and opens the dongle's fixed address.
param([switch]$Once)
$pattern = '#password=([0-9a-f]{8})"'
$seen = $false
while ($true) {
    $drive = [IO.DriveInfo]::GetDrives() |
        Where-Object { $_.DriveType -eq 'Removable' -and $_.IsReady -and
            (Test-Path -LiteralPath (Join-Path $_.Name 'Open Desktop (any computer).html')) } |
        Select-Object -First 1
    if ($drive -and -not $seen) {
        $page = Join-Path $drive.Name 'Open Desktop (any computer).html'
        $text = Get-Content -LiteralPath $page -Raw -ErrorAction SilentlyContinue
        if ($text -match $pattern) {
            $password = $Matches[1]
            foreach ($try in 1..30) {
                $tcp = New-Object Net.Sockets.TcpClient
                try { $up = $tcp.ConnectAsync('192.168.5.1', 6080).Wait(1000) } catch { $up = $false }
                $tcp.Dispose()
                if ($up) {
                    Start-Process "http://192.168.5.1:6080/vnc.html?autoconnect=true&resize=scale#password=$password"
                    break
                }
                Start-Sleep -Seconds 1
            }
        }
    }
    $seen = [bool]$drive
    if ($Once) { break }
    Start-Sleep -Seconds 3
}
