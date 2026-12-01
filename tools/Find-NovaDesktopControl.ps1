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
        if (!$c.Name -or $c.IsOffscreen -or !$c.IsEnabled -or $bounds.IsEmpty -or $bounds.Width -le 0 -or $bounds.Height -le 0) {continue}
        $item=@{text=$c.Name; role=$c.ControlType.ProgrammaticName; source='accessibility';
            screen_bounds=@{left=[int][Math]::Floor($bounds.Left);top=[int][Math]::Floor($bounds.Top);
                right=[int][Math]::Ceiling($bounds.Right);bottom=[int][Math]::Ceiling($bounds.Bottom)}}
        $point = [Windows.Point]::new(0.0, 0.0)
        if ($control.TryGetClickablePoint([ref]$point)) { $item.x=[int]$point.X; $item.y=[int]$point.Y }
        $item
    })
} else {
    Add-Type -AssemblyName System.Drawing
    $rect = [Surface+Rect]::new()
    if (![Surface]::GetWindowRect([IntPtr]$Window,[ref]$rect)) {throw 'Window bounds unavailable'}
    $bitmap=[Drawing.Bitmap]::new($rect.Right-$rect.Left,$rect.Bottom-$rect.Top)
    $graphics=[Drawing.Graphics]::FromImage($bitmap)
    $graphics.CopyFromScreen($rect.Left,$rect.Top,0,0,$bitmap.Size)
    $graphics.Dispose()
    $imagePath=[IO.Path]::GetTempFileName()
    try {
        $bitmap.Save($imagePath,[Drawing.Imaging.ImageFormat]::Png)
        $output=& '.venv-ocr/Scripts/python.exe' 'python/nova_ocr.py' '--desktop-image' $imagePath
        if($LASTEXITCODE){throw 'Desktop OCR worker failed'}
        $items=@(foreach($line in ($output|ConvertFrom-Json).lines){
            $b=$line.bounds
            @{text=$line.text;source='ocr';x=[int]($rect.Left+($b[0]+$b[2])*$bitmap.Width/2);y=[int]($rect.Top+($b[1]+$b[3])*$bitmap.Height/2);
              screen_bounds=@{left=[int][Math]::Floor($rect.Left+$b[0]*$bitmap.Width);top=[int][Math]::Floor($rect.Top+$b[1]*$bitmap.Height);
                right=[int][Math]::Ceiling($rect.Left+$b[2]*$bitmap.Width);bottom=[int][Math]::Ceiling($rect.Top+$b[3]*$bitmap.Height)}}
        })
    } finally {
        [IO.File]::Delete($imagePath)
        $bitmap.Dispose()
    }
}
if ([Surface]::GetForegroundWindow().ToInt64() -ne $Window) {throw 'Target changed during observation'}
ConvertTo-Json -InputObject $items -Depth 3 -Compress
