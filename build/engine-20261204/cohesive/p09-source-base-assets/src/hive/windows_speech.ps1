# Fixed native file recognizer for hive.speech_tools. One JSON request on stdin, one JSON result on stdout.
# Uses only System.Speech SpeechRecognitionEngine over SetInputToWaveFile: no microphone, no default audio device,
# no network, no model download. The Python caller supplies paths as data; nothing from the request is evaluated.
$ErrorActionPreference = 'Stop'

function Get-Stamp { [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ss.fffffffZ') }
function Get-Sha([string]$Path) { (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant() }
function Stop-With([string]$Code, [string]$Detail) {
    [Console]::Out.Write((@{ error = $Code; detail = $Detail } | ConvertTo-Json -Compress))
    exit 3
}

$engine = $null
try {
    $req = [Console]::In.ReadToEnd() | ConvertFrom-Json
    try { Add-Type -AssemblyName System.Speech } catch { Stop-With 'speech-assembly-unavailable' $_.Exception.Message }
    $info = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() |
        Where-Object { $_.Id -eq [string]$req.recognizer_id -and $_.Culture.Name -eq [string]$req.culture } |
        Select-Object -First 1
    if (-not $info) { Stop-With 'recognizer-unavailable' ('missing ' + [string]$req.recognizer_id) }

    $assembly = [System.Speech.Recognition.SpeechRecognitionEngine].Assembly
    $engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine($info)

    $choices = New-Object System.Speech.Recognition.Choices
    foreach ($phrase in @($req.phrases)) { [void]$choices.Add([string]$phrase) }
    $builder = New-Object System.Speech.Recognition.GrammarBuilder
    $builder.Culture = [System.Globalization.CultureInfo]::GetCultureInfo([string]$req.culture)
    $builder.Append($choices)
    $grammar = New-Object System.Speech.Recognition.Grammar($builder)
    $grammar.Name = 'hive-fixed-choices'
    $engine.LoadGrammar($grammar)

    $wav = [string]$req.wav
    $shaBefore = Get-Sha $wav
    $engine.SetInputToWaveFile($wav)
    $format = $engine.AudioFormat
    $started = Get-Stamp
    $result = $engine.Recognize([TimeSpan]::FromSeconds([double]$req.timeout_s))
    $ended = Get-Stamp
    $shaAfter = Get-Sha $wav

    $native = @{
        status = 'no-recognition'; text = $null; confidence = $null; audio_duration_s = $null; alternates = @()
    }
    if ($null -ne $result) {
        $native.status = 'recognized'
        $native.text = [string]$result.Text
        $native.confidence = [double]$result.Confidence
        if ($null -ne $result.Audio) { $native.audio_duration_s = [double]$result.Audio.Duration.TotalSeconds }
        $native.alternates = @($result.Alternates | Select-Object -First 3 |
            ForEach-Object { @{ text = [string]$_.Text; confidence = [double]$_.Confidence } })
    }
    $out = @{
        schema = 'hive-native-speech-v1'
        recognizer = @{
            id = $info.Id; description = $info.Description; culture = $info.Culture.Name; name = $info.Name
        }
        assembly = @{
            location = $assembly.Location; full_name = $assembly.FullName; sha256 = (Get-Sha $assembly.Location)
        }
        audio_format = @{
            encoding = [string]$format.EncodingFormat; sample_rate = [int]$format.SamplesPerSecond
            bits = [int]$format.BitsPerSample; channels = [int]$format.ChannelCount
        }
        wav_sha256_before = $shaBefore
        wav_sha256_after = $shaAfter
        recognition_started_at = $started
        recognition_ended_at = $ended
        result = $native
    }
    [Console]::Out.Write(($out | ConvertTo-Json -Depth 6 -Compress))
} catch {
    Stop-With 'native-failure' $_.Exception.Message
} finally {
    if ($null -ne $engine) { $engine.Dispose() }
}
