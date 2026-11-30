// One brain's own page: brain.html?b=hunter. Built from brains-data.js and
// the 150 game results.

const page = document.getElementById("brain-page");

function chosenBrain() {
  const key = new URLSearchParams(location.search).get("b") || "";
  return BRAIN_ORDER.find((name) => brainKey(name) === key.toLowerCase()) || BRAIN_ORDER[0];
}

function list(items, tag) {
  return "<" + tag + ">" + items.map((item) => "<li>" + item + "</li>").join("") + "</" + tag + ">";
}

function neighbour(name, step) {
  const index = BRAIN_ORDER.indexOf(name);
  return BRAIN_ORDER[(index + step + BRAIN_ORDER.length) % BRAIN_ORDER.length];
}

function neighbourLink(name, label) {
  return '<a class="neighbour" href="brain.html?b=' + brainKey(name) + '" style="--brain:' + BRAIN_COLOURS[name] + '">' +
    '<img src="img/face-' + brainKey(name) + '.webp" alt="">' +
    '<span><span class="muted">' + label + "</span>" + name + "</span></a>";
}

function render(name) {
  const brain = BRAINS[name];
  document.title = name + " · Vault Wars";
  page.style.setProperty("--brain", BRAIN_COLOURS[name]);
  page.innerHTML =
    '<header class="brain-hero">' +
    '<img src="' + brain.wide + '" alt="The ' + name + ' as a chrome robot">' +
    '<div class="page brain-hero-text">' +
    '<a class="back" href="brains.html#' + brainKey(name) + '">All five brains</a>' +
    '<h1 class="rise">' + name + "</h1>" +
    '<p class="lead rise later">' + brain.title + ". " + brain.tagline + "</p>" +
    "</div></header>" +

    '<section class="section page two-col">' +
    "<div><h2>What it does</h2></div>" +
    '<div class="prose"><p>' + brain.plays + '</p><p class="muted">Course method: ' + brain.method + "</p></div>" +
    "</section>" +

    '<section class="section page">' +
    '<div class="section-head"><h2>How it decides</h2></div>' +
    '<ol class="steps">' + brain.how.map(([title, text]) =>
      "<li><h3>" + title + "</h3><p>" + text + "</p></li>").join("") + "</ol>" +
    "</section>" +

    '<section class="section page two-col example">' +
    "<div><h2>A worked example</h2><p class=\"muted\">" + brain.example.note + "</p></div>" +
    '<div class="prose"><p class="setup">' + brain.example.setup + "</p>" + list(brain.example.steps, "ol") + "</div>" +
    "</section>" +

    '<section class="section page">' +
    '<div class="section-head"><h2>In 150 games</h2>' +
    '<p class="lead">Averages over every game, with this brain in every seat on all 30 maps.</p></div>' +
    '<div class="tiles" id="tiles"><p class="muted">Loading the results...</p></div>' +
    '<div class="verdict">' +
    "<div><h3>Strength</h3><p>" + brain.strengths + "</p></div>" +
    "<div><h3>Weakness</h3><p>" + brain.weaknesses + "</p></div>" +
    "</div>" +
    "</section>" +

    '<nav class="page neighbours" aria-label="Other brains">' +
    neighbourLink(neighbour(name, -1), "Previous") + neighbourLink(neighbour(name, 1), "Next") +
    "</nav>";
}

function tile(value, label) {
  return '<div class="tile"><span class="figure-number">' + value + '</span><span class="muted">' + label + "</span></div>";
}

async function renderTiles(name) {
  const tiles = document.getElementById("tiles");
  try {
    const summary = (await loadResults()).summary;
    const s = (metric) => summary[metric][name];
    tiles.innerHTML =
      tile(signed(s("vault_vs_game").mean), "cash a week compared with the average bank of the same game") +
      tile(s("rank").mean.toFixed(1), "average finishing place, 1 is best") +
      tile(whole(s("loot").mean), "cash taken from rivals per game") +
      tile(whole(s("cash_lost").mean), "cash lost on the road per game") +
      tile(s("kills").mean.toFixed(1) + " / " + s("deaths").mean.toFixed(1), "kills and deaths per game") +
      tile(s("think_seconds").mean.toFixed(1) + " s", "thinking time per week");
  } catch (error) {
    tiles.innerHTML = '<p class="muted">The results file is missing. Make it with: python -m experiments.charts</p>';
  }
}

const brainName = chosenBrain();
render(brainName);
renderTiles(brainName);
