const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const FULL_TRACK_TAPS = 120; // taps needed to drive the whole track
const SKINS = {
  "rookie-red": { name: "Rookie Red", paint: "#e5383b", stripe: "#fff" },
  "neon-green": { name: "Neon Green", paint: "#3ddc2e", stripe: "#16181d" },
  "midnight-blue": { name: "Midnight Blue", paint: "#3b53cf", stripe: "#cdd6ff" },
  "solid-gold": { name: "Solid Gold", paint: "#e3ad1c", stripe: "#fff4c7" },
};
const MESSAGES = {
  database_unavailable: "The game database is down. Try again in a moment.",
  cheat_suspected: "Score rejected: nobody taps that fast.",
  round_closed: "Your score arrived too late, so this race counts as a forfeit.",
  wrong_login: "Wrong username or password.",
  username_taken: "That username is taken. Log in instead, or pick another.",
  invalid_password: "Passwords need 8 to 128 characters.",
  login_required: "Your session ended. Log in again.",
  invalid_image: "That file isn't a photo we can read. Use a JPEG, PNG or WebP.",
  image_too_large: "That photo is too big. Use one under 25 megapixels.",
  request_entity_too_large: "That file is too big.",
  not_enough_coins: "You don't have enough coins for that skin yet.",
  already_owned: "You already own that skin.",
  storage_unavailable: "Photo storage is down. Try again in a moment.",
  invalid_player: "Usernames can use letters, numbers, - and _ (20 at most).",
  invalid_envelope: "The encrypted login could not be read. Reload the page and try again.",
  pqc_required: "Log in using the form on the page.",
};

// sessionStorage is per tab, so two tabs can be logged in as two different players.
let session = sessionStorage.getItem("session") || "";
let player = "";
let taps = 0;

class ApiError extends Error {
  constructor(status, code) {
    super(MESSAGES[code] || "Can't reach the game server. Try again in a moment.");
    this.status = status;
  }
}

// data is sent as JSON, or as a file upload when it is FormData.
async function api(path, data, method = data ? "POST" : "GET") {
  const isForm = data instanceof FormData;
  const headers = {};
  if (session) headers.Authorization = `Bearer ${session}`;
  if (data && !isForm) headers["Content-Type"] = "application/json";
  let res, json;
  try {
    res = await fetch(path, { method, headers, body: isForm ? data : data && JSON.stringify(data) });
    if (res.status === 413) throw new ApiError(413, "request_entity_too_large");
    json = res.status === 204 ? null : await res.json();
  } catch (err) {
    throw err instanceof ApiError ? err : new ApiError(0);
  }
  if (!res.ok) {
    if (json.error === "login_required") showLogin();
    throw new ApiError(res.status, json.error);
  }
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

function setStatus(text, isResult = false) {
  $("status").textContent = text;
  $("status").classList.toggle("result", isResult);
}

function drive(slot, count, fullTrack = FULL_TRACK_TAPS) {
  $(`run-${slot}`).style.transform = `translateX(${Math.min(count / fullTrack, 1) * 100}%)`;
  $(`score-${slot}`).textContent = count || "";
}

// One more red light per second of countdown, then all green.
function setLights(secondsLeft) {
  $("lights").classList.toggle("go", secondsLeft === 0);
  [...$("lights").children].forEach((light, i) => light.classList.toggle("red", i <= 3 - secondsLeft));
}

const span = (className, text = "") => Object.assign(document.createElement("span"), { className, textContent: text });

// A round picture, or the first letter of the name when there is none.
function avatar(name, url) {
  const el = span("avatar", url ? "" : name[0]);
  if (url) el.append(Object.assign(document.createElement("img"), { src: url, alt: "" }));
  else el.setAttribute("aria-hidden", "true");
  return el;
}

async function refreshBoard() {
  try {
    const { leaderboard } = await api("/leaderboard");
    $("leaderboard").replaceChildren(...leaderboard.map((row) => {
      const li = document.createElement("li");
      li.classList.toggle("me", row.player === player);
      li.append(span("rank", row.rank), avatar(row.player, row.avatar), span("who", row.player),
        span("", row.score.toLocaleString()));
      return li;
    }));
    $("board-note").textContent = leaderboard.length ? "" : "No scores yet. Win the first race.";
  } catch (err) {
    $("board-note").textContent = err.message;
  }
}

function paint(car, skin) {
  const { paint: body, stripe } = SKINS[skin] || SKINS["rookie-red"];
  car.style.setProperty("--paint", body);
  car.style.setProperty("--stripe", stripe);
}

function showProfile(user) {
  player = user.id;
  $("me").textContent = player;
  $("avatar").replaceChildren(avatar(player, user.avatar));
  $("garage").textContent = `${user.coins.toLocaleString()} coins`;
  $("tagline").hidden = $("login").hidden = true;
  $("profile").hidden = $("find").hidden = false;
  showShop(user);
}

function showLogin() {
  session = player = "";
  sessionStorage.removeItem("session");
  $("tagline").hidden = $("login").hidden = false;
  $("profile").hidden = $("find").hidden = $("shop").hidden = true;
}

let catalog; // prices come from the server and never change while the page is open

async function showShop(user) {
  try {
    catalog ??= (await api("/skins")).skins;
  } catch {
    return; // the next profile refresh tries again
  }
  if (player !== user.id) return; // logged out meanwhile
  $("skins").replaceChildren(...catalog.map(({ id, price }) => {
    const li = document.createElement("li");
    const car = $("car-p1").cloneNode(true);
    car.removeAttribute("id");
    paint(car, id);
    const button = Object.assign(document.createElement("button"), { type: "button", className: "small" });
    button.dataset.skin = id;
    const missing = price - user.coins;
    if (user.skin === id) {
      li.className = "used";
      button.textContent = "In use";
      button.disabled = true;
    } else if (user.skins.includes(id)) {
      button.textContent = "Use";
      button.classList.add("quiet");
      button.dataset.owned = "";
    } else {
      button.textContent = missing > 0 ? `${missing.toLocaleString()} more coins` : `Buy for ${price.toLocaleString()}`;
      button.disabled = missing > 0;
    }
    button.setAttribute("aria-label", `${SKINS[id].name}: ${button.textContent}`);
    li.append(car, span("", SKINS[id].name), button);
    return li;
  }));
  $("shop").hidden = false;
}

function showPlayers(match) {
  for (const slot of ["p1", "p2"]) {
    const name = match.players[slot];
    $(`name-${slot}`).textContent = name || "Waiting…";
    $(`avatar-${slot}`).replaceChildren(...(name ? [avatar(name, match.avatars[slot])] : []));
    paint($(`car-${slot}`), match.skins[slot]);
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
  $("find").hidden = true;
  $("tap").hidden = false;
  $("lights").classList.add("on");
  for (let now; (now = performance.now()) < endsAt; await sleep(50)) {
    if (now < startsAt) {
      const seconds = Math.ceil((startsAt - now) / 1000);
      $("taps").textContent = seconds;
      $("clock").textContent = "Get ready";
      setLights(seconds);
      continue;
    }
    if ($("tap").disabled) {
      $("tap").disabled = false;
      $("taps").textContent = taps;
      setLights(0);
      setTimeout(() => $("lights").classList.remove("on"), 500);
      $("timebar").animate([{ transform: `scaleX(${(endsAt - now) / match.round_ms})` }, { transform: "scaleX(0)" }],
        { duration: endsAt - now });
    }
    $("clock").textContent = `${((endsAt - now) / 1000).toFixed(1)}s left`;
    drive(me.slot, taps);
  }
  $("tap").disabled = true;
  $("tap").classList.remove("pressed");
  $("clock").textContent = "Time!";
}

async function race() {
  taps = 0;
  $("taps").textContent = 0;
  document.body.classList.remove("settled");
  for (const slot of ["p1", "p2"]) {
    drive(slot, 0);
    $(`lane-${slot}`).classList.remove("won");
  }

  let match = await api("/match", {});
  const { id, slot, token } = match;
  showPlayers(match);
  if (match.status === "waiting") {
    setStatus("Waiting for an opponent. Or log in as another player in a second tab.");
    match = await poll(id, (m) => m.status !== "waiting");
    if (match.status === "expired") {
      setStatus("This lobby closed. Find a new race.");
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
  // Very fast players both reach the end, so rescale to show who was ahead.
  const fullTrack = Math.max(FULL_TRACK_TAPS, match.scores.p1, match.scores.p2);
  for (const s of ["p1", "p2"]) {
    drive(s, match.scores[s], fullTrack);
    $(`score-${s}`).textContent = match.scores[s];
    $(`lane-${s}`).classList.toggle("won", match.winner === s);
  }
  const result = match.winner === "draw" ? "It's a draw."
    : match.winner === slot ? "You win! +50 coins." : `${match.players[match.winner]} wins.`;
  setStatus(problem && match.scores[slot] !== taps ? `${result} ${problem}` : result, true);
  await sleep(900); // someone still mashing must not hit "Race again" by accident
}

$("find").addEventListener("click", async () => {
  $("find").disabled = $("change-photo").disabled = $("logout").disabled = $("shop").inert = true;
  $("find").textContent = "Waiting…";
  try {
    await race();
  } catch (err) {
    setStatus(err.message);
  }
  $("tap").hidden = $("tap").disabled = true;
  $("lights").classList.remove("on");
  $("find").disabled = $("change-photo").disabled = $("logout").disabled = $("shop").inert = false;
  $("find").textContent = "Race again";
  refreshBoard();
  if (!session) return;
  $("find").hidden = false;
  api("/me").then(showProfile, () => {});
});

const toBase64 = (bytes) => {
  let s = "";
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s);
};
const fromBase64 = (text) => Uint8Array.from(atob(text), (c) => c.charCodeAt(0));

// Lock the credentials with the server's ML-KEM public key before they leave the page.
async function lockedCredentials(username, password) {
  if (!window.MLKEM768 || !crypto.subtle) throw new Error("This browser cannot encrypt the login form.");
  const { public_key } = await api("/auth/pqc-key");
  const { cipherText, sharedSecret } = window.MLKEM768.encapsulate(fromBase64(public_key));
  const material = await crypto.subtle.importKey("raw", sharedSecret, "HKDF", false, ["deriveKey"]);
  const key = await crypto.subtle.deriveKey(
    { name: "HKDF", hash: "SHA-256", salt: new Uint8Array(0), info: new TextEncoder().encode("tap-race login v1") },
    material, { name: "AES-GCM", length: 256 }, false, ["encrypt"]);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const payload = new TextEncoder().encode(JSON.stringify({ username, password }));
  const data = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, payload));
  return { pqc: { alg: "ML-KEM-768 + AES-256-GCM", ct: toBase64(cipherText), iv: toBase64(iv), data: toBase64(data) } };
}

$("login").addEventListener("submit", async (event) => {
  event.preventDefault();
  const buttons = $("login").querySelectorAll("button");
  const action = event.submitter?.value || "login";
  buttons.forEach((button) => { button.disabled = true; });
  try {
    const { token, user } = await api(`/auth/${action}`,
      await lockedCredentials($("username").value, $("password").value));
    session = token;
    sessionStorage.setItem("session", token);
    $("password").value = "";
    showProfile(user);
    $("find").textContent = "Find a race";
    setStatus(action === "register" ? "Account created. Add a photo, or go straight to a race." : "Ready when you are.");
    refreshBoard();
  } catch (err) {
    setStatus(err.message);
  }
  buttons.forEach((button) => { button.disabled = false; });
});

$("logout").addEventListener("click", () => {
  api("/auth/logout", {}).catch(() => {}); // the token is forgotten here either way
  showLogin();
  setStatus("Logged out.");
  refreshBoard();
});

$("change-photo").addEventListener("click", () => $("photo").click());
$("photo").addEventListener("change", async () => {
  const file = $("photo").files[0];
  if (!file) return;
  const form = new FormData();
  form.append("file", file);
  $("photo").value = ""; // so picking the same file again still fires "change"
  $("change-photo").disabled = $("find").disabled = true;
  $("change-photo").textContent = "Uploading…";
  try {
    showProfile(await api("/me/avatar", form, "PUT"));
    setStatus("Photo updated.");
    refreshBoard();
  } catch (err) {
    setStatus(err.message);
  }
  $("change-photo").textContent = "Change photo";
  $("change-photo").disabled = $("find").disabled = false;
});

function tap() {
  if ($("tap").disabled) return;
  $("taps").textContent = ++taps;
}
$("tap").addEventListener("pointerdown", (event) => {
  if (event.button !== 0) return;
  $("tap").classList.add("pressed");
  tap();
});
for (const type of ["pointerup", "pointercancel", "pointerleave"]) {
  $("tap").addEventListener(type, () => $("tap").classList.remove("pressed"));
}
// On the whole page, so Space counts wherever the focus is and never scrolls mid-race.
document.addEventListener("keydown", (event) => {
  if ($("tap").hidden || (event.code !== "Space" && event.code !== "Enter")) return;
  event.preventDefault();
  if (!event.repeat) tap(); // holding the key is not tapping
});

$("skins").addEventListener("click", async (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  const { skin, owned } = button.dataset;
  button.disabled = true;
  try {
    showProfile(owned === undefined ? await api("/me/skins", { skin }) : await api("/me/skin", { skin }, "PUT"));
    setStatus(`${SKINS[skin].name} is on your car for the next race.`);
  } catch (err) {
    setStatus(err.message);
    button.disabled = false;
  }
});

if (session) {
  api("/me").then((user) => {
    showProfile(user);
    setStatus("Ready when you are.");
  }, (err) => setStatus(err.message));
}
refreshBoard();
setInterval(refreshBoard, 10000);
