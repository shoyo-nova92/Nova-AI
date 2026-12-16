param([byte[]]$ImageBytes, [switch]$IncludeRegions)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1

function Wait-WindowsOperation($operation, [type]$resultType) {
    $task = $asTask.MakeGenericMethod($resultType).Invoke($null, @($operation))
    $task.GetAwaiter().GetResult()
}

$image = [System.IO.MemoryStream]::new()
if ($ImageBytes) {
    $image.Write($ImageBytes, 0, $ImageBytes.Length)
} else {
    [Console]::OpenStandardInput().CopyTo($image)
}
$image.Position = 0
$stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($image)
$decoder = Wait-WindowsOperation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Wait-WindowsOperation ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { throw 'No Windows OCR language is installed for this profile.' }
$result = Wait-WindowsOperation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$width = $bitmap.PixelWidth
$height = $bitmap.PixelHeight
$lines = @(foreach ($line in $result.Lines) {
    $left = $width
    $top = $height
    $right = 0
    $bottom = 0
    foreach ($word in $line.Words) {
        $bounds = $word.BoundingRect
        $left = [Math]::Min($left, $bounds.X)
        $top = [Math]::Min($top, $bounds.Y)
        $right = [Math]::Max($right, $bounds.X + $bounds.Width)
        $bottom = [Math]::Max($bottom, $bounds.Y + $bounds.Height)
    }
    if ($line.Text -and $line.Words.Count -gt 0) {
        $entry = @{text=$line.Text.Substring(0, [Math]::Min(240, $line.Text.Length)); bounds=@(
            [Math]::Round($left / $width, 3)
            [Math]::Round($top / $height, 3)
            [Math]::Round($right / $width, 3)
            [Math]::Round($bottom / $height, 3)
        )}
        if ($IncludeRegions) {
            # OCR can merge neighboring controls into a single line. Keep its text for
            # context, and separate tightly spaced phrases for candidate click points.
            $entry.regions = @(
                $phrase = [Collections.Generic.List[string]]::new()
                $groupLeft = $groupTop = $groupRight = $groupBottom = 0
                foreach ($word in $line.Words) {
                    $box = $word.BoundingRect
                    $gap = $box.X - $groupRight
                    if ($phrase.Count -and ($gap -gt [Math]::Max(5, $box.Height * 0.65) -or $gap -lt -2)) {
                        @{text=($phrase -join ' ');bounds=@(($groupLeft/$width), ($groupTop/$height), ($groupRight/$width), ($groupBottom/$height))}
                        $phrase.Clear()
                    }
                    if (!$phrase.Count) {
                        $groupLeft = $box.X
                        $groupTop = $box.Y
                        $groupBottom = $box.Y + $box.Height
                    }
                    $phrase.Add($word.Text)
                    $groupTop = [Math]::Min($groupTop, $box.Y)
                    $groupRight = $box.X + $box.Width
                    $groupBottom = [Math]::Max($groupBottom, $box.Y + $box.Height)
                }
                @{text=($phrase -join ' ');bounds=@(($groupLeft/$width), ($groupTop/$height), ($groupRight/$width), ($groupBottom/$height))}
            )
        }
        $entry
    }
})
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
@{model='Windows OCR'; width=$width; height=$height; lines=$lines} | ConvertTo-Json -Depth 5 -Compress
