// Brains page: one full screen per brain, built from brains-data.js, plus a
// rail of small faces on the side to jump between them.

const screens = document.getElementById("brain-screens");
const rail = document.querySelector(".rail");

function brainScreen(name, index) {
  const brain = BRAINS[name];
  const key = brainKey(name);
  const section = document.createElement("section");
  section.className = "brain-screen" + (index % 2 ? " flipped" : "");
  section.id = key;
  section.style.setProperty("--brain", BRAIN_COLOURS[name]);
  section.setAttribute("aria-labelledby", key + "-name");
  section.innerHTML =
    '<img class="brain-image" src="' + brain.image + '" alt="The ' + name + ' as a chrome robot" loading="lazy">' +
    '<div class="brain-text">' +
    '<p class="brain-title">' + brain.title + "</p>" +
    '<h2 class="brain-big" id="' + key + '-name">' + name + "</h2>" +
    '<p class="lead">' + brain.tagline + "</p>" +
    '<dl class="brain-facts">' +
    "<div><dt>Course method</dt><dd>" + brain.method + "</dd></div>" +
    "<div><dt>How it plays</dt><dd>" + brain.plays + "</dd></div>" +
    "<div><dt>Watch for in a replay</dt><dd>" + brain.watch + "</dd></div>" +
    "</dl>" +
    '<div class="brain-foot">' +
    '<p class="brain-result" data-brain="' + name + '"></p>' +
    '<a class="button" href="brain.html?b=' + key + '">See how it decides</a>' +
    "</div>" +
    "</div>";
  return section;
}

function railLink(name) {
  const link = document.createElement("a");
  link.href = "#" + brainKey(name);
  link.title = name;
  link.style.setProperty("--brain", BRAIN_COLOURS[name]);
  link.innerHTML = '<img src="img/face-' + brainKey(name) + '.webp" alt=""><span>' + name + "</span>";
  return link;
}

function markVisible() {
  // The rail highlights the brain whose screen fills most of the window.
  const observer = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (entry.isIntersecting) {
        rail.querySelectorAll("a").forEach((link) =>
          link.toggleAttribute("aria-current", link.hash === "#" + entry.target.id));
      }
    }
  }, { threshold: 0.55 });
  screens.querySelectorAll(".brain-screen").forEach((section) => observer.observe(section));
}

async function showResults() {
  try {
    const results = await loadResults();
    for (const cell of document.querySelectorAll(".brain-result")) {
      const brain = cell.dataset.brain;
      const value = results.vault_vs_game[brain].mean;
      cell.innerHTML = '<span class="figure-number">' + signed(value) + "</span>" +
        '<span class="muted">cash a week compared with the average bank of the same game, over 150 games</span>';
    }
  } catch (error) {
    // The page still reads well without the numbers.
  }
}

BRAIN_ORDER.forEach((name, index) => {
  screens.append(brainScreen(name, index));
  rail.append(railLink(name));
});
markVisible();
showResults();
