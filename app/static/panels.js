// The side panels that follow the replay's current tick: each bank's vault
// cash (numbers and chart), the brains' decisions with their reasons ("Why")
// and the list of events so far.
// Uses BANK_COLORS, DAY_NAMES, TICKS_PER_DAY and the replay from viewer.js.

const cashCanvas = document.getElementById("cash-chart");
const eventList = document.getElementById("events");
const decisionList = document.getElementById("decisions");
const whyTitle = document.getElementById("why-title");
const whyHint = document.getElementById("why-hint");
const whyAllButton = document.getElementById("why-all");
const EVENTS_SHOWN = 50;     // newest first; older ones are still in the replay
const DECISIONS_SHOWN = 30;

let cashChart = null;
let cashPoints = [];      // per bank, the chart points of the whole week
let eventFrames = [];     // per event, the first frame that shows it
let decisionFrames = [];  // per decision, the first frame that shows it
let selectedUltima = null;  // an Ultima id when one was clicked, else null (every Ultima)
let shownFrame = null;

// Vault cash

function cashChangePoints(frames, bank) {
  // Vault cash only changes now and then (deliveries, purchases), so keeping the points around each
  // change draws exactly the same line with far fewer points.
  const points = [{ x: 0, y: frames[0].vault_cash[bank] }];
  for (let frame = 1; frame < frames.length; frame++) {
    const before = frames[frame - 1].vault_cash[bank];
    const now = frames[frame].vault_cash[bank];
    if (now !== before) {
      points.push({ x: frame - 1, y: before }, { x: frame, y: now });
    }
  }
  return points;
}

function pointsUpTo(points, frame, cashNow) {
  const shown = points.filter((point) => point.x <= frame);
  shown.push({ x: frame, y: cashNow });  // the line reaches the current tick
  return shown;
}

function dayLabel(value) {
  const day = value / TICKS_PER_DAY;
  return day < DAY_NAMES.length ? DAY_NAMES[day].slice(0, 3) : "";
}

function makeCashChart() {
  return new Chart(cashCanvas, {
    type: "line",
    data: {
      datasets: replay.meta.brains.map((_, bank) => ({
        data: [],
        borderColor: BANK_COLORS[bank],
        borderWidth: 2,
        pointRadius: 0,
      })),
    },
    options: {
      animation: false,
      maintainAspectRatio: false,
      plugins: { legend: { display: false }, tooltip: { enabled: false } },
      scales: {
        x: {
          type: "linear", min: 0, max: lastFrame(),
          grid: { color: "#1a1e24" },
          ticks: { stepSize: TICKS_PER_DAY, callback: dayLabel, color: "#9ba3ae" },
        },
        y: { beginAtZero: true, grid: { color: "#1a1e24" }, ticks: { color: "#9ba3ae" } },
      },
    },
  });
}

function showCash(frame) {
  const cash = replay.frames[frame].vault_cash;
  cashChart.data.datasets.forEach((dataset, bank) => {
    dataset.data = pointsUpTo(cashPoints[bank], frame, cash[bank]);
  });
  cashChart.update("none");
  document.querySelectorAll("#legend .cash").forEach((cell, bank) => {
    cell.textContent = Math.round(cash[bank]).toLocaleString("en-US");
  });
}

// Events

function eventFrame(event) {
  // An event logged during tick t of a day first shows in the frame after it.
  return (event.day - 1) * TICKS_PER_DAY + event.tick + 1;
}

function ultimaName(id) {
  return "Bank " + (bankOfUltima(id) + 1) + " Ultima " + ultimaNumber(id);
}

function shotText(event) {
  const result = event.hit ? "hit, " + event.damage + " damage" : "missed";
  return ultimaName(event.shooter) + " shot at " + ultimaName(event.target) +
         " from " + Math.round(event.meters) + " m: " + result;
}

function deathText(event) {
  let text = ultimaName(event.victim) + " was killed by " + ultimaName(event.killer);
  if (event.loot > 0) {
    text += ", who took " + Math.round(event.loot);
  }
  if (event.lost > 0) {
    text += "; " + Math.round(event.lost) + " lost";
  }
  return text;
}

function eventText(event) {
  const amount = Math.round(event.amount);
  switch (event.type) {
    case "collect": return ultimaName(event.ultima) + " collected " + amount + " at an ATM";
    case "deliver": return ultimaName(event.ultima) + " delivered " + amount + " to its vault";
    case "handover": return ultimaName(event.ultima) + " handed " + amount + " to " + ultimaName(event.receiver);
    case "day_end_loss": return ultimaName(event.ultima) + " lost " + amount + " still carried at day end";
    case "day_end": return "End of " + DAY_NAMES[event.day - 1];
    case "shot": return shotText(event);
    case "death": return deathText(event);
    case "respawn": return ultimaName(event.ultima) + " is back at its vault";
    case "ammo_bought": return ultimaName(event.ultima) + " refilled " + event.shots + " shots for " + event.cost;
    case "buy": return ultimaName(event.ultima) + " bought " + event.upgrade + " tier " + event.tier + " for " + event.price;
    default: return event.type;  // a new event type the viewer does not describe yet
  }
}

function eventColor(event) {
  const ultima = event.ultima || event.shooter || event.victim;
  return ultima ? BANK_COLORS[bankOfUltima(ultima)] : "#6c737d";
}

function countUpTo(frames, frame) {
  // How many entries already show at this frame. frames is sorted, so a binary search finds it quickly.
  let low = 0;
  let high = frames.length;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (frames[middle] <= frame) {
      low = middle + 1;
    } else {
      high = middle;
    }
  }
  return low;
}

function whenText(entry) {
  return DAY_NAMES[entry.day - 1].slice(0, 3) + " " + (entry.tick + 1);
}

function listItem(color, text) {
  const item = document.createElement("li");
  const swatch = document.createElement("span");
  swatch.className = "swatch";
  swatch.style.background = color;
  item.append(swatch, text);
  return item;
}

function showEvents(frame) {
  const count = countUpTo(eventFrames, frame);
  const newest = replay.events.slice(Math.max(0, count - EVENTS_SHOWN), count).reverse();
  eventList.innerHTML = "";
  for (const event of newest) {
    eventList.append(listItem(eventColor(event), whenText(event) + ": " + eventText(event)));
  }
}

// Why: the brains' decisions (brains/decision_log.py)

function readableIds(text) {
  // "B2-U3" becomes "Bank 3 Ultima 4", as everywhere else on screen.
  return text.replace(/B(\d+)-U(\d+)/g, (_, bank, number) =>
    "Bank " + (Number(bank) + 1) + " Ultima " + (Number(number) + 1));
}

function showDecisions(frame) {
  const decisions = replay.decisions || [];  // replays made before step 6.5 have none
  const count = countUpTo(decisionFrames, frame);
  const newest = [];
  for (let index = count - 1; index >= 0 && newest.length < DECISIONS_SHOWN; index--) {
    if (selectedUltima === null || decisions[index].ultima === selectedUltima) {
      newest.push(decisions[index]);
    }
  }
  decisionList.innerHTML = "";
  for (const decision of newest) {
    const color = BANK_COLORS[bankOfUltima(decision.ultima)];
    let text = decision.text;
    if (selectedUltima !== null) {
      text = text.replace(selectedUltima + " ", "");  // its name is already in the title
    }
    decisionList.append(listItem(color, whenText(decision) + ": " + readableIds(text)));
  }
  if (decisions.length === 0) {
    decisionList.append(listItem("#6c737d", "This replay has no decisions. Make it again with app.make_replay."));
  }
}

function selectUltima(id) {
  // Clicking the selected Ultima again shows every Ultima again.
  selectedUltima = id === selectedUltima ? null : id;
  if (selectedUltima === null) {
    whyTitle.textContent = "Why: every Ultima";
  } else {
    const bank = bankOfUltima(selectedUltima);
    whyTitle.textContent = "Why: " + readableIds(selectedUltima) + " (" + replay.meta.brains[bank] + ")";
  }
  whyHint.hidden = selectedUltima !== null;
  whyAllButton.hidden = selectedUltima === null;
  markSelectedUltima(selectedUltima);  // viewer.js
  if (shownFrame !== null) {
    showDecisions(shownFrame);
  }
}

whyAllButton.addEventListener("click", () => selectUltima(null));

// Called by viewer.js

function setUpPanels() {
  if (cashChart !== null) {
    cashChart.destroy();
  }
  cashPoints = replay.meta.brains.map((_, bank) => cashChangePoints(replay.frames, bank));
  eventFrames = replay.events.map(eventFrame);
  decisionFrames = (replay.decisions || []).map(eventFrame);
  cashChart = makeCashChart();
  shownFrame = null;
  selectUltima(null);   // a new replay starts with every Ultima
}

function showPanels(frame) {
  if (frame === shownFrame) {
    return;  // the animation calls this many times per tick
  }
  shownFrame = frame;
  showCash(frame);
  showDecisions(frame);
  showEvents(frame);
}
