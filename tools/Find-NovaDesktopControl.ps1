param([long]$Window, [switch]$Ocr)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type @"
using System;
using System.Runtime.InteropServices;
public static class Surface {
 [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
 [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
 [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out Rect r);
 public struct Rect {public int Left, Top, Right, Bottom;}
}
"@
$null = [Surface]::SetProcessDPIAware()
if ([Surface]::GetForegroundWindow().ToInt64() -ne $Window) {throw 'Target lost focus'}
$items = @()
if (!$Ocr) {
    Add-Type -AssemblyName UIAutomationClient
    $root = [Windows.Automation.AutomationElement]::FromHandle([IntPtr]$Window)
    $controls = $root.FindAll([Windows.Automation.TreeScope]::Descendants,[Windows.Automation.Condition]::TrueCondition)
    $items = @(for ($i=0; $i -lt [Math]::Min($controls.Count,1200); $i++) {
        $control=$controls.Item($i)
        $c=$control.Current
        $bounds=$c.BoundingRectangle
        $isImage = $c.ControlType -eq [Windows.Automation.ControlType]::Image
        if ((!$c.Name -and !$isImage) -or $c.IsOffscreen -or !$c.IsEnabled -or $bounds.IsEmpty -or $bounds.Width -le 0 -or $bounds.Height -le 0) {continue}
        $item=@{text=$c.Name; role=$c.ControlType.ProgrammaticName; source='accessibility';
            screen_bounds=@{left=[int][Math]::Floor($bounds.Left);top=[int][Math]::Floor($bounds.Top);
                right=[int][Math]::Ceiling($bounds.Right);bottom=[int][Math]::Ceiling($bounds.Bottom)}}
        $selected = $null
        if ($control.TryGetCurrentPattern([Windows.Automation.SelectionItemPattern]::Pattern,[ref]$selected)) {
            $item.selected = $selected.Current.IsSelected
        }
        $point = [Windows.Point]::new(0.0, 0.0)
        if ($c.Name -and $control.TryGetClickablePoint([ref]$point)) { $item.x=[int]$point.X; $item.y=[int]$point.Y }
        $item
    })
} else {
    Add-Type -AssemblyName System.Drawing
    $rect = [Surface+Rect]::new()
    if (![Surface]::GetWindowRect([IntPtr]$Window,[ref]$rect)) {throw 'Window bounds unavailable'}
    $width = $rect.Right - $rect.Left
    $height = $rect.Bottom - $rect.Top
    if ($width -le 0 -or $height -le 0 -or ([long]$width * $height) -gt 16000000) {throw 'Window bounds are invalid for OCR'}
    $bitmap = [Drawing.Bitmap]::new($width,$height)
    $image = [IO.MemoryStream]::new()
    try {
        $graphics = [Drawing.Graphics]::FromImage($bitmap)
        try { $graphics.CopyFromScreen($rect.Left,$rect.Top,0,0,$bitmap.Size) }
        finally { $graphics.Dispose() }
        if ([Surface]::GetForegroundWindow().ToInt64() -ne $Window) {throw 'Target lost focus during capture'}
        $bitmap.Save($image,[Drawing.Imaging.ImageFormat]::Bmp)
        $recognized = (& (Join-Path $PSScriptRoot 'Read-NovaQuickOCR.ps1') -ImageBytes ($image.ToArray()) -IncludeRegions) | ConvertFrom-Json
        $items = @(foreach ($line in $recognized.lines) {
            $segments = @($line.regions)
            if ($segments.Count -gt 1) { $segments += $line }
            foreach ($segment in $segments) {
                $b = $segment.bounds
                $item = @{text=$segment.text;source='ocr';screen_bounds=@{
                    left=[int][Math]::Floor($rect.Left+$b[0]*$width);top=[int][Math]::Floor($rect.Top+$b[1]*$height)
                    right=[int][Math]::Ceiling($rect.Left+$b[2]*$width);bottom=[int][Math]::Ceiling($rect.Top+$b[3]*$height)}}
                if ($segment -ne $line) {
                    $item.x = [int]($rect.Left+($b[0]+$b[2])*$width/2)
                    $item.y = [int]($rect.Top+($b[1]+$b[3])*$height/2)
                }
                $item
            }
        })
        $current = [Surface+Rect]::new()
        if (![Surface]::GetWindowRect([IntPtr]$Window,[ref]$current) -or !$current.Equals($rect)) {
            throw 'Window moved during observation'
        }
    } finally {
        $image.Dispose()
        $bitmap.Dispose()
    }
}
if ([Surface]::GetForegroundWindow().ToInt64() -ne $Window) {throw 'Target changed during observation'}
ConvertTo-Json -InputObject $items -Depth 5 -Compress
