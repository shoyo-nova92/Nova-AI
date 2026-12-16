$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing

$bitmap = [Drawing.Bitmap]::new(1100, 420)
$graphics = [Drawing.Graphics]::FromImage($bitmap)
$font = [Drawing.Font]::new('Segoe UI', 28, [Drawing.FontStyle]::Bold)
$image = [IO.MemoryStream]::new()
try {
    $graphics.Clear([Drawing.Color]::White)
    $ink = [Drawing.Brushes]::Black
    $graphics.DrawString('PROJECTS', $font, $ink, 30, 18)
    $graphics.DrawString('REPORTS', $font, $ink, 245, 18)
    $graphics.DrawString('Budget Review', $font, $ink, 40, 125)
    $graphics.DrawString('OPEN', $font, $ink, 475, 165)
    $graphics.DrawString('OPEN ITEMS', $font, $ink, 740, 165)
    $bitmap.Save($image, [Drawing.Imaging.ImageFormat]::Bmp)
    $script = Join-Path $PSScriptRoot '../tools/Read-NovaQuickOCR.ps1'
    $result = (& $script -ImageBytes ($image.ToArray()) -IncludeRegions) | ConvertFrom-Json
    $regions = @($result.lines | ForEach-Object { $_.regions })
    $projects = @($regions | Where-Object text -eq 'PROJECTS')
    $reports = @($regions | Where-Object text -eq 'REPORTS')
    $title = @($regions | Where-Object text -eq 'Budget Review')
    $open = @($regions | Where-Object text -eq 'OPEN')
    if ($projects.Count -ne 1 -or $reports.Count -ne 1 -or $projects[0].bounds[2] -ge $reports[0].bounds[0]) {
        throw 'Neighboring labels must have separate, nonoverlapping bounds.'
    }
    if ($title.Count -ne 1 -or $title[0].bounds[0] -gt 0.1) { throw 'The multiword title should stay together.' }
    if ($open.Count -ne 1 -or $open[0].bounds[0] -lt 0.4 -or $open[0].bounds[2] -gt 0.6) {
        throw 'The OPEN label must point to its own area, apart from OPEN ITEMS.'
    }
    Write-Output 'Desktop OCR regions retain phrases and separate adjacent labels.'

    Add-Type -AssemblyName System.Windows.Forms
    $form = [Windows.Forms.Form]::new()
    $picture = [Windows.Forms.PictureBox]::new()
    try {
        $form.ClientSize = $bitmap.Size
        $form.TopMost = $true
        $picture.Dock = 'Fill'
        $picture.Image = $bitmap
        $form.Controls.Add($picture)
        $form.Show()
        $form.Activate()
        $form.Refresh()
        [Windows.Forms.Application]::DoEvents()
        $probe = Join-Path $PSScriptRoot '../tools/Find-NovaDesktopControl.ps1'
        $visible = (& $probe -Window $form.Handle.ToInt64() -Ocr) | ConvertFrom-Json
        $target = @($visible | Where-Object { $_.text -eq 'Budget Review' -and $_.source -eq 'ocr' })
        if ($target.Count -ne 1 -or $null -eq $target[0].x -or $null -eq $target[0].y) {
            throw 'The desktop OCR switch must return a positioned label from a live window.'
        }
        Write-Output 'Desktop OCR returns a positioned control from a live window.'
    } finally {
        $form.Dispose()
    }
} finally {
    $image.Dispose()
    $font.Dispose()
    $graphics.Dispose()
    $bitmap.Dispose()
}
