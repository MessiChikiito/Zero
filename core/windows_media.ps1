param([string]$WatchSource)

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
$cover = $null
if ($null -ne $metadata.Thumbnail) {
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
    playback = $session.GetPlaybackInfo().PlaybackStatus.ToString()
    cover = $cover
} | ConvertTo-Json -Compress
