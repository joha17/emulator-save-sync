from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_remote_sync_uses_remote_server(monkeypatch, tmp_path):
    import app.main as main

    monkeypatch.setattr(main, 'get_data_dir', lambda: tmp_path)

    class FakeResponse:
        def __init__(self, payload=None, content=b''):
            self._payload = payload or {}
            self.content = content

        def json(self):
            return self._payload

        def raise_for_status(self):
            return None

    class FakeClient:
        def __init__(self, timeout=10.0):
            self.timeout = timeout

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, url):
            if url.endswith('/api/games/pokemon-ruby/files'):
                return FakeResponse({'files': [{'name': 'save.sav'}]})
            if url.endswith('/api/games/pokemon-ruby/download?filename=save.sav'):
                return FakeResponse(content=b'hello-remote')
            raise AssertionError(url)

    monkeypatch.setattr(main.httpx, 'Client', FakeClient)

    response = client.post('/api/remote/sync', json={'server_url': 'http://remote-host', 'game_slug': 'pokemon-ruby'})
    assert response.status_code == 200
    assert (tmp_path / 'pokemon-ruby' / 'save.sav').exists()


def test_root_page_returns_html():
    response = client.get('/')
    assert response.status_code == 200
    assert 'Emulator Save Sync' in response.text


def test_upload_and_download_flow():
    response = client.post(
        '/api/games/pokemon-ruby/upload',
        files=[('file', ('save.sav', b'hello-save', 'application/octet-stream'))],
    )
    assert response.status_code == 200

    files_response = client.get('/api/games/pokemon-ruby/files')
    assert files_response.status_code == 200
    payload = files_response.json()
    assert any(item['name'] == 'save.sav' for item in payload['files'])

    download_response = client.get('/api/games/pokemon-ruby/download?filename=save.sav')
    assert download_response.status_code == 200
    assert download_response.content == b'hello-save'


def test_multi_file_upload_saves_all_files():
    response = client.post(
        '/api/games/pokemon-ruby/upload',
        files=[
            ('file', ('save1.sav', b'file-one', 'application/octet-stream')),
            ('file', ('save2.sav', b'file-two', 'application/octet-stream')),
        ],
    )
    assert response.status_code == 200

    files_response = client.get('/api/games/pokemon-ruby/files')
    assert files_response.status_code == 200
    payload = files_response.json()
    names = {item['name'] for item in payload['files']}
    assert 'save1.sav' in names
    assert 'save2.sav' in names


def test_steamgriddb_search_success(monkeypatch):
    import app.main as main
    monkeypatch.setenv("STEAMGRIDDB_API_KEY", "fake_key")

    class FakeResponse:
        def __init__(self, status_code, json_data):
            self.status_code = status_code
            self._json_data = json_data

        def raise_for_status(self):
            pass

        def json(self):
            return self._json_data

    class FakeAsyncClient:
        def __init__(self, timeout=10.0):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            return False

        async def get(self, url, headers=None):
            if "search/autocomplete" in url:
                return FakeResponse(200, {
                    "success": True,
                    "data": [
                        {"id": 100, "name": "Pokemon Ruby", "slug": "pokemon-ruby-slug"},
                        {"id": 200, "name": "Pokemon Sapphire", "slug": "pokemon-sapphire-slug"}
                    ]
                })
            elif "grids/game/100" in url:
                return FakeResponse(200, {
                    "success": True,
                    "data": [{"thumb": "https://example.com/ruby.png"}]
                })
            elif "grids/game/200" in url:
                return FakeResponse(200, {
                    "success": True,
                    "data": [{"url": "https://example.com/sapphire.png"}]
                })
            return FakeResponse(404, {"success": False, "data": []})

    monkeypatch.setattr(main.httpx, 'AsyncClient', FakeAsyncClient)

    response = client.get('/api/steamgriddb/search?q=pokemon')
    assert response.status_code == 200
    results = response.json().get("results", [])
    assert len(results) == 2
    assert results[0]["name"] == "Pokemon Ruby"
    assert results[0]["slug"] == "pokemon-ruby-slug"
    assert results[0]["image_url"] == "https://example.com/ruby.png"
    assert results[1]["name"] == "Pokemon Sapphire"
    assert results[1]["slug"] == "pokemon-sapphire-slug"
    assert results[1]["image_url"] == "https://example.com/sapphire.png"


def test_steamgriddb_search_missing_key(monkeypatch):
    monkeypatch.delenv("STEAMGRIDDB_API_KEY", raising=False)
    response = client.get('/api/steamgriddb/search?q=pokemon')
    assert response.status_code == 400
    assert "SteamGridDB API key is not configured" in response.json().get("detail", "")


def test_config_saves_steamgriddb_key(tmp_path, monkeypatch):
    import app.main as main
    monkeypatch.setattr(main, 'CONFIG_PATH', tmp_path / "config.json")
    
    payload = {
        "server_host": "127.0.0.1",
        "server_port": 8000,
        "save_root": str(tmp_path / "data"),
        "steamgriddb_api_key": "my-secret-key"
    }
    response = client.post("/api/config", json=payload)
    assert response.status_code == 200
    assert response.json()["steamgriddb_api_key"] == "my-secret-key"
    
    get_response = client.get("/api/config")
    assert get_response.status_code == 200
    assert get_response.json()["steamgriddb_api_key"] == "my-secret-key"


def test_backup_and_restore_flow(tmp_path, monkeypatch):
    import app.main as main
    monkeypatch.setattr(main, 'get_data_dir', lambda: tmp_path)
    
    upload_response = client.post(
        '/api/games/zelda/upload',
        files=[('file', ('save.sav', b'version 1', 'application/octet-stream'))],
    )
    assert upload_response.status_code == 200
    
    backups_response = client.get('/api/games/zelda/backups')
    assert backups_response.status_code == 200
    assert len(backups_response.json()["backups"]) == 0
    
    upload_response2 = client.post(
        '/api/games/zelda/upload',
        files=[('file', ('save.sav', b'version 2', 'application/octet-stream'))],
    )
    assert upload_response2.status_code == 200
    
    backups_response = client.get('/api/games/zelda/backups')
    assert backups_response.status_code == 200
    backups = backups_response.json()["backups"]
    assert len(backups) == 1
    backup_name = backups[0]["name"]
    assert backup_name.startswith("save.sav.")
    assert backup_name.endswith(".bak")
    
    restore_response = client.post(
        '/api/games/zelda/backups/restore',
        json={"backup_filename": backup_name}
    )
    assert restore_response.status_code == 200
    assert restore_response.json()["status"] == "ok"
    
    download_response = client.get('/api/games/zelda/download?filename=save.sav')
    assert download_response.status_code == 200
    assert download_response.content == b'version 1'
    
    backups_response = client.get('/api/games/zelda/backups')
    assert len(backups_response.json()["backups"]) == 2
    
    delete_response = client.delete(f'/api/games/zelda/backups/{backup_name}')
    assert delete_response.status_code == 200
    assert delete_response.json()["status"] == "ok"
    
    backups_response = client.get('/api/games/zelda/backups')
    assert len(backups_response.json()["backups"]) == 1


def test_save_client_config(tmp_path, monkeypatch):
    import app.main as main
    monkeypatch.setattr(main, 'get_data_dir', lambda: tmp_path)
    
    client.post(
        '/api/games/pokemon-ruby/upload',
        files=[('file', ('save.sav', b'hello', 'application/octet-stream'))],
    )
    
    payload = {"local_path": "/home/deck/saves", "device_name": "Steam Deck Core", "platform": "linux"}
    response = client.post("/api/games/pokemon-ruby/client-config", json=payload)
    assert response.status_code == 200
    assert response.json()["client_config"]["local_path"] == "/home/deck/saves"
    assert response.json()["client_config"]["device_name"] == "Steam Deck Core"
    assert response.json()["client_config"]["platform"] == "linux"
    
    files_response = client.get("/api/games/pokemon-ruby/files")
    assert files_response.status_code == 200
    assert files_response.json()["client_config"]["local_path"] == "/home/deck/saves"
    assert files_response.json()["client_config"]["device_name"] == "Steam Deck Core"
    assert files_response.json()["client_config"]["platform"] == "linux"


def test_generate_script_endpoints(tmp_path, monkeypatch):
    import app.main as main
    monkeypatch.setattr(main, 'get_data_dir', lambda: tmp_path)
    
    client.post(
        '/api/games/pokemon-ruby/upload',
        files=[('file', ('save.sav', b'hello', 'application/octet-stream'))],
        data={"device_name": "Steam Deck"}
    )
    
    # Check that device name is registered for files list
    files_response = client.get("/api/games/pokemon-ruby/files")
    assert files_response.json()["files"][0]["uploaded_by"] == "Steam Deck"
    
    response_linux = client.get(
        "/api/games/pokemon-ruby/generate-script?local_path=/home/deck/saves&device_name=MiConsole&platform=linux"
    )
    assert response_linux.status_code == 200
    assert "Content-Disposition" in response_linux.headers
    assert "sync_pokemon-ruby.sh" in response_linux.headers["Content-Disposition"]
    assert '#!/bin/bash' in response_linux.text
    assert 'DEVICE_NAME="MiConsole"' in response_linux.text
    assert 'curl -s "${CURL_ARGS[@]}" -F "device_name=$DEVICE_NAME"' in response_linux.text
    
    response_windows = client.get(
        "/api/games/pokemon-ruby/generate-script?local_path=C:\\saves&device_name=MyPC&platform=windows"
    )
    assert response_windows.status_code == 200
    assert "Content-Disposition" in response_windows.headers
    assert "sync_pokemon-ruby.ps1" in response_windows.headers["Content-Disposition"]
    assert '$DeviceName = "MyPC"' in response_windows.text
    assert 'device_name = $DeviceName' in response_windows.text




