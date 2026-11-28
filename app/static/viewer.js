// Vault Wars replay viewer. Step 4.2: the layout on the real Yerevan map.

// One colour per bank (seat), easy to tell apart, also for most colour blind viewers.
const BANK_COLORS = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd"];

const picker = document.getElementById("replay-picker");
const summary = document.getElementById("summary");
const legend = document.getElementById("legend");

// A canvas draws thousands of road lines much faster than one SVG element each.
const map = L.map("map", { preferCanvas: true });
const streetMap = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 19,
  attribution: 'Map data from <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
}).addTo(map);
const noBackground = L.layerGroup();
L.control.layers({ "Street map": streetMap, "No background": noBackground }).addTo(map);
L.control.scale({ imperial: false }).addTo(map);

const roadsLayer = L.layerGroup().addTo(map);
const layoutLayer = L.layerGroup().addTo(map);
const roadsBySize = {};  // map size -> road lines, so each map is fetched once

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

async function loadReplay(name) {
  summary.textContent = "Loading " + name + " ...";
  try {
    const replay = await fetchJson("/api/replays/" + encodeURIComponent(name));
    const meta = replay.meta;
    drawRoads(await roadLines(meta.size_m));
    drawLayout(meta);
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
  loadReplay(names[0]);
}

start();
