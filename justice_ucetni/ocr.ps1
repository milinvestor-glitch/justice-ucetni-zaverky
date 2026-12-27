param([string]$ListFile)
# Windows OCR (cs). Vstup: textový soubor se seznamem PNG (1 na řádek). Pro každý PNG zapíše <png>.tsv: y<TAB>x<TAB>slovo
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | ? { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $task.Wait(-1) | Out-Null; $task.Result }
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$lang = New-Object Windows.Globalization.Language 'cs'
$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
foreach ($p in Get-Content -Encoding UTF8 $ListFile) {
  $out = "$p.tsv"
  if (Test-Path $out) { continue }
  try {
    $f = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync([IO.Path]::GetFullPath($p))) ([Windows.Storage.StorageFile])
    $s = Await ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $d = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $b = Await ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $r = Await ($eng.RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult])
    $sb = New-Object System.Text.StringBuilder
    foreach ($l in $r.Lines) { foreach ($w in $l.Words) { $line = [string][int]$w.BoundingRect.Y + "`t" + [string][int]$w.BoundingRect.X + "`t" + $w.Text; $null = $sb.AppendLine($line) } }
    [IO.File]::WriteAllText($out, $sb.ToString(), (New-Object System.Text.UTF8Encoding $false))
    $s.Dispose()
  } catch { Write-Output "ERR $p $_" }
}
Write-Output "OCR DONE"
