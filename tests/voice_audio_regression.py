"""Offline synthetic-audio acceptance for the real SAPI interruption pipeline.

Synthesizes controlled local fixtures to WAV files without a speaker, then feeds
those files through the same recognizer, grammar and result gate used by Nova.
No microphone, provider, phone, message or real user task is touched. Synthetic
speech is not a substitute for live-device/echo acceptance.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile


def run(binary, output=None):
    fixtures = [
        ("background_conversation", "Could you stop that video please? I am talking to my colleague about lunch.", False),
        ("bare_repeated_commands", "Please wait for me. Stop, stop, stop. We will pause the meeting now.", False),
        ("mention_not_address", "Nova is the name of our project. I told someone to stop, but I am not addressing the assistant.", False),
        ("different_addressee", "Hey Noah, stop.", False),
        ("wake_name_only", "Hey Nova.", False),
        ("addressed_stop", "Nova, stop.", True),
        ("addressed_pause", "Hey Nova, pause.", True),
        ("addressed_repeated_stop", "Nova, stop stop.", True),
    ]
    results = []
    with tempfile.TemporaryDirectory(prefix="nova-offline-voice-") as temporary:
        root = Path(temporary)
        records = [{"name":name, "text":text, "path":str(root/(name+".wav"))} for name,text,_ in fixtures]
        manifest=root/"fixtures.json"
        manifest.write_text(json.dumps(records), encoding="utf-8")
        script=root/"synthesize.ps1"
        script.write_text(r'''param([string]$Manifest)
$ErrorActionPreference = 'Stop'
$voice = New-Object -ComObject SAPI.SpVoice
$fixtures = Get-Content -LiteralPath $Manifest -Raw | ConvertFrom-Json
foreach ($fixture in $fixtures) {
    $stream = New-Object -ComObject SAPI.SpFileStream
    $stream.Format.Type = 18
    $stream.Open($fixture.path, 3, $false)
    $voice.AudioOutputStream = $stream
    [void]$voice.Speak($fixture.text, 0)
    $stream.Close()
}
$voice.Voice.GetDescription()
''',encoding="utf-8")
        created=subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-ExecutionPolicy","Bypass","-File",str(script),str(manifest)],capture_output=True,text=True,timeout=60,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if created.returncode:
            raise RuntimeError("Offline WAV synthesis unavailable: "+created.stderr.strip())
        for record,(_,_,expected) in zip(records,fixtures):
            observed=subprocess.run([str(binary),"--recognition-replay",record["path"]],capture_output=True,text=True,timeout=40)
            try: payload=json.loads(observed.stdout.strip())
            except ValueError: payload={"completed":False,"error":"Recognizer returned no JSON", "stderr":observed.stderr[-1000:]}
            count=payload.get("interruptions",0)
            passed=observed.returncode==0 and payload.get("completed") and ((count==1) if expected else (count==0))
            results.append({"case":record["name"],"expected_interrupt":expected,"passed":bool(passed),"observed":payload})
    report={"test_kind":"offline_synthetic_audio_real_sapi","speaker_output":False,"microphone_input":False,
            "synthesis_voice":created.stdout.strip(),"passed":all(row["passed"] for row in results),"cases":results,
            "remaining_acceptance":"Natural voice, real microphone, accents, speaker echo and acoustic false-positive rates remain live acceptance tests."}
    if output:
        output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2))
    return report["passed"]


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("binary",type=Path)
    parser.add_argument("--output",type=Path)
    args=parser.parse_args()
    if os.name!="nt": raise SystemExit("Offline SAPI acceptance requires Windows")
    raise SystemExit(0 if run(args.binary.resolve(),args.output) else 1)
