const { app, BrowserWindow, ipcMain } = require('electron');
const path = require('path');
const http = require('http');
const { spawn } = require('child_process');

let bridgeProcess = null;

function checkBridgeHealth() {
  return new Promise((resolve) => {
    const req = http.get('http://127.0.0.1:8765/health', { timeout: 400 }, (res) => {
      resolve(res.statusCode === 200);
      res.resume();
    });
    req.on('error', () => resolve(false));
    req.on('timeout', () => {
      req.destroy();
      resolve(false);
    });
  });
}

async function ensurePythonBridgeRunning() {
  const alreadyUp = await checkBridgeHealth();
  if (alreadyUp) {
    return true;
  }

  if (bridgeProcess && !bridgeProcess.killed) {
    return false;
  }

  const pyCmd = process.platform === 'win32' ? 'python' : 'python3';
  bridgeProcess = spawn(
    pyCmd,
    ['-m', 'backend.local_bridge', '--host', '127.0.0.1', '--port', '8765'],
    {
      cwd: __dirname,
      stdio: 'ignore',
      windowsHide: true,
    }
  );

  bridgeProcess.on('exit', () => {
    bridgeProcess = null;
  });

  for (let i = 0; i < 10; i++) {
    await new Promise((r) => setTimeout(r, 150));
    if (await checkBridgeHealth()) {
      return true;
    }
  }
  return false;
}

function stopPythonBridge() {
  if (bridgeProcess && !bridgeProcess.killed) {
    try {
      bridgeProcess.kill();
    } catch {
      // Игнорируем ошибку при завершении дочернего процесса
    }
    bridgeProcess = null;
  }
}

function createWindow() {
  const win = new BrowserWindow({
    width: 1360,
    height: 900,
    minWidth: 390,
    minHeight: 700,
    backgroundColor: '#18110D',
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  const devUrl = process.env.VITE_DEV_SERVER_URL;
  if (devUrl) {
    win.loadURL(devUrl);
  } else {
    win.loadFile(path.join(__dirname, 'dist', 'index.html'));
  }
}

ipcMain.handle('holdemiq:restart-bridge', async () => {
  stopPythonBridge();
  return ensurePythonBridgeRunning();
});

app.whenReady().then(async () => {
  await ensurePythonBridgeRunning();
  createWindow();

  app.on('activate', async () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      await ensurePythonBridgeRunning();
      createWindow();
    }
  });
});

app.on('before-quit', () => {
  stopPythonBridge();
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    stopPythonBridge();
    app.quit();
  }
});