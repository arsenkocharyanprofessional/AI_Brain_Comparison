// Vault Wars replay viewer: the layout on the real Yerevan map, and the
// Ultimas played back tick by tick.

// One colour per bank (seat), easy to tell apart, also for most colour blind viewers.
const BANK_COLORS = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd"];

const picker = document.getElementById("replay-picker");
const summary = document.getElementById("summary");
const legend = document.getElementById("legend");
const playButton = document.getElementById("play");
const speedPicker = document.getElementById("speed");
const timeSlider = document.getElementById("time");
const clock = document.getElementById("clock");

const TICKS_PER_DAY = 600;  // engine/rules.py
const DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"];

// A canvas draws thousands of road lines much faster than one SVG element each.
const map = L.map("map", { preferCanvas: true });
const OSM_CREDIT = 'Map data from <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
// Default background: a pale map with no shop or pharmacy symbols, so the
// game's own symbols stand out (free for non commercial use, credit CARTO).
const lightMap = L.tileLayer("https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png", {
  maxZoom: 19,
  subdomains: "abcd",
  attribution: OSM_CREDIT + ', style by <a href="https://carto.com/attributions">CARTO</a>',
}).addTo(map);
const streetMap = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: OSM_CREDIT,
});
const noBackground = L.layerGroup();
L.control.layers({ "Light map": lightMap, "Street map": streetMap, "No background": noBackground }).addTo(map);
L.control.scale({ imperial: false }).addTo(map);

const roadsLayer = L.layerGroup().addTo(map);
const layoutLayer = L.layerGroup().addTo(map);
const roadsBySize = {};  // map size -> road lines, so each map is fetched once
const ultimaMarkers = [];  // same order as replay.meta.ultimas

// Playback state. time counts frames and may be fractional: 12.5 is halfway
// between frame 12 and frame 13, which makes the movement smooth.
let replay = null;
let time = 0;
let playing = false;
let lastAnimationTimestamp = null;

async function fetchJson(url) {
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(url + " answered " + response.status);
  }
  return response.json();
}

async function roadLines(sizeM) {
  if (!(sizeM in roadsBySize)) {
    roadsBySize[sizeM] = await fetchJson("/api/roads/" + sizeM);
  }
  return roadsBySize[sizeM];
}

function bankLabel(meta, bank) {
  return "Bank " + (bank + 1) + ": " + meta.brains[bank];
}

function drawRoads(lines) {
  roadsLayer.clearLayers();
  for (const line of lines) {
    L.polyline(line, { color: "#555", weight: 2, opacity: 0.7, interactive: false }).addTo(roadsLayer);
  }
  map.fitBounds(L.latLngBounds(lines.flat()));
}

function drawSafeZone(position, radiusM, color) {
  L.circle(position, {
    radius: radiusM, color: color, weight: 1, dashArray: "4 4", fillOpacity: 0.08, interactive: false,
  }).addTo(layoutLayer);
}

function drawVault(meta, bank) {
  const position = meta.vaults[bank];
  drawSafeZone(position, meta.safe_zone_m, BANK_COLORS[bank]);
  const icon = L.divIcon({
    className: "vault-icon",
    html: '<div style="background:' + BANK_COLORS[bank] + '">' + (bank + 1) + "</div>",
    iconSize: [26, 26],
  });
  L.marker(position, { icon: icon }).bindTooltip("Vault of " + bankLabel(meta, bank)).addTo(layoutLayer);
}

function drawAtm(meta, atm) {
  L.circleMarker(atm.pos, {
    radius: 6, color: "#fff", weight: 2, fillColor: BANK_COLORS[atm.bank], fillOpacity: 1,
  }).bindTooltip("ATM of " + bankLabel(meta, atm.bank)).addTo(layoutLayer);
}

function drawShop(position, meta) {
  drawSafeZone(position, meta.safe_zone_m, "#222");
  const icon = L.divIcon({
    className: "shop-icon",
    html: "<div></div>",
    iconSize: [18, 18],
  });
  L.marker(position, { icon: icon }).bindTooltip("Shop").addTo(layoutLayer);
}

function fillLegend(meta) {
  legend.innerHTML = "";
  meta.brains.forEach((brain, bank) => {
    const item = document.createElement("li");
    const swatch = document.createElement("span");
    swatch.className = "swatch";
    swatch.style.background = BANK_COLORS[bank];
    item.append(swatch, bankLabel(meta, bank));
    legend.append(item);
  });
}

function drawLayout(meta) {
  layoutLayer.clearLayers();
  meta.atms.forEach((atm) => drawAtm(meta, atm));
  meta.shops.forEach((shop) => drawShop(shop, meta));
  meta.vaults.forEach((_, bank) => drawVault(meta, bank));
  fillLegend(meta);
}

// Ultimas and playback

function lastFrame() {
  return replay.frames.length - 1;
}

function ultimaLabel(index) {  // shown when the mouse is over an Ultima
  const ultima = replay.frames[Math.floor(time)].ultimas[index];
  const id = replay.meta.ultimas[index];
  return "Ultima " + ultimaNumber(id) + " of " + bankLabel(replay.meta, bankOfUltima(id)) +
         ", cargo " + Math.round(ultima[4]);
}

// Ultima ids look like "B2-U3": bank 2, Ultima 3, both counted from 0.
// On screen both are counted from 1, like "Bank 3".
function bankOfUltima(id) {
  return Number(id.slice(1, id.indexOf("-")));
}

function ultimaNumber(id) {
  return Number(id.slice(id.indexOf("-U") + 2)) + 1;
}

function drawUltimas() {
  ultimaMarkers.forEach((marker) => marker.remove());
  ultimaMarkers.length = 0;
  replay.meta.ultimas.forEach((id, index) => {
    const icon = L.divIcon({
      className: "ultima-icon",
      html: '<div style="background:' + BANK_COLORS[bankOfUltima(id)] + '">' + ultimaNumber(id) + "</div>",
      iconSize: [18, 18],
    });
    // Markers are moved as page elements, so the canvas with the roads is
    // not redrawn on every animation step.
    const marker = L.marker(replay.frames[0].ultimas[index].slice(0, 2), { icon: icon, zIndexOffset: 1000 });
    marker.bindTooltip(() => ultimaLabel(index));
    ultimaMarkers.push(marker.addTo(map));
  });
}

function isDayEndJump(frameIndex) {
  // At the end of a day everyone is teleported home. Sliding them home over
  // one tick would look like driving, so that step is not smoothed.
  return frameIndex % TICKS_PER_DAY === 0;
}

function clockText(frameIndex) {
  if (frameIndex === 0) {
    return "Monday, start of the week";
  }
  // Frame n is the moment after tick n of the week has been played.
  const day = Math.floor((frameIndex - 1) / TICKS_PER_DAY);
  const tickOfDay = (frameIndex - 1) % TICKS_PER_DAY + 1;
  return DAY_NAMES[day] + ", tick " + tickOfDay + " of " + TICKS_PER_DAY;
}

function showTime(newTime) {
  time = Math.min(Math.max(newTime, 0), lastFrame());
  const before = Math.floor(time);
  const after = Math.min(before + 1, lastFrame());
  const share = isDayEndJump(after) ? 0 : time - before;
  const fromUltimas = replay.frames[before].ultimas;
  const toUltimas = replay.frames[after].ultimas;
  ultimaMarkers.forEach((marker, index) => {
    const from = fromUltimas[index];
    const to = toUltimas[index];
    marker.setLatLng([from[0] + share * (to[0] - from[0]), from[1] + share * (to[1] - from[1])]);
  });
  timeSlider.value = before;
  clock.textContent = clockText(before);
}

function setPlaying(shouldPlay) {
  playing = shouldPlay && time < lastFrame();
  playButton.textContent = playing ? "Pause" : "Play";
}

function animate(timestamp) {
  if (playing && lastAnimationTimestamp !== null) {
    const seconds = (timestamp - lastAnimationTimestamp) / 1000;
    showTime(time + seconds * Number(speedPicker.value));
    if (time >= lastFrame()) {
      setPlaying(false);
    }
  }
  lastAnimationTimestamp = timestamp;
  requestAnimationFrame(animate);
}

function setUpControls() {
  playButton.addEventListener("click", () => {
    if (replay !== null) {
      setPlaying(!playing);
    }
  });
  timeSlider.addEventListener("input", () => showTime(Number(timeSlider.value)));
  document.addEventListener("keydown", (event) => {
    if (replay === null || event.target.tagName === "SELECT") {
      return;
    }
    if (event.key === " ") {
      event.preventDefault();
      setPlaying(!playing);
    } else if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      // One tick at a time, to look at a moment closely.
      event.preventDefault();
      setPlaying(false);
      showTime(Math.round(time) + (event.key === "ArrowRight" ? 1 : -1));
    }
  });
  requestAnimationFrame(animate);
}

async function loadReplay(name) {
  summary.textContent = "Loading " + name + " ...";
  setPlaying(false);
  try {
    replay = await fetchJson("/api/replays/" + encodeURIComponent(name));
    const meta = replay.meta;
    drawRoads(await roadLines(meta.size_m));
    drawLayout(meta);
    drawUltimas();
    timeSlider.max = lastFrame();
    showTime(0);
    summary.textContent = "Layout seed " + meta.layout_seed + ", " + meta.size_m / 1000 + " km map";
  } catch (error) {
    summary.textContent = "Could not load " + name + ": " + error.message;
  }
}

async function start() {
  const names = await fetchJson("/api/replays");
  if (names.length === 0) {
    summary.textContent = "No replays yet. Make one with: python -m app.make_replay --layout 1";
    return;
  }
  for (const name of names) {
    picker.add(new Option(name, name));
  }
  picker.addEventListener("change", () => loadReplay(picker.value));
  setUpControls();
  loadReplay(names[0]);
}

start();
