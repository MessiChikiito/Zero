param([string]$WatchSource, [switch]$Watch, [switch]$NoCover)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime

$managerType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime]
$metadataType = [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType=WindowsRuntime]
$streamType = [Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType=WindowsRuntime]
$randomAccess = [Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$readerType = [Windows.Storage.Streams.DataReader, Windows.Storage.Streams, ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethodDefinition -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}

function Wait-WinRt($operation, [type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
    $task.GetAwaiter().GetResult()
}

$manager = Wait-WinRt ($managerType::RequestAsync()) $managerType
if ($Watch) {
    # Una sola línea JSON cada vez que cambia la pista o la posición salta.
    # Sin sesión duerme más: así puede quedarse abierto sin gastar CPU.
    $lastKey = $null
    $lastPosition = 0.0
    $lastTick = [DateTimeOffset]::UtcNow
    while ($true) {
        $sleep = 2500
        $session = $manager.GetCurrentSession()
        $status = $null
        if ($null -ne $session) {
            try { $status = $session.GetPlaybackInfo().PlaybackStatus.ToString() } catch { $status = $null }
        }
        if ($null -ne $session -and $status -in @('Playing', 'Paused')) {
            $sleep = 400
            if ($status -eq 'Paused') { $sleep = 900 }
            try {
                $metadata = Wait-WinRt ($session.TryGetMediaPropertiesAsync()) $metadataType
                $timeline = $session.GetTimelineProperties()
                $start = $timeline.StartTime.TotalSeconds
                $end = $timeline.EndTime.TotalSeconds
                $duration = 0.0
                $position = 0.0
                if ($end -gt $start) {
                    $duration = $end - $start
                    $position = $timeline.Position.TotalSeconds - $start
                    if ($status -eq 'Playing') {
                        $position += ([DateTimeOffset]::UtcNow - $timeline.LastUpdatedTime).TotalSeconds
                    }
                    $position = [math]::Max(0, [math]::Min($position, $duration))
                }
                $now = [DateTimeOffset]::UtcNow
                $key = (@($metadata.Title, $metadata.Artist, $metadata.AlbumTitle, $metadata.Subtitle,
                           $session.SourceAppUserModelId, $status, [math]::Round($duration, 1)) -join '|')
                $expected = $lastPosition
                if ($lastKey -ne $null -and $lastKey -ne 'null' -and $status -eq 'Playing') {
                    $expected += ($now - $lastTick).TotalSeconds
                }
                if ($key -ne $lastKey -or [math]::Abs($position - $expected) -gt 2) {
                    [ordered]@{
                        title = $metadata.Title
                        artist = $metadata.Artist
                        album = $metadata.AlbumTitle
                        subtitle = $metadata.Subtitle
                        source = $session.SourceAppUserModelId
                        playback = $status
                        position = [math]::Round($position, 1)
                        duration = [math]::Round($duration, 1)
                        cover = $null
                    } | ConvertTo-Json -Compress | ForEach-Object { [Console]::WriteLine($_) }
                    $lastKey = $key
                    $lastPosition = $position
                    $lastTick = $now
                }
            } catch {
                # Un fallo puntual de WinRT no cierra el vigía.
            }
        } elseif ($lastKey -ne 'null') {
            [Console]::WriteLine('null')
            $lastKey = 'null'
        }
        Start-Sleep -Milliseconds $sleep
    }
}
if ($WatchSource) {
    $last = $null
    while ($true) {
        $current = $manager.GetCurrentSession()
        $playing = $null -ne $current -and $current.SourceAppUserModelId -eq $WatchSource -and
            $current.GetPlaybackInfo().PlaybackStatus.ToString() -eq 'Playing'
        if ($playing -ne $last) {
            [Console]::WriteLine($(if ($playing) { 'playing' } else { 'idle' }))
            $last = $playing
        }
        Start-Sleep -Milliseconds 150
    }
}
$session = $manager.GetCurrentSession()
if ($null -eq $session) {
    'null'
    exit
}
$metadata = Wait-WinRt ($session.TryGetMediaPropertiesAsync()) $metadataType
$playback = $session.GetPlaybackInfo().PlaybackStatus.ToString()
$position = 0.0
$duration = 0.0
try {
    $timeline = $session.GetTimelineProperties()
    $start = $timeline.StartTime.TotalSeconds
    $end = $timeline.EndTime.TotalSeconds
    if ($end -gt $start) {
        $duration = $end - $start
        $position = $timeline.Position.TotalSeconds - $start
        if ($playback -eq 'Playing') {
            $position += ([DateTimeOffset]::UtcNow - $timeline.LastUpdatedTime).TotalSeconds
        }
        $position = [math]::Max(0, [math]::Min($position, $duration))
    }
} catch {
    # Sin línea de tiempo solo se pierde la barra de progreso.
}
$cover = $null
if (-not $NoCover -and $null -ne $metadata.Thumbnail) {
    $stream = $null
    $reader = $null
    try {
        $stream = Wait-WinRt ($metadata.Thumbnail.OpenReadAsync()) $streamType
        # Windows PowerShell expone este stream como __ComObject.
        $size = $randomAccess.GetProperty('Size').GetValue($stream, $null)
        if ($size -gt 0 -and $size -le 2MB) {
            $inputStream = $randomAccess.GetMethod('GetInputStreamAt').Invoke($stream, @([uint64]0))
            $reader = $readerType::new($inputStream)
            $count = Wait-WinRt ($reader.LoadAsync([uint32]$size)) ([uint32])
            if ($count -eq $size) {
                $bytes = [byte[]]::new($count)
                $reader.ReadBytes($bytes)
                $cover = [Convert]::ToBase64String($bytes)
            }
        }
    } catch {
        # Una portada no disponible no impide mostrar los metadatos.
    } finally {
        if ($reader -is [System.IDisposable]) { $reader.Dispose() }
    }
}

[ordered]@{
    title = $metadata.Title
    artist = $metadata.Artist
    album = $metadata.AlbumTitle
    subtitle = $metadata.Subtitle
    source = $session.SourceAppUserModelId
    playback = $playback
    position = [math]::Round($position, 1)
    duration = [math]::Round($duration, 1)
    cover = $cover
} | ConvertTo-Json -Compress
