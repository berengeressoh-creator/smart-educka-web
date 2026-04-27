$projectRoot = 'C:\MesProjets\Samol Technologies\smart_educka'
$pgBin = 'C:\Program Files\PostgreSQL\17\bin'
$dataDir = 'C:\Program Files\PostgreSQL\17\data'

$env:DJANGO_DB_ENGINE = 'postgres'
$env:DJANGO_DB_NAME = 'smart_educka_db'
$env:DJANGO_DB_USER = 'smart_user'
$env:DJANGO_DB_PASSWORD = 'MotDePasseFort123'
$env:DJANGO_DB_HOST = 'localhost'
$env:DJANGO_DB_PORT = '5432'

$ready = & "$pgBin\pg_isready.exe" -h localhost -p 5432 -U smart_user 2>$null
if ($LASTEXITCODE -ne 0) {
    & "$pgBin\pg_ctl.exe" start -D $dataDir -l "$dataDir\server.log" -o '"-p 5432"'
    Start-Sleep -Seconds 2
}

Set-Location $projectRoot
& '.\venv\Scripts\python.exe' manage.py runserver 0.0.0.0:8000
