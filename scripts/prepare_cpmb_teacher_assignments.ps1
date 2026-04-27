param(
    [Parameter(Mandatory = $true)]
    [string]$ClassesXls,

    [Parameter(Mandatory = $true)]
    [string]$AssignmentsXls,

    [Parameter(Mandatory = $true)]
    [string]$OutputXls,

    [Parameter(Mandatory = $true)]
    [string]$OutputCsv
)

$ErrorActionPreference = 'Stop'

function Normalize-Header {
    param([string]$Value)
    if (-not $Value) { return '' }
    return (($Value -replace '\s+', '').ToLowerInvariant())
}

$excel = New-Object -ComObject Excel.Application
$excel.Visible = $false
$excel.DisplayAlerts = $false

try {
    $classBook = $excel.Workbooks.Open($ClassesXls)
    try {
        $classSheet = $classBook.Worksheets.Item(1)
        $classRange = $classSheet.UsedRange
        $classMap = @{}

        for ($row = 2; $row -le $classRange.Rows.Count; $row++) {
            $classId = ($classSheet.Cells.Item($row, 1).Text).Trim()
            $label = ($classSheet.Cells.Item($row, 2).Text).Trim()
            if ($classId) {
                $classMap[$classId] = $label
            }
        }
    }
    finally {
        $classBook.Close($false)
    }

    Copy-Item -LiteralPath $AssignmentsXls -Destination $OutputXls -Force

    $assignBook = $excel.Workbooks.Open($OutputXls)
    try {
        $sheet = $assignBook.Worksheets.Item(1)
        $used = $sheet.UsedRange

        $headerMap = @{}
        for ($col = 1; $col -le $used.Columns.Count; $col++) {
            $header = Normalize-Header (($sheet.Cells.Item(1, $col).Text).Trim())
            if ($header) {
                $headerMap[$header] = $col
            }
        }

        $niveauCol = $headerMap['libelléniveau']
        if (-not $niveauCol) { $niveauCol = $headerMap['libelleniveau'] }
        $teacherCol = $headerMap['nometprénomanim']
        if (-not $teacherCol) { $teacherCol = $headerMap['nometprenomanim'] }
        $classIdCol = $headerMap['idclasse']
        $classLabelCol = $headerMap['libelléclasse']
        if (-not $classLabelCol) { $classLabelCol = $headerMap['libelleclasse'] }

        if (-not $teacherCol -or -not $classIdCol -or -not $classLabelCol) {
            throw "Colonnes attendues introuvables dans le fichier d'affectations."
        }

        $rows = New-Object System.Collections.Generic.List[object]
        $missingIds = New-Object 'System.Collections.Generic.HashSet[string]'
        $filled = 0

        for ($row = 2; $row -le $used.Rows.Count; $row++) {
            $niveau = if ($niveauCol) { ($sheet.Cells.Item($row, $niveauCol).Text).Trim() } else { '' }
            $teacher = ($sheet.Cells.Item($row, $teacherCol).Text).Trim()
            $classId = ($sheet.Cells.Item($row, $classIdCol).Text).Trim()
            $classLabel = ''

            if ($classId -and $classMap.ContainsKey($classId)) {
                $classLabel = $classMap[$classId]
                $filled += 1
            }
            elseif ($classId) {
                [void]$missingIds.Add($classId)
            }

            $sheet.Cells.Item($row, $classLabelCol).Value2 = $classLabel

            if ($teacher -or $classId -or $classLabel) {
                $rows.Add([pscustomobject]@{
                    LibelleNiveau = $niveau
                    NomEtPrenomAnim = $teacher
                    IDClasse = $classId
                    LibelleClasse = $classLabel
                }) | Out-Null
            }
        }

        $assignBook.Save()
        $rows | Export-Csv -LiteralPath $OutputCsv -NoTypeInformation -Encoding UTF8

        Write-Output ("rows=" + $rows.Count)
        Write-Output ("filled_labels=" + $filled)
        Write-Output ("missing_class_ids=" + $missingIds.Count)
        if ($missingIds.Count -gt 0) {
            Write-Output "missing_ids_list:"
            $missingIds | Sort-Object | ForEach-Object { Write-Output $_ }
        }
        Write-Output ("output_xls=" + $OutputXls)
        Write-Output ("output_csv=" + $OutputCsv)
    }
    finally {
        $assignBook.Close($true)
    }
}
finally {
    $excel.Quit()
    [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($excel)
}
