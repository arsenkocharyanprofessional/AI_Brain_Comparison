// The side panels that follow the replay's current tick: each bank's vault
// cash (numbers and chart) and the list of events so far.
// Uses BANK_COLORS, DAY_NAMES, TICKS_PER_DAY and the replay from viewer.js.

const cashCanvas = document.getElementById("cash-chart");
const eventList = document.getElementById("events");
const EVENTS_SHOWN = 50;  // newest first; older ones are still in the replay

let cashChart = null;
let cashPoints = [];   // per bank, the chart points of the whole week
let eventFrames = [];  // per event, the first frame that shows it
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
          ticks: { stepSize: TICKS_PER_DAY, callback: dayLabel },
        },
        y: { beginAtZero: true },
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
  return ultima ? BANK_COLORS[bankOfUltima(ultima)] : "#888";
}

function countEventsUpTo(frame) {
  // eventFrames is sorted, so a binary search finds the count quickly.
  let low = 0;
  let high = eventFrames.length;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if (eventFrames[middle] <= frame) {
      low = middle + 1;
    } else {
      high = middle;
    }
  }
  return low;
}

function showEvents(frame) {
  const count = countEventsUpTo(frame);
  const newest = replay.events.slice(Math.max(0, count - EVENTS_SHOWN), count).reverse();
  eventList.innerHTML = "";
  for (const event of newest) {
    const item = document.createElement("li");
    const swatch = document.createElement("span");
    swatch.className = "swatch";
    swatch.style.background = eventColor(event);
    const when = DAY_NAMES[event.day - 1].slice(0, 3) + " " + (event.tick + 1);
    item.append(swatch, when + ": " + eventText(event));
    eventList.append(item);
  }
}

// Called by viewer.js

function setUpPanels() {
  if (cashChart !== null) {
    cashChart.destroy();
  }
  cashPoints = replay.meta.brains.map((_, bank) => cashChangePoints(replay.frames, bank));
  eventFrames = replay.events.map(eventFrame);
  cashChart = makeCashChart();
  shownFrame = null;
}

function showPanels(frame) {
  if (frame === shownFrame) {
    return;  // the animation calls this many times per tick
  }
  shownFrame = frame;
  showCash(frame);
  showEvents(frame);
}
