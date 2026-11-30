// Vault Wars replay viewer: the layout on the real Yerevan map, and the
// Ultimas played back tick by tick.

// Each bank takes its brain's colour (BRAIN_COLOURS in site.js), so a brain looks the
// same on every page. Brains without their own colour (test brains) and a second bank
// with the same brain get a spare colour instead.
const SPARE_COLORS = ["#e8ebef", "#7fd8e0", "#f2d36b", "#ff8fc7", "#b5b9c0"];
let BANK_COLORS = SPARE_COLORS.slice();

function bankColors(brains) {
  const used = new Set();
  return brains.map((brain, bank) => {
    const color = BRAIN_COLOURS[brain];
    if (color && !used.has(color)) {
      used.add(color);
      return color;
    }
    return SPARE_COLORS[bank];
  });
}

// The last Ultima of a Hunter bank is its hunter, and of a Convoy bank its courier
// (brains/hunter.py, brains/convoy.py).
const SPECIAL_ROLES = { Hunter: "hunter", Convoy: "courier" };

const picker = document.getElementById("replay-picker");
const summary = document.getElementById("summary");
const legend = document.getElementById("legend");
const playButton = document.getElementById("play");
const speedPicker = document.getElementById("speed");
const timeSlider = document.getElementById("time");
const clock = document.getElementById("clock");

const TICKS_PER_DAY = 600;  // engine/rules.py
const MAX_HP = 100;         // engine/rules.py
const FLEE_HP = 40;         // brains/fighting.py: the HP bar turns red here
const SHOT_SHOWN_TICKS = 3; // a shot line stays on the map this many ticks
const DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"];

// A canvas draws thousands of road lines much faster than one SVG element each.
const map = L.map("map", { preferCanvas: true });
const OSM_CREDIT = 'Map data from <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
const darkMap = L.tileLayer("https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png", {
  maxZoom: 19,
  subdomains: "abcd",
  attribution: OSM_CREDIT + ', map style by <a href="https://carto.com/attributions">CARTO</a>',
}).addTo(map);
const streetMap = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: OSM_CREDIT });
const noBackground = L.layerGroup();
L.control.layers({ "Dark map": darkMap, "Street map": streetMap, "No background": noBackground }).addTo(map);
L.control.scale({ imperial: false }).addTo(map);

const roadsLayer = L.layerGroup().addTo(map);
const layoutLayer = L.layerGroup().addTo(map);
const shotsLayer = L.layerGroup().addTo(map);
const roadsBySize = {};  // map size -> road lines, so each map is fetched once
const ultimaMarkers = [];  // same order as replay.meta.ultimas

// Playback state. time counts frames and may be fractional: 12.5 is halfway
// between frame 12 and frame 13, which makes the movement smooth.
let replay = null;
let time = 0;
let playing = false;
let lastAnimationTimestamp = null;
let shotsByFrame = new Map();  // frame -> shot events first shown in it
let drawnFrame = null;         // the frame the bars and shots show now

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
    L.polyline(line, { color: "#56606e", weight: 1.5, opacity: 0.55, interactive: false }).addTo(roadsLayer);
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
  const brain = meta.brains[bank];
  const face = BRAIN_COLOURS[brain] ? "background-image:url(img/face-" + brainKey(brain) + ".webp)" : "";
  const icon = L.divIcon({
    className: "vault-icon",
    html: '<div class="vault-face" style="--bank:' + BANK_COLORS[bank] + ";" + face + '">' +
          (face ? "" : bank + 1) + '<span class="vault-number">' + (bank + 1) + "</span></div>",
    iconSize: [44, 44],
  });
  L.marker(position, { icon: icon }).bindTooltip("Vault of " + bankLabel(meta, bank)).addTo(layoutLayer);
}

function drawAtm(meta, atm) {
  L.circleMarker(atm.pos, {
    radius: 5, color: "#000", weight: 2, fillColor: BANK_COLORS[atm.bank], fillOpacity: 1,
  }).bindTooltip("ATM of " + bankLabel(meta, atm.bank)).addTo(layoutLayer);
}

function drawShop(position, meta) {
  drawSafeZone(position, meta.safe_zone_m, "#e8ebef");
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
    item.style.setProperty("--bank", BANK_COLORS[bank]);
    let face;
    if (BRAIN_COLOURS[brain]) {
      face = document.createElement("img");
      face.className = "face";
      face.src = "img/face-" + brainKey(brain) + ".webp";
      face.alt = "";
    } else {
      face = document.createElement("span");
      face.className = "no-face";
      face.textContent = bank + 1;
    }
    const name = document.createElement("span");
    name.innerHTML = '<span class="bank-name">' + brain + '</span> <span class="bank-number">bank ' + (bank + 1) + "</span>";
    const cash = document.createElement("span");
    cash.className = "cash";  // filled in by panels.js as the replay plays
    item.append(face, name, cash);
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

// One Ultima in a frame: [lat, lon, hp, ammo, cargo, ammo capacity, cargo capacity]
const HP = 2, AMMO = 3, CARGO = 4, MAX_AMMO = 5, CARGO_CAPACITY = 6;

function ultimaLabel(index) {  // shown when the mouse is over an Ultima
  const ultima = replay.frames[Math.floor(time)].ultimas[index];
  const id = replay.meta.ultimas[index];
  const role = specialRole(id);
  const name = "Ultima " + ultimaNumber(id) + (role ? ", the " + role + "," : "") + " of " + bankLabel(replay.meta, bankOfUltima(id));
  if (ultima[HP] === 0) {
    return name + ": dead, back at its vault soon";
  }
  return name + ": HP " + ultima[HP] + ", ammo " + ultima[AMMO] + " of " + ultima[MAX_AMMO] +
         ", cargo " + Math.round(ultima[CARGO]) + " of " + ultima[CARGO_CAPACITY];
}

// Ultima ids look like "B2-U3": bank 2, Ultima 3, both counted from 0.
// On screen both are counted from 1, like "Bank 3".
function bankOfUltima(id) {
  return Number(id.slice(1, id.indexOf("-")));
}

function ultimaNumber(id) {
  return Number(id.slice(id.indexOf("-U") + 2)) + 1;
}

function specialRole(id) {
  const bank = bankOfUltima(id);
  const role = SPECIAL_ROLES[replay.meta.brains[bank]];
  const lastNumber = Math.max(...replay.meta.ultimas.filter((other) => bankOfUltima(other) === bank).map(ultimaNumber));
  return role && ultimaNumber(id) === lastNumber ? role : "";
}

function drawUltimas() {
  ultimaMarkers.forEach((marker) => marker.remove());
  ultimaMarkers.length = 0;
  replay.meta.ultimas.forEach((id, index) => {
    const color = BANK_COLORS[bankOfUltima(id)];
    const role = specialRole(id);
    const icon = L.divIcon({
      className: "ultima-icon " + role,
      html: '<div class="dot" style="background:' + color + ";--glow:" + color + '"><span>' +
            (role === "hunter" ? "" : ultimaNumber(id)) + "</span></div>" +
            '<div class="bars"><span class="bar hp"><i></i></span><span class="bar ammo"><i></i></span>' +
            '<span class="bar cargo"><i></i></span></div>',
      iconSize: [24, 36],
      iconAnchor: [12, 9],  // the centre of the dot sits on the Ultima's spot
    });
    // Markers are moved as page elements, so the canvas with the roads is
    // not redrawn on every animation step.
    const marker = L.marker(replay.frames[0].ultimas[index].slice(0, 2), { icon: icon, zIndexOffset: 1000 });
    marker.bindTooltip(() => ultimaLabel(index));
    marker.on("click", () => selectUltima(id));  // panels.js: its decisions in the Why panel
    ultimaMarkers.push(marker.addTo(map));
  });
}

function markSelectedUltima(selectedId) {
  ultimaMarkers.forEach((marker, index) => {
    const element = marker.getElement();
    if (element) {
      element.classList.toggle("selected", replay.meta.ultimas[index] === selectedId);
    }
  });
}

// Bars, deaths and shots: redrawn only when the shown frame changes.

function setBar(element, share) {
  element.style.width = Math.round(100 * Math.min(Math.max(share, 0), 1)) + "%";
}

function showBars(frameIndex) {
  const ultimas = replay.frames[frameIndex].ultimas;
  ultimaMarkers.forEach((marker, index) => {
    const element = marker.getElement();
    if (!element) {
      return;
    }
    const ultima = ultimas[index];
    element.classList.toggle("dead", ultima[HP] === 0);
    setBar(element.querySelector(".hp i"), ultima[HP] / MAX_HP);
    element.querySelector(".hp").classList.toggle("low", ultima[HP] <= FLEE_HP);
    setBar(element.querySelector(".ammo i"), ultima[AMMO] / ultima[MAX_AMMO]);
    setBar(element.querySelector(".cargo i"), ultima[CARGO] / ultima[CARGO_CAPACITY]);
  });
}

function indexShots() {
  shotsByFrame = new Map();
  for (const event of replay.events) {
    if (event.type === "shot") {
      const frame = eventFrame(event);  // panels.js
      if (!shotsByFrame.has(frame)) {
        shotsByFrame.set(frame, []);
      }
      shotsByFrame.get(frame).push(event);
    }
  }
}

function drawShot(event, frameIndex) {
  // Shots are fired from where both stood at the start of the tick.
  const start = replay.frames[frameIndex - 1].ultimas;
  const ids = replay.meta.ultimas;
  const from = start[ids.indexOf(event.shooter)].slice(0, 2);
  const to = start[ids.indexOf(event.target)].slice(0, 2);
  L.polyline([from, to], {
    color: BANK_COLORS[bankOfUltima(event.shooter)],
    weight: event.hit ? 4 : 2,
    dashArray: event.hit ? null : "4 4",   // a miss is dashed
    interactive: false,
  }).addTo(shotsLayer);
}

function showShots(frameIndex) {
  shotsLayer.clearLayers();
  for (let frame = Math.max(1, frameIndex - SHOT_SHOWN_TICKS + 1); frame <= frameIndex; frame++) {
    for (const event of shotsByFrame.get(frame) || []) {
      drawShot(event, frame);
    }
  }
}

function showFightLayer(frameIndex) {
  if (frameIndex === drawnFrame) {
    return;  // the animation calls this many times per tick
  }
  drawnFrame = frameIndex;
  showBars(frameIndex);
  showShots(frameIndex);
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
  showFightLayer(before);
  showPanels(before);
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
    BANK_COLORS = bankColors(meta.brains);
    drawRoads(await roadLines(meta.size_m));
    drawLayout(meta);
    drawUltimas();
    indexShots();
    drawnFrame = null;
    setUpPanels();
    timeSlider.max = lastFrame();
    showTime(0);
    summary.textContent = "Map seed " + meta.layout_seed + ", " + meta.size_m / 1000 + " km map";
  } catch (error) {
    summary.textContent = "Could not load " + name + ": " + error.message;
  }
}

function replayTitle(name) {
  // "layout_01_tactician_planner_strategist_hunter_convoy" becomes
  // "Map 1: Tactician, Planner, Strategist, Hunter, Convoy"
  const parts = name.split("_");
  if (parts[0] !== "layout" || parts.length < 3) {
    return name;
  }
  const brains = parts.slice(2).map((brain) => brain.charAt(0).toUpperCase() + brain.slice(1));
  return "Map " + Number(parts[1]) + ": " + brains.join(", ");
}

async function start() {
  const names = await fetchJson("/api/replays");
  if (names.length === 0) {
    summary.textContent = "No games saved yet. Make one with: python -m app.make_replay --layout 1";
    return;
  }
  for (const name of names) {
    picker.add(new Option(replayTitle(name), name));
  }
  picker.addEventListener("change", () => loadReplay(picker.value));
  setUpControls();
  loadReplay(names[0]);
}

start();
