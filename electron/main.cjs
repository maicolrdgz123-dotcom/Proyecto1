const { app, BrowserWindow, dialog, shell } = require('electron');
const { autoUpdater } = require('electron-updater');
const { spawn } = require('node:child_process');
const fs = require('node:fs');
const net = require('node:net');
const path = require('node:path');

app.setName('Proyecto Padre');
app.setPath('userData', path.join(app.getPath('appData'), 'Proyecto Padre'));

const userDataPath = app.getPath('userData');
const envPath = path.join(userDataPath, '.env');
const logsPath = path.join(userDataPath, 'logs');
const backendLogPath = path.join(logsPath, 'backend.log');
const isPackaged = app.isPackaged;
let backendProcess;
let backendPort;
let quitting = false;

function appendLog(message) {
  fs.mkdirSync(logsPath, { recursive: true });
  fs.appendFileSync(
    backendLogPath,
    `[${new Date().toISOString()}] ${message}\n`,
    'utf8',
  );
}

function createDefaultConfig() {
  if (fs.existsSync(envPath)) return false;

  const examplePath = isPackaged
    ? path.join(process.resourcesPath, 'config', '.env.example')
    : path.join(app.getAppPath(), '.env.example');
  fs.mkdirSync(userDataPath, { recursive: true });
  fs.copyFileSync(examplePath, envPath);
  return true;
}

function hasPlaceholderConfig() {
  const content = fs.readFileSync(envPath, 'utf8');
  return content.includes('CAMBIA_ESTA_CLAVE')
    || content.includes('cambia-esta-clave-local');
}

function openConfigurationAndExit() {
  const instructionsPath = isPackaged
    ? path.join(process.resourcesPath, 'docs', 'INSTRUCCIONES_INSTALACION.txt')
    : path.join(app.getAppPath(), 'INSTRUCCIONES_INSTALACION.txt');
  const notepad = spawn('notepad.exe', [envPath], {
    detached: true,
    stdio: 'ignore',
    windowsHide: false,
  });
  notepad.unref();

  dialog.showMessageBoxSync({
    type: 'info',
    title: 'Configuración inicial de Proyecto Padre',
    message: 'Se abrió el archivo de configuración de la aplicación.',
    detail: `Configure DATABASE_URL y SECRET_KEY, guarde el archivo y vuelva a abrir Proyecto Padre.\n\nArchivo: ${envPath}\nInstrucciones: ${instructionsPath}`,
    buttons: ['Aceptar'],
  });
  app.quit();
}

function findFreePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const address = server.address();
      const port = address.port;
      server.close((error) => (error ? reject(error) : resolve(port)));
    });
  });
}

function startBackend(port) {
  const backendPath = isPackaged
    ? path.join(process.resourcesPath, 'backend', 'desktop_backend.exe')
    : path.join(app.getAppPath(), 'desktop_backend.py');
  const command = isPackaged
    ? backendPath
    : path.join(app.getAppPath(), '.venv', 'Scripts', 'python.exe');
  const args = isPackaged
    ? []
    : [backendPath];
  args.push(
    '--env-file', envPath,
    '--log-file', backendLogPath,
  );

  fs.mkdirSync(logsPath, { recursive: true });
  backendProcess = spawn(command, args, {
    cwd: userDataPath,
    env: { ...process.env, PORT: String(port) },
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  backendProcess.stdout.on('data', (data) => appendLog(data.toString().trimEnd()));
  backendProcess.stderr.on('data', (data) => appendLog(data.toString().trimEnd()));
  backendProcess.on('error', (error) => appendLog(`Error iniciando backend: ${error.message}`));
  backendProcess.on('close', (code) => {
    appendLog(`El backend finalizó con código ${code}.`);
    if (!quitting) {
      dialog.showErrorBox(
        'No se pudo iniciar Proyecto Padre',
        `Revise que PostgreSQL esté iniciado y que DATABASE_URL en ${envPath} sea correcta.\n\nRegistro: ${backendLogPath}`,
      );
      app.quit();
    }
  });
}

async function waitForBackend(port) {
  const deadline = Date.now() + 60000;
  const url = `http://127.0.0.1:${port}/health`;
  while (Date.now() < deadline) {
    if (!backendProcess || backendProcess.exitCode !== null) {
      throw new Error('El proceso del backend terminó durante el inicio.');
    }
    try {
      const response = await fetch(url, { signal: AbortSignal.timeout(1200) });
      if (response.ok) return;
    } catch (_) {
      await new Promise((resolve) => setTimeout(resolve, 350));
    }
  }
  throw new Error('El backend no respondió dentro de 60 segundos.');
}

async function createWindow(port) {
  const window = new BrowserWindow({
    width: 1280,
    height: 820,
    minWidth: 960,
    minHeight: 640,
    title: 'Proyecto Padre',
    backgroundColor: '#e8f5e9',
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  window.webContents.on('will-navigate', (event, targetUrl) => {
    if (!targetUrl.startsWith(`http://127.0.0.1:${port}/`)) event.preventDefault();
  });
  await window.loadURL(`http://127.0.0.1:${port}/`);
}

function checkForUpdates() {
  if (!isPackaged) return;
  autoUpdater.autoDownload = true;
  autoUpdater.autoInstallOnAppQuit = true;
  autoUpdater.allowPrerelease = false;
  autoUpdater.on('error', (error) => appendLog(`Actualizador: ${error.message}`));
  autoUpdater.checkForUpdatesAndNotify().catch((error) => {
    appendLog(`No se pudo consultar actualizaciones: ${error.message}`);
  });
}

app.whenReady().then(async () => {
  if (createDefaultConfig() || hasPlaceholderConfig()) {
    openConfigurationAndExit();
    return;
  }

  try {
    const port = await findFreePort();
    backendPort = port;
    startBackend(port);
    await waitForBackend(port);
    await createWindow(port);
    checkForUpdates();
  } catch (error) {
    appendLog(`Inicio fallido: ${error.message}`);
    dialog.showErrorBox(
      'No se pudo iniciar Proyecto Padre',
      `Verifique PostgreSQL y DATABASE_URL en ${envPath}.\n\n${error.message}\n\nRegistro: ${backendLogPath}`,
    );
    app.quit();
  }
});

app.on('before-quit', () => {
  quitting = true;
  if (backendProcess && backendProcess.exitCode === null) backendProcess.kill();
});

app.on('window-all-closed', () => app.quit());

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0 && backendProcess) {
    createWindow(backendPort).catch((error) => appendLog(error.message));
  }
});
