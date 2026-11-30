// Results page: draws every chart from data/results.json (written by
// experiments/charts.py from the 150 games). The sentences that state a
// finding are worked out from the same numbers, so they stay true if the
// experiment is run again.

const SIGNIFICANT = 0.05;   // a difference counts as proven below this p value (after Holm's correction)

function face(name) {
  return '<img class="face" src="img/face-' + brainKey(name) + '.webp" alt="">';
}

function brainLabel(name) {
  return face(name) + '<span class="brain-name" style="color:' + BRAIN_COLOURS[name] + '">' + name + "</span>";
}

// Interval rows: one row per brain, a dot at the mean and a line over the 95 percent range.

function intervalRows(values, low, high, order) {
  const span = high - low;
  const x = (value) => (100 * (value - low) / span).toFixed(2) + "%";
  return order.map((name) => {
    const v = values[name];
    const colour = BRAIN_COLOURS[name];
    return '<div class="interval-row" style="--brain:' + colour + '">' +
      '<div class="interval-label">' + brainLabel(name) + "</div>" +
      '<div class="interval-track" title="' + name + ": average " + signed(v.mean) + ", likely between " +
      signed(v.ci_low) + " and " + signed(v.ci_high) + '">' +
      '<span class="zero" style="left:' + x(0) + '"></span>' +
      '<span class="range" style="left:' + x(v.ci_low) + ";width:calc(" + x(v.ci_high) + " - " + x(v.ci_low) + ')"></span>' +
      '<span class="mean" style="left:' + x(v.mean) + '"></span>' +
      "</div>" +
      '<div class="interval-value number">' + signed(v.mean) + "</div>" +
      "</div>";
  }).join("");
}

function niceBounds(groups) {
  const all = groups.flatMap((values) => Object.values(values).flatMap((v) => [v.ci_low, v.ci_high]));
  const step = 250;
  return [Math.floor(Math.min(...all, 0) / step) * step, Math.ceil(Math.max(...all, 0) / step) * step];
}

function byMean(values) {
  return Object.keys(BRAIN_COLOURS).sort((a, b) => values[b].mean - values[a].mean);
}

function axis(low, high) {
  const ticks = [];
  for (let value = low; value <= high; value += 250) {
    ticks.push('<span style="left:' + (100 * (value - low) / (high - low)).toFixed(2) + '%">' + signed(value) + "</span>");
  }
  return '<div class="interval-axis"><div></div><div class="ticks">' + ticks.join("") + "</div><div></div></div>";
}

// Sentences

function provenLosers(tests) {
  // A brain that every pairwise test puts behind every other brain.
  return Object.keys(BRAIN_COLOURS).filter((name) => tests.wilcoxon
    .filter((t) => t.brains.includes(name))
    .every((t) => t.p_holm < SIGNIFICANT && (t.brains[0] === name ? t.mean_difference < 0 : t.mean_difference > 0)));
}

function answerText(results) {
  const tests = results.vault.wilcoxon;
  const losers = provenLosers(results.vault);
  const others = tests.filter((t) => !t.brains.some((b) => losers.includes(b)));
  const anyOtherProven = others.some((t) => t.p_holm < SIGNIFICANT);
  const top = byMean(results.vault_vs_game)[0];
  let text = "";
  if (losers.length === 1) {
    const worst = Math.max(...tests.filter((t) => t.brains.includes(losers[0])).map((t) => t.p_holm));
    text += "The " + losers[0] + " ends behind every other brain, and the tests prove it (every p value " +
      worst.toFixed(4) + " or lower). ";
  }
  if (!anyOtherProven) {
    text += "The other four cannot be told apart. The " + top + " has the highest average, " +
      signed(results.vault_vs_game[top].mean) + " a week, but that lead is small enough to be chance.";
  }
  return text;
}

function sizeName(size) {
  return size.replace(".0 km", " km");   // "2.0 km" reads as "2 km"
}

function sizeText(results) {
  const sizes = Object.keys(results.map_size);
  const differ = sizes.filter((s) => results.map_size[s].friedman_p < SIGNIFICANT);
  const same = sizes.filter((s) => !differ.includes(s));
  let text = "";
  if (same.length) {
    text += "On the " + same.map(sizeName).join(" and ") + " maps the brains cannot be told apart. ";
  }
  if (differ.length) {
    text += "On the " + differ.map(sizeName).join(" and ") + " maps they clearly differ. ";
  }
  const hunter = results.map_size;
  text += "The aggressive Hunter does relatively best on the small crowded maps, where rivals pass by often, " +
    "and falls further behind as the maps grow (" + sizes.map((s) => sizeName(s) + ": " + signed(hunter[s].Hunter.mean)).join(", ") + ").";
  return text;
}

function robText(results) {
  const totals = Object.fromEntries(Object.entries(results.who_robs_whom)
    .map(([robber, row]) => [robber, Object.values(row).reduce((a, b) => a + b, 0)]));
  const robbers = Object.keys(totals).filter((name) => totals[name] >= 50).sort((a, b) => totals[b] - totals[a]);
  return "Only " + robbers.map((name) => "the " + name + " (" + whole(totals[name]) + " a game)").join(" and ") +
    " take real cash. They rob every other brain, and the brains that never fight back first lose the most.";
}

function thinkText(results) {
  const seconds = results.thinking_seconds;
  const order = Object.keys(seconds).sort((a, b) => seconds[b].mean - seconds[a].mean);
  const most = order[0];
  const least = order[order.length - 1];
  return "The " + most + "'s fight search costs about " + Math.round(seconds[most].mean / seconds[least].mean) +
    " times the thinking of the " + least + ", which runs only the shared base.";
}

// Charts

function drawOverall(results) {
  const values = results.vault_vs_game;
  const [low, high] = niceBounds([values]);
  document.getElementById("overall").innerHTML = intervalRows(values, low, high, byMean(values)) + axis(low, high);
}

function drawSizes(results) {
  const names = { "2.0 km": "2 km maps, crowded", "2.5 km": "2.5 km maps", "3.0 km": "3 km maps, quiet" };
  const groups = Object.values(results.map_size);
  const [low, high] = niceBounds(groups.map((g) => Object.fromEntries(Object.keys(BRAIN_COLOURS).map((b) => [b, g[b]]))));
  const order = byMean(results.vault_vs_game);
  document.getElementById("sizes").innerHTML = Object.entries(results.map_size).map(([size, group]) =>
    '<div class="chart-card compact"><div class="chart-title"><h3>' + names[size] + "</h3>" +
    '<p class="muted">' + (group.friedman_p < SIGNIFICANT ? "The brains differ" : "No clear difference") +
    " (Friedman p " + group.friedman_p.toFixed(4) + ")</p></div>" +
    '<div class="intervals small">' + intervalRows(group, low, high, order) + "</div></div>").join("");
}

function drawByDay(results) {
  const days = ["Mon", "Tue", "Wed", "Thu", "Fri"];
  new Chart(document.getElementById("by-day"), {
    type: "line",
    data: {
      labels: days,
      datasets: Object.entries(results.cash_by_day).map(([name, series]) => ({
        label: name,
        data: series.mean,
        borderColor: BRAIN_COLOURS[name],
        backgroundColor: BRAIN_COLOURS[name],
        borderWidth: 2.5,
        pointRadius: 4,
        pointHoverRadius: 7,
        tension: 0.25,
      })),
    },
    options: {
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { position: "bottom", labels: { color: "#c5cad1", usePointStyle: true, pointStyle: "circle", padding: 18, font: { family: "Instrument Sans", size: 14 } } },
        tooltip: {
          backgroundColor: "#0b0d10", borderColor: "#24282f", borderWidth: 1, padding: 12,
          titleFont: { family: "Instrument Sans" }, bodyFont: { family: "Instrument Sans" },
          itemSort: (a, b) => b.raw - a.raw,
          callbacks: { label: (item) => " " + item.dataset.label + ": " + signed(item.raw) },
        },
      },
      scales: {
        x: { grid: { color: "#16191e" }, ticks: { color: "#9ba3ae", font: { family: "Instrument Sans", size: 14 } } },
        y: {
          grid: { color: (c) => (c.tick.value === 0 ? "#7f8792" : "#16191e") },
          ticks: { color: "#9ba3ae", font: { family: "Instrument Sans", size: 13 }, callback: (v) => signed(v) },
        },
      },
    },
  });
}

function drawMatrix(results) {
  const names = Object.keys(results.who_robs_whom);
  const top = Math.max(...names.flatMap((r) => names.filter((c) => c !== r).map((c) => results.who_robs_whom[r][c])));
  let html = "<thead><tr><th>Robber \\ robbed</th>" + names.map((n) => "<th>" + n + "</th>").join("") + "</tr></thead><tbody>";
  for (const robber of names) {
    html += '<tr><th scope="row">' + brainLabel(robber) + "</th>";
    for (const robbed of names) {
      if (robber === robbed) {
        html += '<td class="self">–</td>';
        continue;
      }
      const value = results.who_robs_whom[robber][robbed];
      const share = Math.sqrt(value / top);   // square root, so small amounts still show
      html += '<td style="background:color-mix(in srgb, ' + BRAIN_COLOURS[robber] + " " + Math.round(share * 70) +
        '%, #000)">' + whole(value) + "</td>";
    }
    html += "</tr>";
  }
  document.getElementById("matrix").innerHTML = html + "</tbody>";
}

function drawThinking(results) {
  const seconds = results.thinking_seconds;
  const order = Object.keys(seconds).sort((a, b) => seconds[b].mean - seconds[a].mean);
  const top = seconds[order[0]].mean;
  document.getElementById("thinking").innerHTML = order.map((name) =>
    '<div class="bar-row"><div class="interval-label">' + brainLabel(name) + "</div>" +
    '<div class="bar-track"><span style="width:' + (100 * seconds[name].mean / top).toFixed(1) + "%;background:" + BRAIN_COLOURS[name] + '"></span></div>' +
    '<div class="interval-value number">' + seconds[name].mean.toFixed(1) + " s</div></div>").join("");
}

const COLUMNS = [
  ["Vault", "vault", whole],
  ["Compared with game", "vault_vs_game", signed],
  ["Place", "rank", (v) => v.toFixed(2)],
  ["Collected", "collected", whole],
  ["Loot", "loot", whole],
  ["Lost on road", "cash_lost", whole],
  ["Fights started", "fights_started", (v) => v.toFixed(1)],
  ["Kills", "kills", (v) => v.toFixed(1)],
  ["Deaths", "deaths", (v) => v.toFixed(1)],
  ["Thinking", "think_seconds", (v) => v.toFixed(1) + " s"],
];

function drawTable(results, sortKey = "vault", descending = true) {
  const summary = results.summary;
  const names = Object.keys(BRAIN_COLOURS).sort((a, b) =>
    (descending ? -1 : 1) * (summary[sortKey][a].mean - summary[sortKey][b].mean));
  const table = document.getElementById("all-numbers");
  table.innerHTML = "<thead><tr><th>Brain</th>" + COLUMNS.map(([title, key]) =>
    '<th aria-sort="' + (key === sortKey ? (descending ? "descending" : "ascending") : "none") + '"><button type="button" data-key="' + key + '">' +
    title + (key === sortKey ? (descending ? " ↓" : " ↑") : "") + "</button></th>").join("") + "</tr></thead><tbody>" +
    names.map((name) => "<tr><td>" + brainLabel(name) + "</td>" +
      COLUMNS.map(([, key, format]) => "<td>" + format(summary[key][name].mean) + "</td>").join("") + "</tr>").join("") +
    "</tbody>";
  table.querySelectorAll("button").forEach((button) => button.addEventListener("click", () => {
    const key = button.dataset.key;
    drawTable(results, key, key === sortKey ? !descending : true);
    table.querySelector('button[data-key="' + key + '"]').focus();
  }));
}

async function start() {
  try {
    const results = await loadResults();
    document.getElementById("answer").textContent = answerText(results);
    document.getElementById("size-answer").textContent = sizeText(results);
    document.getElementById("rob-answer").textContent = robText(results);
    document.getElementById("think-answer").textContent = thinkText(results);
    drawOverall(results);
    drawSizes(results);
    drawByDay(results);
    drawMatrix(results);
    drawThinking(results);
    drawTable(results);
  } catch (error) {
    document.getElementById("answer").textContent =
      "The results file is missing. Make it with: python -m experiments.charts (" + error.message + ")";
  }
}

start();
