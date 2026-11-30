// Shared parts of every page: the top menu, the footer, and the facts about
// the five brains that several pages show.

const PAGES = [
  ["index.html", "Home"],
  ["brains.html", "Brains"],
  ["replay.html", "Replays"],
  ["results.html", "Results"],
  ["method.html", "Method"],
];

// The order the brains are introduced in: the control first, then from the
// most aggressive to the most cooperative.
const BRAIN_ORDER = ["Planner", "Hunter", "Strategist", "Tactician", "Convoy"];

const BRAIN_COLOURS = {
  Planner: "#4b8eff", Convoy: "#2fd27a", Hunter: "#ff4040", Strategist: "#a978ff", Tactician: "#ffa53c",
};

function brainKey(name) {
  return name.toLowerCase();
}

function buildNav() {
  const here = location.pathname.split("/").pop() || "index.html";
  const current = here === "brain.html" ? "brains.html" : here;
  const nav = document.createElement("nav");
  nav.className = "nav";
  nav.setAttribute("aria-label", "Main");
  nav.innerHTML =
    '<a class="brand" href="index.html"><img src="img/star.webp" alt="">Vault Wars</a>' +
    '<button class="nav-toggle" type="button" aria-expanded="false">Menu</button>' +
    "<ul>" + PAGES.map(([file, label]) =>
      '<li><a href="' + file + '"' + (file === current ? ' aria-current="page"' : "") + ">" + label + "</a></li>"
    ).join("") + "</ul>";
  document.body.prepend(nav);

  const toggle = nav.querySelector(".nav-toggle");
  toggle.addEventListener("click", () => {
    const open = nav.classList.toggle("open");
    toggle.setAttribute("aria-expanded", String(open));
  });

  // Over a full screen picture the menu starts see through, and turns solid
  // once the page scrolls, so it never covers text with nothing behind it.
  if (document.body.dataset.nav === "solid") {
    nav.classList.add("always-solid");
  } else {
    const update = () => nav.classList.toggle("solid", window.scrollY > 40);
    update();
    window.addEventListener("scroll", update, { passive: true });
  }
}

function buildFooter() {
  if (document.body.dataset.footer === "none") {
    return;
  }
  const footer = document.createElement("footer");
  footer.className = "footer";
  footer.innerHTML =
    '<div class="page">' +
    "<span>Vault Wars. CS246/346 Artificial Intelligence group project, American University of Armenia.</span>" +
    "<span>Run it yourself: <code>python -m app.server</code>, then open localhost:8000</span>" +
    '<span>Map data from <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors</span>' +
    "</div>";
  document.body.append(footer);
}

async function loadResults() {
  const response = await fetch("data/results.json");
  if (!response.ok) {
    throw new Error("data/results.json answered " + response.status);
  }
  return response.json();
}

function signed(value) {
  const rounded = Math.round(value);
  return (rounded > 0 ? "+" : rounded < 0 ? "−" : "") + Math.abs(rounded).toLocaleString("en-US");
}

function whole(value) {
  return Math.round(value).toLocaleString("en-US");
}

buildNav();
buildFooter();
