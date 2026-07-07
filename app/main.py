import json
import os
import asyncio
import hashlib
from datetime import datetime
from pathlib import Path
from typing import List, Optional
from urllib.parse import quote
import shutil

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.requests import Request

app = FastAPI(title="Emulator Save Sync", version="0.1.0")

BASE_DIR = Path(__file__).resolve().parent.parent
# Save config.json in SAVE_ROOT if defined (e.g. inside Docker volume) to ensure persistence
SAVE_ROOT_ENV = os.getenv("SAVE_ROOT")
if SAVE_ROOT_ENV:
    CONFIG_PATH = Path(SAVE_ROOT_ENV).expanduser().resolve() / "config.json"
else:
    CONFIG_PATH = BASE_DIR / "config.json"
DEFAULT_CONFIG = {
    "server_host": os.getenv("SERVER_HOST", "0.0.0.0"),
    "server_port": int(os.getenv("SERVER_PORT", "8000")),
    "save_root": os.getenv("SAVE_ROOT", str(BASE_DIR / "data")),
    "steamgriddb_api_key": os.getenv("STEAMGRIDDB_API_KEY", ""),
}


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        return DEFAULT_CONFIG.copy()
    try:
        stored = json.loads(CONFIG_PATH.read_text())
    except Exception:
        stored = {}
    merged = DEFAULT_CONFIG.copy()
    merged.update({k: v for k, v in stored.items() if v not in (None, "")})
    return merged


def save_config(config: dict) -> dict:
    merged = load_config()
    merged.update(config)
    CONFIG_PATH.write_text(json.dumps(merged, indent=2))
    return merged


def get_data_dir() -> Path:
    data_dir = Path(load_config()["save_root"]).expanduser().resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")

templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))


def _safe_name(name: str) -> str:
    return name.replace("/", "_").replace("\\", "_")


def _game_dir(game_slug: str) -> Path:
    path = get_data_dir() / _safe_name(game_slug)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _calculate_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(8192):
            h.update(chunk)
    return h.hexdigest()


def _load_game_metadata(game_slug: str) -> dict:
    meta_path = _game_dir(game_slug) / ".metadata.json"
    if not meta_path.exists():
        return {}
    try:
        return json.loads(meta_path.read_text())
    except Exception:
        return {}


def _save_game_metadata(game_slug: str, metadata: dict) -> None:
    meta_path = _game_dir(game_slug) / ".metadata.json"
    meta_path.write_text(json.dumps(metadata, indent=2))


def _backup_file(game_slug: str, filename: str) -> None:
    game_dir = _game_dir(game_slug)
    file_path = game_dir / filename
    if not file_path.exists() or not file_path.is_file():
        return

    backups_dir = game_dir / "backups"
    backups_dir.mkdir(exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_path = backups_dir / f"{filename}.{timestamp}.bak"
    shutil.copy2(file_path, backup_path)

    # Keep only the 5 most recent backups for this specific file
    backups = sorted(
        [p for p in backups_dir.glob(f"{filename}.*.bak") if p.is_file()],
        key=lambda p: p.stat().st_mtime
    )
    while len(backups) > 5:
        oldest = backups.pop(0)
        oldest.unlink()


def _list_game_files(game_slug: str) -> List[dict]:
    game_dir = _game_dir(game_slug)
    files = []
    metadata = _load_game_metadata(game_slug)
    files_metadata = metadata.get("files", {})
    
    metadata_updated = False
    for child in sorted(game_dir.iterdir()):
        if child.is_file() and not child.name.startswith("."):
            name = child.name
            file_meta = files_metadata.get(name, {})
            # If metadata is missing or stale, regenerate it
            if not file_meta or file_meta.get("size") != child.stat().st_size:
                sha = _calculate_sha256(child)
                file_meta = {
                    "size": child.stat().st_size,
                    "mtime": child.stat().st_mtime,
                    "sha256": sha
                }
                if "files" not in metadata:
                    metadata["files"] = {}
                metadata["files"][name] = file_meta
                metadata_updated = True
            
            files.append({
                "name": name,
                "size": child.stat().st_size,
                "path": name,
                "mtime": file_meta.get("mtime", child.stat().st_mtime),
                "sha256": file_meta.get("sha256", ""),
                "uploaded_by": file_meta.get("uploaded_by", "Unknown"),
                "uploaded_at": file_meta.get("uploaded_at")
            })
            
    if metadata_updated:
        _save_game_metadata(game_slug, metadata)
        
    return files


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    data_dir = get_data_dir()
    games = [p.name for p in sorted(data_dir.iterdir(), key=lambda p: p.name) if p.is_dir()]
    return templates.TemplateResponse("index.html", {"request": request, "games": games, "config": load_config()})


@app.get("/health")
async def healthcheck():
    return JSONResponse(content={"status": "ok"})


@app.get("/api/config")
async def get_runtime_config():
    return JSONResponse(content=load_config())


@app.post("/api/config")
async def set_runtime_config(payload: dict):
    config = save_config(payload)
    return JSONResponse(content=config)


@app.get("/api/games")
async def list_games():
    data_dir = get_data_dir()
    games = [p.name for p in sorted(data_dir.iterdir(), key=lambda p: p.name) if p.is_dir()]
    return JSONResponse(content={"games": games})


@app.post("/api/games/{game_slug}/upload")
async def upload_save(game_slug: str, file: List[UploadFile] = File(...), platform: Optional[str] = Form(None), device_name: Optional[str] = Form(None)):
    dest_dir = _game_dir(game_slug)
    saved_files = []
    metadata = _load_game_metadata(game_slug)
    if "files" not in metadata:
        metadata["files"] = {}

    for upload in file:
        filename = upload.filename or "save.bin"
        _backup_file(game_slug, filename)
        content = await upload.read()
        dest_path = dest_dir / filename
        dest_path.write_bytes(content)
        
        sha = _calculate_sha256(dest_path)
        metadata["files"][filename] = {
            "size": dest_path.stat().st_size,
            "mtime": dest_path.stat().st_mtime,
            "sha256": sha,
            "uploaded_by": device_name or "Web Interface",
            "uploaded_at": datetime.now().timestamp()
        }
        saved_files.append(dest_path.name)

    _save_game_metadata(game_slug, metadata)
    return JSONResponse(content={"status": "ok", "saved_files": saved_files, "platform": platform})


@app.get("/api/games/{game_slug}/files")
async def list_game_files(game_slug: str):
    if not _game_dir(game_slug).exists():
        raise HTTPException(status_code=404, detail="Game not found")
    metadata = _load_game_metadata(game_slug)
    return JSONResponse(content={
        "game": game_slug,
        "files": _list_game_files(game_slug),
        "client_config": metadata.get("client_config", {}),
        "client_configs": metadata.get("client_configs", {})
    })


@app.get("/api/games/{game_slug}/download")
async def download_save(game_slug: str, filename: str):
    path = _game_dir(game_slug) / filename
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path=path, filename=filename)


@app.get("/api/steamgriddb/search")
async def steamgriddb_search(q: str):
    api_key = load_config().get("steamgriddb_api_key") or os.getenv("STEAMGRIDDB_API_KEY", "")
    if not api_key:
        raise HTTPException(status_code=400, detail="SteamGridDB API key is not configured")

    encoded_term = quote(q, safe="")
    endpoints = [
        f"https://api.steamgriddb.com/v2/search/autocomplete/{encoded_term}",
        f"https://www.steamgriddb.com/api/v2/search/autocomplete/{encoded_term}",
    ]
    headers = {"Authorization": f"Bearer {api_key}"}
    data = []

    async with httpx.AsyncClient(timeout=10.0) as client:
        for url in endpoints:
            try:
                response = await client.get(url, headers=headers)
                if response.status_code == 404:
                    continue
                response.raise_for_status()
                data = response.json().get("data", [])
                break
            except Exception:
                continue

        if not data:
            return JSONResponse(content={"results": []})

        async def get_game_cover(game_item):
            game_id = game_item.get("id")
            if not game_id:
                return None
            
            grid_endpoints = [
                f"https://api.steamgriddb.com/v2/grids/game/{game_id}",
                f"https://www.steamgriddb.com/api/v2/grids/game/{game_id}",
            ]
            for grid_url in grid_endpoints:
                try:
                    res = await client.get(grid_url, headers=headers)
                    if res.status_code == 404:
                        continue
                    res.raise_for_status()
                    grid_data = res.json()
                    if grid_data.get("success") and grid_data.get("data"):
                        grids = grid_data["data"]
                        if grids:
                            # Prefer 'thumb' for faster client loading, fallback to 'url'
                            first_grid = grids[0]
                            return first_grid.get("thumb") or first_grid.get("url")
                except Exception:
                    continue
            return None

        # Fetch all covers concurrently
        tasks = [get_game_cover(item) for item in data[:12]]
        covers = await asyncio.gather(*tasks)

        results = []
        for item, cover_url in zip(data[:12], covers):
            results.append(
                {
                    "name": item.get("name", ""),
                    "slug": item.get("slug") or item.get("name", ""),
                    "image_url": cover_url,
                }
            )

    return JSONResponse(content={"results": results})


@app.delete("/api/games/{game_slug}/files/{filename}")
async def delete_save_file(game_slug: str, filename: str):
    safe_name = Path(filename).name
    path = _game_dir(game_slug) / safe_name
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    path.unlink()
    return JSONResponse(content={"status": "ok", "deleted": safe_name})


@app.delete("/api/games/{game_slug}")
async def delete_game(game_slug: str):
    game_dir = get_data_dir() / _safe_name(game_slug)
    if not game_dir.exists() or not game_dir.is_dir():
        raise HTTPException(status_code=404, detail="Game not found")
    shutil.rmtree(game_dir)
    return JSONResponse(content={"status": "ok", "deleted": game_slug})


@app.get("/api/games/{game_slug}/backups")
async def list_backups(game_slug: str):
    game_dir = _game_dir(game_slug)
    backups_dir = game_dir / "backups"
    if not backups_dir.exists() or not backups_dir.is_dir():
        return JSONResponse(content={"backups": []})
    
    backups = []
    for child in sorted(backups_dir.iterdir()):
        if child.is_file() and child.name.endswith(".bak"):
            backups.append({
                "name": child.name,
                "size": child.stat().st_size,
                "mtime": child.stat().st_mtime
            })
    # Sort backups by mtime descending (newest first)
    backups.sort(key=lambda x: x["mtime"], reverse=True)
    return JSONResponse(content={"game": game_slug, "backups": backups})


@app.post("/api/games/{game_slug}/backups/restore")
async def restore_backup(game_slug: str, payload: dict):
    backup_filename = payload.get("backup_filename")
    if not backup_filename:
        raise HTTPException(status_code=400, detail="backup_filename is required")
        
    game_dir = _game_dir(game_slug)
    backup_path = game_dir / "backups" / backup_filename
    if not backup_path.exists() or not backup_path.is_file():
        raise HTTPException(status_code=404, detail="Backup file not found")
        
    # Format of backup filename: {filename}.{timestamp}.bak
    parts = backup_filename.split(".")
    if len(parts) < 3 or parts[-1] != "bak":
        raise HTTPException(status_code=400, detail="Invalid backup filename format")
        
    original_filename = ".".join(parts[:-2])
    original_path = game_dir / original_filename
    
    # Back up current file before restoring
    if original_path.exists():
        _backup_file(game_slug, original_filename)
        
    shutil.copy2(backup_path, original_path)
    return JSONResponse(content={"status": "ok", "restored": original_filename})


@app.delete("/api/games/{game_slug}/backups/{filename}")
async def delete_backup(game_slug: str, filename: str):
    safe_name = Path(filename).name
    path = _game_dir(game_slug) / "backups" / safe_name
    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="Backup file not found")
    path.unlink()
    return JSONResponse(content={"status": "ok", "deleted": safe_name})


@app.post("/api/games/{game_slug}/client-config")
async def save_client_config(game_slug: str, payload: dict):
    if not _game_dir(game_slug).exists():
        raise HTTPException(status_code=404, detail="Game not found")
    
    metadata = _load_game_metadata(game_slug)
    device_name = payload.get("device_name", "") or "default"
    
    client_configs = metadata.get("client_configs", {})
    client_configs[device_name] = {
        "local_path": payload.get("local_path", ""),
        "platform": payload.get("platform", "linux"),
        "device_name": device_name
    }
    metadata["client_configs"] = client_configs
    
    metadata["client_config"] = {
        "local_path": payload.get("local_path", ""),
        "platform": payload.get("platform", "linux"),
        "device_name": device_name
    }
    _save_game_metadata(game_slug, metadata)
    
    return JSONResponse(content={"status": "ok", "client_config": metadata["client_config"]})


@app.get("/api/games/{game_slug}/generate-script")
async def generate_script(game_slug: str, request: Request, local_path: str, platform: str, device_name: Optional[str] = None):
    if not _game_dir(game_slug).exists():
        raise HTTPException(status_code=404, detail="Game not found")
        
    files = _list_game_files(game_slug)
    filenames = [f["name"] for f in files]
    if not filenames:
        filenames = ["save.sav"]
        
    base_url = str(request.base_url).rstrip("/")
    dev_name = device_name or ("Linux Client" if platform == "linux" else "Windows Client")
    encoded_slug = quote(game_slug)
    
    if platform == "windows":
        files_str = ", ".join(f'"{name}"' for name in filenames)
        script_content = f'''$ServerUrl = "{base_url}"
$GameSlug = "{game_slug}"
$LocalPath = "{local_path}"
$Files = @({files_str})
$DeviceName = "{dev_name}"

Write-Host "Sincronizando partidas guardadas para $GameSlug..."

# 1. Descargar cada archivo desde el servidor
foreach ($File in $Files) {{
    Write-Host "Descargando $File de $ServerUrl..."
    try {{
        if (-not (Test-Path $LocalPath)) {{
            New-Item -ItemType Directory -Force -Path $LocalPath | Out-Null
        }}
        $Url = "$ServerUrl/api/games/{encoded_slug}/download?filename=$File"
        Invoke-WebRequest -Uri $Url -OutFile "$LocalPath\\$File" -ErrorAction Stop
    }} catch {{
        Write-Warning "No se pudo descargar $File o no existe en el servidor."
    }}
}}

# 2. Instrucción para iniciar el juego (opcional)
# Descomenta y edita la siguiente línea si deseas abrir el emulador directamente:
# Start-Process -FilePath "C:\\Ruta\\Al\\Emulador.exe" -ArgumentList "C:\\Ruta\\Al\\Juego.zip" -Wait

# 3. Subir las partidas modificadas de vuelta al servidor al terminar
Write-Host "Subiendo partidas guardadas actualizadas al servidor..."
$FileFound = $false
foreach ($File in $Files) {{
    $FullPath = "$LocalPath\\$File"
    if (Test-Path $FullPath) {{
        $FileFound = $true
        Write-Host "Subiendo $File..."
        try {{
            Invoke-RestMethod -Uri "$ServerUrl/api/games/{encoded_slug}/upload" -Method Post -Form @{{
                file = Get-Item -Path $FullPath
                device_name = $DeviceName
            }}
        }} catch {{
            Write-Error "Error al subir $File."
        }}
    }}
}}

if ($FileFound) {{
    Write-Host "Sincronización de subida completada con éxito."
}} else {{
    Write-Warning "No se encontraron archivos locales para subir."
}}

Read-Host -Prompt "Presiona Enter para salir..."
'''
        headers = {
            "Content-Disposition": f"attachment; filename=sync_{game_slug}.ps1"
        }
        return HTMLResponse(content=script_content, headers=headers, media_type="text/plain")
        
    else:
        files_str = " ".join(f'"{name}"' for name in filenames)
        script_content = f'''#!/bin/bash
SERVER_URL="{base_url}"
GAME_SLUG="{game_slug}"
LOCAL_PATH="{local_path}"
FILES=({files_str})
DEVICE_NAME="{dev_name}"

echo "Sincronizando partidas guardadas para $GAME_SLUG..."

# 1. Crear directorio local si no existe
mkdir -p "$LOCAL_PATH"

# 2. Descargar cada archivo desde el servidor
for FILE in "${{FILES[@]}}"; do
  echo "Descargando $FILE de $SERVER_URL..."
  curl -s -L -f -o "$LOCAL_PATH/$FILE" "$SERVER_URL/api/games/{encoded_slug}/download?filename=$FILE"
done

# 3. Instrucción para iniciar el juego (opcional)
# Descomenta y edita la siguiente línea para abrir el juego de forma automática:
# flatpak run org.yuzu_emu.yuzu --game-path "/ruta/al/juego"

echo "Sincronización de bajada completada."
echo "Para cancelar la subida de vuelta al cerrar, presiona Ctrl+C ahora."
read -p "Presiona Enter para continuar con la subida de vuelta al servidor..."

# 4. Subir los archivos modificados de vuelta al servidor
CURL_ARGS=()
for FILE in "${{FILES[@]}}"; do
  if [ -f "$LOCAL_PATH/$FILE" ]; then
    CURL_ARGS+=("-F" "file=@$LOCAL_PATH/$FILE")
  fi
done

if [ ${{#CURL_ARGS[@]}} -gt 0 ]; then
  echo "Subiendo partidas guardadas al servidor..."
  curl -s "${{CURL_ARGS[@]}}" -F "device_name=$DEVICE_NAME" "$SERVER_URL/api/games/{encoded_slug}/upload"
  echo "Sincronización de subida completada con éxito."
else
  echo "No se encontraron archivos locales para subir."
fi

sleep 3
'''
        headers = {
            "Content-Disposition": f"attachment; filename=sync_{game_slug}.sh"
        }
        return HTMLResponse(content=script_content, headers=headers, media_type="text/plain")


@app.post("/api/games/{game_slug}/sync-from-client")
async def sync_from_client(game_slug: str, file: UploadFile = File(...), platform: Optional[str] = Form(None), device_name: Optional[str] = Form(None)):
    return await upload_save(game_slug, [file], platform, device_name)


@app.post("/api/remote/sync")
async def remote_sync(payload: dict):
    server_url = payload.get("server_url", "").rstrip("/")
    game_slug = payload.get("game_slug", "")
    if not server_url or not game_slug:
        raise HTTPException(status_code=400, detail="server_url and game_slug are required")

    files_url = f"{server_url}/api/games/{game_slug}/files"
    with httpx.Client(timeout=10.0) as client:
        files_response = client.get(files_url)
        files_response.raise_for_status()
        files = files_response.json().get("files", [])

    metadata = _load_game_metadata(game_slug)
    if "files" not in metadata:
        metadata["files"] = {}

    for item in files:
        filename = item["name"]
        download_url = f"{server_url}/api/games/{game_slug}/download?filename={filename}"
        with httpx.Client(timeout=10.0) as client:
            download_response = client.get(download_url)
            download_response.raise_for_status()
            _backup_file(game_slug, filename)
            target_path = _game_dir(game_slug) / filename
            target_path.write_bytes(download_response.content)
            
            sha = _calculate_sha256(target_path)
            metadata["files"][filename] = {
                "size": target_path.stat().st_size,
                "mtime": target_path.stat().st_mtime,
                "sha256": sha,
                "uploaded_by": item.get("uploaded_by") or f"Remote Server ({server_url})",
                "uploaded_at": item.get("uploaded_at") or datetime.now().timestamp()
            }
            
    _save_game_metadata(game_slug, metadata)
    return JSONResponse(content={"status": "ok", "synced_files": [item["name"] for item in files]})
