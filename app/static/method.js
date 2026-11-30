// Method page: the seating of map 1 in its 5 games, as experiments/batch.py
// draws it (python -c "from experiments.batch import seat_brains; print(seat_brains(1, 0))").

const MAP_1_GAMES = [
  ["Tactician", "Planner", "Strategist", "Hunter", "Convoy"],
  ["Convoy", "Tactician", "Planner", "Strategist", "Hunter"],
  ["Hunter", "Convoy", "Tactician", "Planner", "Strategist"],
  ["Strategist", "Hunter", "Convoy", "Tactician", "Planner"],
  ["Planner", "Strategist", "Hunter", "Convoy", "Tactician"],
];

function seatCell(name) {
  return '<td><span class="seat" style="--brain:' + BRAIN_COLOURS[name] + '">' +
    '<img src="img/face-' + brainKey(name) + '.webp" alt="">' + name + "</span></td>";
}

function drawRotation() {
  const header = "<thead><tr><th>Vault</th>" + MAP_1_GAMES.map((_, game) => "<th>Game " + (game + 1) + "</th>").join("") + "</tr></thead>";
  const rows = MAP_1_GAMES[0].map((_, seat) =>
    '<tr><th scope="row">Vault ' + (seat + 1) + "</th>" + MAP_1_GAMES.map((game) => seatCell(game[seat])).join("") + "</tr>");
  document.getElementById("rotation").innerHTML = header + "<tbody>" + rows.join("") + "</tbody>";
}

drawRotation();
