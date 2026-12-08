# Renders the Word report to PDF and page PNGs, to check its layout by eye.
#
#   .\scripts\render_report.ps1                    # every page -> $env:TEMP\report-render\page-NN.png
#   .\scripts\render_report.ps1 -Pages "1,25-27"   # only those pages
#   .\scripts\render_report.ps1 -UpdatePdf         # also replace docs\...Report.pdf with the new export
#
# The contents and figure lists get fresh page numbers in the PDF; the .docx is opened
# read-only and never changed.
#
# Takes about 20 seconds (Word opens and exports the 43 pages).
#
# Needs Microsoft Word (the export goes through Word, so the PDF matches what Word prints)
# and the project's .venv (pymupdf draws the pages). LibreOffice, pandoc and poppler are
# not installed on this machine.
param(
    [string]$Docx = "docs\BMDS2123 NLP 202609 - Report.docx",
    [string]$OutDir = (Join-Path $env:TEMP "report-render"),
    [string]$Pages = "",
    [int]$Dpi = 110,
    [switch]$UpdatePdf
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
# Plain [string]s: Word's ExportAsFixedFormat spins forever when handed the PSObject that
# Join-Path returns.
$docxPath = [string](Resolve-Path $Docx).Path
New-Item -ItemType Directory -Force $OutDir | Out-Null
$pdfPath = [string](Join-Path $OutDir "report.pdf")

$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
try {
    # Read-only, so the .docx is never modified; the page-number refresh is for the PDF only.
    $doc = $word.Documents.Open($docxPath, $false, $true, $false)
    foreach ($toc in $doc.TablesOfContents) { $toc.UpdatePageNumbers() | Out-Null }
    foreach ($tof in $doc.TablesOfFigures) { $tof.UpdatePageNumbers() | Out-Null }
    $doc.ExportAsFixedFormat($pdfPath, 17)   # 17 = wdExportFormatPDF
    $doc.Close(0)                            # 0 = don't save
} finally {
    $word.Quit()
    [System.Runtime.InteropServices.Marshal]::ReleaseComObject($word) | Out-Null
}

if ($UpdatePdf) {
    $target = [System.IO.Path]::ChangeExtension($docxPath, ".pdf")
    Copy-Item $pdfPath $target -Force
    Write-Host "Updated $target"
}

$py = Join-Path $root ".venv\Scripts\python.exe"
$script = @'
import sys, pathlib, pymupdf
pdf, out, pages, dpi = sys.argv[1], pathlib.Path(sys.argv[2]), sys.argv[3], int(sys.argv[4])
doc = pymupdf.open(pdf)
wanted = set()
for part in filter(None, pages.split(",")):
    a, _, b = part.partition("-")
    wanted.update(range(int(a), int(b or a) + 1))
for old in out.glob("page-*.png"):
    old.unlink()
for n in sorted(wanted) or range(1, doc.page_count + 1):
    if 1 <= n <= doc.page_count:
        path = out / f"page-{n:02d}.png"
        doc[n - 1].get_pixmap(dpi=dpi).save(path)
        print(path)
print(f"{doc.page_count} pages in {pdf}")
'@
$tmp = Join-Path $OutDir "render_pages.py"
Set-Content -Path $tmp -Value $script -Encoding utf8
& $py -I $tmp $pdfPath $OutDir $Pages $Dpi
if ($LASTEXITCODE -ne 0) { throw "page rendering failed" }
