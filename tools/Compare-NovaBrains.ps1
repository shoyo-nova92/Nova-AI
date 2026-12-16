param([ValidateSet('chatgpt','nemotron')][string[]]$Arms=@('chatgpt','nemotron'),[ValidateSet('Folder','Read')][string]$Task='Folder')
$ErrorActionPreference='Stop'
$root=(Resolve-Path "$PSScriptRoot/..").Path
$case=Join-Path $root ("local/experiment-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $case | Out-Null
$previousArm=$env:NOVA_EXPERIMENT_ARM
$previousPath=$env:PATH
Push-Location $root
try {
    $env:PATH="C:\msys64\ucrt64\bin;"+$env:PATH
    foreach($arm in $Arms) {
        $env:NOVA_EXPERIMENT_ARM=$arm
        $target=Join-Path $case ([guid]::NewGuid().ToString("N"))
        $prompt="Create an empty folder at the exact absolute path $target"
        if ($Task -eq 'Read') {
            $marker="NOVA-"+[guid]::NewGuid().ToString("N")
            $target+=".txt"
            Set-Content -LiteralPath $target -Value $marker -Encoding ascii
            $prompt="Read the text file at $target and tell me the exact code written inside it."
        }
        $timer=[Diagnostics.Stopwatch]::StartNew()
        $transcript=@($prompt, "Q") |
            & "$root/build-release/Nova.exe" --text 2>&1
        $exit=$LASTEXITCODE
        $timer.Stop()
        $transcript | Set-Content "$case/$arm.txt"
        $calls=@($transcript | Select-String '\[LLM\] role=')
        $passed=if($Task -eq 'Read'){
            [bool]($transcript | Select-String ("\[GOAL_COMPLETED\].*" + [regex]::Escape($marker)))
        } else {
            (Test-Path -LiteralPath $target -PathType Container) -and @(Get-ChildItem -Force -LiteralPath $target).Count -eq 0
        }
        $efficiency=[string]($transcript | Select-String '\[EFFICIENCY\]' | Select-Object -Last 1)
        $actions=if($efficiency -match '\bactions=(\d+)'){[int]$Matches[1]}
        [pscustomobject]@{Arm=$arm;Task=$Task;Passed=$passed;Actions=$actions;Seconds=[math]::Round($timer.Elapsed.TotalSeconds,2);
            ModelCalls=$calls.Count;Fallbacks=@($transcript | Select-String '\[LLM_MODEL_FAILOVER\]').Count;ExitCode=$exit;Transcript="$case/$arm.txt"} |
            Tee-Object -Variable result
        $result | ConvertTo-Json | Set-Content "$case/$arm.json"
    }
} finally {
    Pop-Location
    $env:NOVA_EXPERIMENT_ARM=$previousArm
    $env:PATH=$previousPath
}
