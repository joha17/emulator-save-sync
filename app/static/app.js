const gameForm = document.getElementById('game-form');
const configForm = document.getElementById('config-form');
const gameSlugInput = document.getElementById('game-slug');
const gameSearchResults = document.getElementById('game-search-results');
const currentGameLabel = document.getElementById('current-game');
const gamePreview = document.getElementById('game-preview');
const gamePreviewImage = document.getElementById('game-preview-image');
const gamePreviewName = document.getElementById('game-preview-name');
const gameList = document.getElementById('game-list');
const fileList = document.getElementById('file-list');
const uploadForm = document.getElementById('upload-form');
const saveFileInput = document.getElementById('save-file-input');
const selectedFilesText = document.getElementById('selected-files');
const configStatus = document.getElementById('config-status');

// Nuevas variables
const remoteSyncForm = document.getElementById('remote-sync-form');
const remoteServerUrl = document.getElementById('remote-server-url');
const remoteSyncBtn = document.getElementById('remote-sync-btn');
const remoteSyncStatus = document.getElementById('remote-sync-status');
const backupList = document.getElementById('backup-list');

const scriptGeneratorForm = document.getElementById('script-generator-form');
const clientLocalPath = document.getElementById('client-local-path');
const clientDeviceName = document.getElementById('client-device-name');
const clientPlatform = document.getElementById('client-platform');
const scriptGenBtn = document.getElementById('script-gen-btn');
const scriptGenStatus = document.getElementById('script-gen-status');

let latestConfigs = {};

if (clientDeviceName) {
  clientDeviceName.addEventListener('input', () => {
    const dev = clientDeviceName.value.trim();
    if (dev && latestConfigs[dev]) {
      if (clientLocalPath) clientLocalPath.value = latestConfigs[dev].local_path || '';
      if (clientPlatform) clientPlatform.value = latestConfigs[dev].platform || 'linux';
    }
  });
}

let activeGame = null;
let searchTimeout = null;
let activeGameImage = '';
const gameCoverCache = {};

saveFileInput.disabled = true;
uploadForm.querySelector('button[type="submit"]').disabled = true;
if (remoteSyncBtn) remoteSyncBtn.disabled = true;
if (scriptGenBtn) scriptGenBtn.disabled = true;

gamePreview.hidden = true;

function resetActiveGame() {
  activeGame = null;
  activeGameImage = '';
  currentGameLabel.textContent = 'none';
  gamePreview.hidden = true;
  gamePreviewImage.hidden = true;
  gamePreviewName.textContent = '';
  saveFileInput.disabled = true;
  uploadForm.querySelector('button[type="submit"]').disabled = true;
  selectedFilesText.textContent = 'No files selected.';
  fileList.innerHTML = '';
  if (remoteSyncBtn) remoteSyncBtn.disabled = true;
  if (remoteSyncStatus) remoteSyncStatus.textContent = '';
  if (backupList) backupList.innerHTML = '';
  if (scriptGenBtn) scriptGenBtn.disabled = true;
  if (clientLocalPath) clientLocalPath.value = '';
  if (clientDeviceName) clientDeviceName.value = '';
  if (clientPlatform) clientPlatform.value = 'linux';
  if (scriptGenStatus) scriptGenStatus.textContent = '';
  if (remoteSyncStatus) remoteSyncStatus.textContent = '';
  if (backupList) backupList.innerHTML = '';
}

async function loadGameCover(game) {
  if (!game) return '';
  try {
    const response = await fetch(`/api/steamgriddb/search?q=${encodeURIComponent(game)}`);
    if (!response.ok) return '';
    const data = await response.json();
    return (data.results && data.results[0] && data.results[0].image_url) || '';
  } catch (err) {
    return '';
  }
}

function setGamePreview(name, imageUrl) {
  if (!name && !imageUrl) {
    gamePreview.hidden = true;
    return;
  }
  gamePreview.hidden = false;
  gamePreviewName.textContent = name || activeGame;
  if (imageUrl) {
    gamePreviewImage.src = imageUrl;
    gamePreviewImage.alt = `${name || activeGame} cover image`;
    gamePreviewImage.hidden = false;
  } else {
    gamePreviewImage.hidden = true;
    gamePreviewImage.src = '';
  }
}

function setActiveGame(game, imageUrl = '', displayName = null) {
  activeGame = game;
  activeGameImage = imageUrl || '';
  currentGameLabel.textContent = displayName || game;
  saveFileInput.disabled = false;
  uploadForm.querySelector('button[type="submit"]').disabled = false;
  if (remoteSyncBtn) remoteSyncBtn.disabled = false;
  if (remoteSyncStatus) remoteSyncStatus.textContent = '';
  if (scriptGenBtn) scriptGenBtn.disabled = false;
  if (scriptGenStatus) scriptGenStatus.textContent = '';
  selectedFilesText.textContent = 'No files selected.';
  setGamePreview(displayName || game, imageUrl);
  if (!imageUrl) {
    loadGameCover(game).then((cover) => {
      if (cover && activeGame === game) {
        activeGameImage = cover;
        setGamePreview(displayName || game, cover);
      }
    });
  }
  refreshFiles();
  refreshBackups();
}

gameList.addEventListener('click', async (event) => {
  const chip = event.target.closest('.game-chip');
  if (chip) {
    setActiveGame(chip.dataset.game);
    return;
  }

  const deleteButton = event.target.closest('.game-delete-button');
  if (deleteButton) {
    const game = deleteButton.dataset.game;
    if (!confirm(`Delete game "${game}" and all its saves?`)) {
      return;
    }

    const response = await fetch(`/api/games/${encodeURIComponent(game)}`, {
      method: 'DELETE',
    });
    const result = await response.json();
    if (result.status === 'ok') {
      if (activeGame === game) {
        resetActiveGame();
      }
      refreshGameList();
    } else {
      alert(`Delete failed: ${result.detail || JSON.stringify(result)}`);
    }
  }
});

async function refreshGameList() {
  const response = await fetch('/api/games');
  const data = await response.json();
  gameList.innerHTML = data.games
    .map((game) => `
      <div class="game-item">
        <button type="button" class="game-chip" data-game="${game}">
          <img class="game-icon" src="" alt="${game} logo" hidden />
          <span>${game}</span>
        </button>
        <button type="button" class="game-delete-button" data-game="${game}">Delete</button>
      </div>
    `)
    .join('');

  data.games.forEach((game) => {
    const cachedCover = gameCoverCache[game];
    if (cachedCover !== undefined) {
      if (cachedCover) {
        updateGameChipIcon(game, cachedCover);
      }
      return;
    }

    loadGameCover(game).then((cover) => {
      gameCoverCache[game] = cover || '';
      if (cover) {
        updateGameChipIcon(game, cover);
      }
    });
  });
}

function updateGameChipIcon(game, imageUrl) {
  const chip = Array.from(gameList.querySelectorAll('.game-chip')).find((button) => button.dataset.game === game);
  if (!chip) return;
  const img = chip.querySelector('.game-icon');
  if (!img) return;
  img.src = imageUrl;
  img.hidden = !imageUrl;
}

gameForm.addEventListener('submit', (event) => {
  event.preventDefault();
  const game = gameSlugInput.value.trim();
  if (!game) return;
  setActiveGame(game);
  gameSearchResults.hidden = true;
});

gameSlugInput.addEventListener('input', () => {
  const query = gameSlugInput.value.trim();
  if (!query) {
    gameSearchResults.hidden = true;
    return;
  }
  clearTimeout(searchTimeout);
  searchTimeout = setTimeout(() => {
    fetch(`/api/steamgriddb/search?q=${encodeURIComponent(query)}`)
      .then((response) => response.json())
      .then((data) => {
        if (!data.results || !data.results.length) {
          gameSearchResults.hidden = true;
          return;
        }
        gameSearchResults.innerHTML = data.results
          .map((item) => {
            const imageAttr = item.image_url ? ` data-image="${item.image_url.replace(/"/g, '&quot;')}"` : '';
            const nameAttr = ` data-name="${item.name.replace(/"/g, '&quot;')}"`;
            return `<button type="button" class="search-item" data-value="${item.slug}"${imageAttr}${nameAttr}>${item.name}</button>`;
          })
          .join('');
        gameSearchResults.hidden = false;

      })
      .catch(() => {
        gameSearchResults.hidden = true;
      });
  }, 250);
});

gameSearchResults.addEventListener('click', (event) => {
  const button = event.target.closest('.search-item');
  if (!button) return;
  const game = button.dataset.value;
  const imageUrl = button.dataset.image || '';
  const displayName = button.dataset.name || game;
  gameSlugInput.value = game;
  gameSearchResults.hidden = true;
  setActiveGame(game, imageUrl, displayName);
  gameSlugInput.focus();
});

saveFileInput.addEventListener('change', () => {
  selectedFilesText.textContent = saveFileInput.files.length
    ? `${saveFileInput.files.length} file(s) selected`
    : 'No files selected yet.';
});

async function refreshFiles() {
  if (!activeGame) return;
  const response = await fetch(`/api/games/${encodeURIComponent(activeGame)}/files`);
  const data = await response.json();
  
  latestConfigs = data.client_configs || {};
  const savedDevice = localStorage.getItem('last_device_name') || '';
  if (clientDeviceName && !clientDeviceName.value) {
    clientDeviceName.value = savedDevice;
  }
  const currentDevice = (clientDeviceName ? clientDeviceName.value.trim() : '') || savedDevice;
  
  if (latestConfigs && currentDevice && latestConfigs[currentDevice]) {
    const devConfig = latestConfigs[currentDevice];
    if (clientLocalPath) clientLocalPath.value = devConfig.local_path || '';
    if (clientPlatform) clientPlatform.value = devConfig.platform || 'linux';
  } else if (data.client_config) {
    if (clientLocalPath) clientLocalPath.value = data.client_config.local_path || '';
    if (clientDeviceName && !clientDeviceName.value) {
      clientDeviceName.value = data.client_config.device_name || '';
    }
    if (clientPlatform) clientPlatform.value = data.client_config.platform || 'linux';
  }
  fileList.innerHTML = '';
  data.files.forEach((item) => {
    const li = document.createElement('li');
    let deviceText = '';
    if (item.uploaded_by) {
      const dateText = item.uploaded_at ? new Date(item.uploaded_at * 1000).toLocaleString() : 'desconocida';
      deviceText = `<span class="device-tag">Sincronizado desde: <strong>${item.uploaded_by}</strong> (${dateText})</span>`;
    }
    li.innerHTML = `
      <div class="file-item">
        <a href="/api/games/${encodeURIComponent(activeGame)}/download?filename=${encodeURIComponent(item.name)}" target="_blank">${item.name}</a>
        <span>(${item.size} bytes)</span>
        ${deviceText}
      </div>
      <button class="file-delete-button" type="button" data-filename="${item.name}">Delete</button>
    `;
    fileList.appendChild(li);
  });
  document.querySelectorAll('.file-delete-button').forEach((button) => {
    button.addEventListener('click', async () => {
      const filename = button.dataset.filename;
      if (!confirm(`Delete ${filename}?`)) {
        return;
      }
      const response = await fetch(`/api/games/${encodeURIComponent(activeGame)}/files/${encodeURIComponent(filename)}`, {
        method: 'DELETE',
      });
      const result = await response.json();
      if (result.status === 'ok') {
        refreshFiles();
      } else {
        alert(`Delete failed: ${result.detail || JSON.stringify(result)}`);
      }
    });
  });
}

uploadForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  if (!activeGame) return;
  const formData = new FormData();
  if (!saveFileInput.files.length) {
    alert('Please choose at least one save file.');
    return;
  }
  Array.from(saveFileInput.files).forEach((file) => {
    formData.append('file', file);
  });
  formData.append('platform', uploadForm.elements.platform.value || '');

  const response = await fetch(`/api/games/${encodeURIComponent(activeGame)}/upload`, {
    method: 'POST',
    body: formData,
  });
  const text = await response.text();
  let result;
  try {
    result = JSON.parse(text);
  } catch (err) {
    alert(`Upload failed: ${text}`);
    return;
  }

  if (result.status === 'ok') {
    alert('Save uploaded successfully');
    saveFileInput.value = '';
    refreshFiles();
    refreshBackups();
  } else {
    alert(`Upload failed: ${result.detail || JSON.stringify(result)}`);
  }
});

configForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  const payload = {
    server_host: document.getElementById('server-host').value,
    server_port: Number(document.getElementById('server-port').value),
    save_root: document.getElementById('save-root').value,
    steamgriddb_api_key: document.getElementById('steamgriddb-api-key').value,
  };
  const response = await fetch('/api/config', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const result = await response.json();
  configStatus.textContent = `Saved config: ${result.save_root}`;
});

async function refreshBackups() {
  if (!activeGame) return;
  try {
    const response = await fetch(`/api/games/${encodeURIComponent(activeGame)}/backups`);
    const data = await response.json();
    backupList.innerHTML = '';
    if (!data.backups || !data.backups.length) {
      backupList.innerHTML = '<li class="hint-text">No backups available for this game.</li>';
      return;
    }
    data.backups.forEach((item) => {
      const li = document.createElement('li');
      const date = new Date(item.mtime * 1000).toLocaleString();
      li.innerHTML = `
        <div class="file-item">
          <strong>${item.name}</strong>
          <span>(${item.size} bytes) - Created: ${date}</span>
        </div>
        <div class="backup-actions">
          <button class="restore-button" type="button" data-filename="${item.name}">Restore</button>
          <button class="file-delete-button" type="button" data-filename="${item.name}">Delete</button>
        </div>
      `;
      backupList.appendChild(li);
    });

    backupList.querySelectorAll('.restore-button').forEach((button) => {
      button.addEventListener('click', async () => {
        const filename = button.dataset.filename;
        if (!confirm(`Restore backup "${filename}"? This will overwrite the current save file.`)) {
          return;
        }
        button.disabled = true;
        try {
          const response = await fetch(`/api/games/${encodeURIComponent(activeGame)}/backups/restore`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ backup_filename: filename }),
          });
          const result = await response.json();
          if (result.status === 'ok') {
            alert(`Backup restored successfully as: ${result.restored}`);
            refreshFiles();
            refreshBackups();
          } else {
            alert(`Restore failed: ${result.detail || JSON.stringify(result)}`);
          }
        } catch (err) {
          alert(`Error: ${err.message}`);
        } finally {
          button.disabled = false;
        }
      });
    });

    backupList.querySelectorAll('.file-delete-button').forEach((button) => {
      button.addEventListener('click', async () => {
        const filename = button.dataset.filename;
        if (!confirm(`Permanently delete backup "${filename}"?`)) {
          return;
        }
        button.disabled = true;
        try {
          const response = await fetch(`/api/games/${encodeURIComponent(activeGame)}/backups/${encodeURIComponent(filename)}`, {
            method: 'DELETE',
          });
          const result = await response.json();
          if (result.status === 'ok') {
            refreshBackups();
          } else {
            alert(`Delete failed: ${result.detail || JSON.stringify(result)}`);
          }
        } catch (err) {
          alert(`Error: ${err.message}`);
        } finally {
          button.disabled = false;
        }
      });
    });
  } catch (err) {
    backupList.innerHTML = `<li class="hint-text">Error loading backups: ${err.message}</li>`;
  }
}

if (remoteSyncForm) {
  remoteSyncForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (!activeGame) return;
    const serverUrl = remoteServerUrl.value.trim();
    if (!serverUrl) return;

    remoteSyncBtn.disabled = true;
    remoteSyncStatus.textContent = 'Syncing...';
    remoteSyncStatus.style.color = '#7b8ac1';

    try {
      const response = await fetch('/api/remote/sync', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          server_url: serverUrl,
          game_slug: activeGame,
        }),
      });
      const result = await response.json();
      if (response.ok && result.status === 'ok') {
        remoteSyncStatus.textContent = `Sync completed! Synced: ${result.synced_files.join(', ')}`;
        remoteSyncStatus.style.color = '#ffd7c6';
        refreshFiles();
        refreshBackups();
      } else {
        remoteSyncStatus.textContent = `Sync failed: ${result.detail || JSON.stringify(result)}`;
        remoteSyncStatus.style.color = '#ff5454';
      }
    } catch (err) {
      remoteSyncStatus.textContent = `Sync error: ${err.message}`;
      remoteSyncStatus.style.color = '#ff5454';
    } finally {
      remoteSyncBtn.disabled = false;
    }
  });
}

if (scriptGeneratorForm) {
  scriptGeneratorForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (!activeGame) return;

    const localPathVal = clientLocalPath.value.trim();
    const deviceNameVal = clientDeviceName.value.trim();
    const platformVal = clientPlatform.value;

    scriptGenBtn.disabled = true;
    scriptGenStatus.textContent = 'Saving configuration & generating script...';
    scriptGenStatus.style.color = '#7b8ac1';

    try {
      const configResponse = await fetch(`/api/games/${encodeURIComponent(activeGame)}/client-config`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          local_path: localPathVal,
          device_name: deviceNameVal,
          platform: platformVal
        })
      });
      const configResult = await configResponse.json();

      if (!configResponse.ok || configResult.status !== 'ok') {
        throw new Error(configResult.detail || 'Failed to save client configuration.');
      }

      localStorage.setItem('last_device_name', deviceNameVal);

      const downloadUrl = `/api/games/${encodeURIComponent(activeGame)}/generate-script?local_path=${encodeURIComponent(localPathVal)}&device_name=${encodeURIComponent(deviceNameVal)}&platform=${encodeURIComponent(platformVal)}`;
      
      const a = document.createElement('a');
      a.href = downloadUrl;
      a.download = '';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);

      scriptGenStatus.textContent = 'Script downloaded successfully!';
      scriptGenStatus.style.color = '#ffd7c6';
    } catch (err) {
      scriptGenStatus.textContent = `Error: ${err.message}`;
      scriptGenStatus.style.color = '#ff5454';
    } finally {
      scriptGenBtn.disabled = false;
    }
  });
}

refreshGameList();
