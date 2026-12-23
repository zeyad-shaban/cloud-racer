const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const FULL_TRACK_TAPS = 120; // taps needed to drive the whole track
const MESSAGES = {
  database_unavailable: "The game database is down. Try again in a moment.",
  cheat_suspected: "Score rejected: nobody taps that fast.",
  round_closed: "Your score arrived too late, so this race counts as a forfeit.",
  invalid_player: "Names can use letters, numbers, - and _ (20 at most).",
};

let player = "";
let taps = 0;

class ApiError extends Error {
  constructor(status, code) {
    super(MESSAGES[code] || "Can't reach the game server. Try again in a moment.");
    this.status = status;
  }
}

async function api(path, data) {
  let res, json;
  try {
    res = await fetch(path, data && {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    json = await res.json();
  } catch {
    throw new ApiError(0);
  }
  if (!res.ok) throw new ApiError(res.status, json.error);
  return json;
}

// Retry network and 5xx failures for a few seconds: a blip must not cost anyone the race.
async function retrying(call) {
  for (let attempt = 1; ; attempt++) {
    try {
      return await call();
    } catch (err) {
      if (attempt === 5 || (err.status > 0 && err.status < 500)) throw err;
      await sleep(700);
    }
  }
}

const setStatus = (text) => { $("status").textContent = text; };
const drive = (slot, count) => $(`car-${slot}`).style.setProperty("--go", Math.min(count / FULL_TRACK_TAPS, 1));

async function refreshBoard() {
  try {
    const { leaderboard } = await api("/leaderboard");
    $("leaderboard").replaceChildren(...leaderboard.map((row) => {
      const li = document.createElement("li");
      li.classList.toggle("me", row.player === player);
      for (const text of [row.rank, row.player, row.score.toLocaleString()]) {
        li.append(Object.assign(document.createElement("span"), { textContent: text }));
      }
      return li;
    }));
    $("board-note").textContent = leaderboard.length ? "" : "No scores yet. Win the first race.";
  } catch (err) {
    $("board-note").textContent = err.message;
  }
}

async function refreshGarage() {
  try {
    const { coins, skins } = await api(`/players/${player}`);
    $("garage").textContent = `${player}: ${coins} coins, skins: ${skins.join(", ")}`;
  } catch { /* new players have no garage yet */ }
}

function showPlayers(match) {
  for (const slot of ["p1", "p2"]) {
    $(`name-${slot}`).textContent = match.players[slot] || "Waiting…";
  }
}

async function poll(id, until) {
  for (;;) {
    const match = await retrying(() => api(`/match/${id}`));
    if (until(match)) return match;
    await sleep(700);
  }
}

// Share our tap count and move the opponent's car while the round is running.
async function shareProgress({ id, slot, token }, startsAt, endsAt) {
  const rival = slot === "p1" ? "p2" : "p1";
  await sleep(startsAt - performance.now() + 100);
  while (performance.now() < endsAt) {
    try {
      const { progress } = await api(`/match/${id}/progress`, { token, taps });
      if (performance.now() < endsAt) drive(rival, progress[rival] || 0);
    } catch { /* cosmetic only: the final score is submitted separately */ }
    await sleep(250);
  }
}

// Count down against local time; the server only sends "starts/ends in N ms".
async function runRound(match, me) {
  const received = performance.now();
  const startsAt = received + match.starts_in_ms;
  const endsAt = received + match.ends_in_ms;
  shareProgress(me, startsAt, endsAt);
  setStatus("Opponent found. Tap the button or press Space as fast as you can.");
  $("join").hidden = true;
  $("tap").hidden = false;
  for (let now; (now = performance.now()) < endsAt; await sleep(50)) {
    if (now < startsAt) {
      $("clock").textContent = `Starts in ${Math.ceil((startsAt - now) / 1000)}`;
      continue;
    }
    if ($("tap").disabled) {
      $("tap").disabled = false;
      $("tap").focus();
    }
    $("clock").textContent = `${((endsAt - now) / 1000).toFixed(1)}s left`;
    drive(me.slot, taps);
  }
  $("tap").disabled = true;
  $("clock").textContent = "Time!";
}

async function race() {
  taps = 0;
  $("taps").textContent = 0;
  document.body.classList.remove("settled");
  for (const slot of ["p1", "p2"]) {
    drive(slot, 0);
    $(`score-${slot}`).textContent = "";
  }

  let match = await api("/match", { player });
  const { id, slot, token } = match;
  showPlayers(match);
  if (match.status === "waiting") {
    setStatus("Waiting for an opponent. Open this page in a second tab to race yourself.");
    match = await poll(id, (m) => m.status !== "waiting");
    if (match.status === "expired") {
      setStatus("The lobby timed out. Find a new race.");
      return;
    }
    showPlayers(match);
  }

  await runRound(match, { id, slot, token });
  setStatus("Waiting for the other driver's score…");
  let problem = "";
  try {
    await retrying(() => api(`/match/${id}/submit`, { token, taps }));
  } catch (err) {
    // 409 can also mean a retry whose first attempt got through; the result decides.
    problem = err.message;
  }
  match = await poll(id, (m) => m.status === "finished");

  document.body.classList.add("settled");
  for (const s of ["p1", "p2"]) {
    drive(s, match.scores[s]);
    $(`score-${s}`).textContent = `${match.scores[s]} taps`;
  }
  const result = match.winner === "draw" ? "It's a draw."
    : match.winner === slot ? "You win! +50 coins." : `${match.players[match.winner]} wins.`;
  setStatus(problem && match.scores[slot] !== taps ? `${result} ${problem}` : result);
}

$("join").addEventListener("submit", async (event) => {
  event.preventDefault();
  player = $("player").value;
  sessionStorage.setItem("player", player); // per tab, so two tabs are two drivers
  $("find").disabled = $("player").disabled = true;
  try {
    await race();
  } catch (err) {
    setStatus(err.message);
  }
  $("tap").hidden = $("tap").disabled = true;
  $("join").hidden = false;
  $("find").disabled = $("player").disabled = false;
  $("find").textContent = "Race again";
  refreshBoard();
  refreshGarage();
});

function tap() {
  if ($("tap").disabled) return;
  $("taps").textContent = ++taps;
}
$("tap").addEventListener("pointerdown", tap);
$("tap").addEventListener("keydown", (event) => {
  if (event.code !== "Space" && event.code !== "Enter") return;
  event.preventDefault();
  if (!event.repeat) tap(); // holding the key is not tapping
});

$("player").value = sessionStorage.getItem("player") || `racer-${Math.floor(Math.random() * 9000) + 1000}`;
refreshBoard();
setInterval(refreshBoard, 10000);
