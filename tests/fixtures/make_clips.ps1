# Speak every sentence in sentences.json and extra_clips.json with the built-in
# zh-TW Windows voice, saving 16 kHz mono WAV files as clip_<id>.wav.
# Keep this file ASCII-only: Windows PowerShell 5.1 misreads BOM-less UTF-8 scripts.
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File make_clips.ps1 -OutDir <folder>
param([string]$OutDir)
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$voice = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -eq 'zh-TW' } | Select-Object -First 1
if ($null -eq $voice) { Write-Error 'No zh-TW voice installed (needs Microsoft Hanhan Desktop)'; exit 1 }
$s.SelectVoice($voice.VoiceInfo.Name)
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
New-Item -ItemType Directory -Force $OutDir | Out-Null
$items = @()
foreach ($name in @('sentences.json', 'extra_clips.json')) {
  $text = [System.IO.File]::ReadAllText((Join-Path $PSScriptRoot $name), [System.Text.Encoding]::UTF8)
  foreach ($x in ($text | ConvertFrom-Json)) { $items += $x }
}
foreach ($it in $items) {
  $s.SetOutputToWaveFile((Join-Path $OutDir ("clip_" + $it.id + ".wav")), $fmt)
  $s.Speak($it.text)
}
$s.SetOutputToNull()
