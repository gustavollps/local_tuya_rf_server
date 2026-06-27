const state = {
  devices: [],
  cards: new Map(),
  activeTab: "devices",
};

const elements = {
  deviceGrid: document.querySelector("#deviceGrid"),
  deviceSummary: document.querySelector("#deviceSummary"),
  syncStatus: document.querySelector("#syncStatus"),
  refreshStatesButton: document.querySelector("#refreshStatesButton"),
  refreshLogsButton: document.querySelector("#refreshLogsButton"),
  stateLog: document.querySelector("#stateLog"),
  commandLog: document.querySelector("#commandLog"),
  stateLogMeta: document.querySelector("#stateLogMeta"),
  commandLogMeta: document.querySelector("#commandLogMeta"),
  template: document.querySelector("#deviceCardTemplate"),
};

function setSyncStatus(message) {
  elements.syncStatus.textContent = message;
}

function formatAge(cache) {
  if (!cache || cache.age_seconds === null || cache.age_seconds === undefined) {
    return "Just now";
  }

  const seconds = Math.max(0, Math.round(cache.age_seconds));
  if (seconds < 60) {
    return `${seconds}s ago`;
  }
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) {
    return `${minutes}m ago`;
  }
  const hours = Math.round(minutes / 60);
  return `${hours}h ago`;
}

function stateLabel(value) {
  if (value === true) {
    return "On";
  }
  if (value === false) {
    return "Off";
  }
  return "Unknown";
}

function stateClass(value) {
  if (value === true) {
    return "on";
  }
  if (value === false) {
    return "off";
  }
  return "unknown";
}

function setButtonBusy(button, busy) {
  button.disabled = busy;
  button.dataset.originalText = button.dataset.originalText || button.textContent;
  button.textContent = busy ? "Working" : button.dataset.originalText;
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, options);
  const text = await response.text();
  if (!response.ok) {
    let message = text;
    try {
      const payload = JSON.parse(text);
      message = payload.error || message;
    } catch {
      message = text || response.statusText;
    }
    throw new Error(message);
  }
  return text ? JSON.parse(text) : {};
}

async function requestText(url) {
  const response = await fetch(url);
  const text = await response.text();
  if (!response.ok) {
    throw new Error(text || response.statusText);
  }
  return text;
}

function createDeviceCard(device) {
  const fragment = elements.template.content.cloneNode(true);
  const card = fragment.querySelector(".device-card");
  card.dataset.deviceKey = device.key;
  card.querySelector(".device-name").textContent = device.name;
  card.querySelector(".device-key").textContent = device.key;
  card.querySelector(".device-ip").textContent = device.ip;
  card.querySelector(".device-dps").textContent = device.relay_dps;

  card.querySelector(".refresh-device").addEventListener("click", () => refreshDevice(device));
  card.querySelector(".toggle-device").addEventListener("click", () => toggleDevice(device));

  elements.deviceGrid.appendChild(fragment);
  state.cards.set(device.key, card);
}

function renderDevices(devices) {
  elements.deviceGrid.replaceChildren();
  state.cards.clear();
  devices.forEach(createDeviceCard);
  elements.deviceSummary.textContent = `${devices.length} configured device${devices.length === 1 ? "" : "s"}`;
}

function updateDeviceCard(device, payload) {
  const card = state.cards.get(device.key);
  if (!card) {
    return;
  }

  const pill = card.querySelector(".state-pill");
  const error = card.querySelector(".device-error");
  const updated = card.querySelector(".device-updated");
  const value = payload.state;

  pill.textContent = stateLabel(value);
  pill.className = `state-pill ${stateClass(value)}`;
  updated.textContent = formatAge(payload.cache);

  if (payload.cache && payload.cache.error) {
    error.hidden = false;
    error.textContent = payload.cache.error;
  } else {
    error.hidden = true;
    error.textContent = "";
  }
}

function markDeviceError(device, errorMessage) {
  const card = state.cards.get(device.key);
  if (!card) {
    return;
  }

  const pill = card.querySelector(".state-pill");
  const error = card.querySelector(".device-error");
  pill.textContent = "Error";
  pill.className = "state-pill unknown";
  error.hidden = false;
  error.textContent = errorMessage;
}

async function refreshDevice(device) {
  const card = state.cards.get(device.key);
  const button = card ? card.querySelector(".refresh-device") : null;
  if (button) {
    setButtonBusy(button, true);
  }

  try {
    const payload = await requestJson(`/devices/${encodeURIComponent(device.key)}/state`);
    updateDeviceCard(device, payload);
  } catch (error) {
    markDeviceError(device, error.message);
  } finally {
    if (button) {
      setButtonBusy(button, false);
    }
  }
}

async function refreshStates() {
  setSyncStatus("Refreshing");
  elements.refreshStatesButton.disabled = true;
  await Promise.allSettled(state.devices.map((device) => refreshDevice(device)));
  elements.refreshStatesButton.disabled = false;
  setSyncStatus("Updated");
}

async function toggleDevice(device) {
  const card = state.cards.get(device.key);
  const button = card ? card.querySelector(".toggle-device") : null;
  if (button) {
    setButtonBusy(button, true);
  }

  try {
    const payload = await requestJson(`/devices/${encodeURIComponent(device.key)}/toggle`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: "{}",
    });
    updateDeviceCard(device, { state: payload.after_state, cache: payload.cache });
    await refreshLogs();
  } catch (error) {
    markDeviceError(device, error.message);
  } finally {
    if (button) {
      setButtonBusy(button, false);
    }
  }
}

function countLines(text) {
  if (!text.trim()) {
    return 0;
  }
  return text.trim().split(/\r?\n/).length;
}

async function refreshLogs() {
  elements.refreshLogsButton.disabled = true;
  const loadedAt = new Date().toLocaleTimeString();

  try {
    const [stateLog, commandLog] = await Promise.all([
      requestText("/state_history"),
      requestText("/command_history"),
    ]);
    elements.stateLog.textContent = stateLog || "No state changes recorded yet.";
    elements.commandLog.textContent = commandLog || "No RF commands recorded yet.";
    elements.stateLogMeta.textContent = `${countLines(stateLog)} lines, ${loadedAt}`;
    elements.commandLogMeta.textContent = `${countLines(commandLog)} lines, ${loadedAt}`;
  } catch (error) {
    elements.stateLog.textContent = `Failed to load logs: ${error.message}`;
    elements.commandLog.textContent = `Failed to load logs: ${error.message}`;
    elements.stateLogMeta.textContent = "Error";
    elements.commandLogMeta.textContent = "Error";
  } finally {
    elements.refreshLogsButton.disabled = false;
  }
}

async function loadDevices() {
  setSyncStatus("Loading");
  try {
    const payload = await requestJson("/devices");
    state.devices = payload.devices || [];
    renderDevices(state.devices);
    await refreshStates();
  } catch (error) {
    elements.deviceSummary.textContent = `Failed to load devices: ${error.message}`;
    setSyncStatus("Error");
  }
}

function activateTab(name) {
  state.activeTab = name;
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.classList.toggle("active", tab.dataset.tab === name);
  });
  document.querySelector("#devicesPanel").classList.toggle("active", name === "devices");
  document.querySelector("#logsPanel").classList.toggle("active", name === "logs");

  if (name === "logs") {
    refreshLogs();
  }
}

function bindEvents() {
  elements.refreshStatesButton.addEventListener("click", refreshStates);
  elements.refreshLogsButton.addEventListener("click", refreshLogs);
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => activateTab(tab.dataset.tab));
  });
}

bindEvents();
loadDevices();
refreshLogs();
