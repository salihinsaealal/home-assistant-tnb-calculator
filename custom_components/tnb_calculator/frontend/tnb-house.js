// The house on the home card: which pictures it is made of, and the light that runs through its cables.
// The pictures come from art/house/. Without them tnb-scene.js draws a flat house, with the same cables on it.

export const VERSION = "5.2.1"; // Checked by tnb-cards.js.

// ---- the pictures ----

const LIGHTS = ["day", "dusk", "night", "grey"]; // From the lowest layer to the highest.
const WIDTH = 1600, HEIGHT = 1152;
/** Where the part of a picture lies that a variant changes: x, y, width and height in its pixels. */
export const BOXES = {
  nosolar: [272, 102, 622, 344],
  raya: [118, 364, 1246, 736],
  cny: [114, 576, 1212, 392],
  dee: [114, 300, 1318, 804],
  mer: [162, 364, 528, 500],
  xmas: [216, 300, 1216, 784],
};
/** The cables, and what the labels point at, as shares of the picture's width and height. */
export const PATHS = {
  solar: [[0.29143, 0.20401], [0.49398, 0.25484], [0.42051, 0.38222], [0.42439, 0.39504], [0.42623, 0.57937], [0.38278, 0.56432], [0.39791, 0.55087], [0.39859, 0.59996]],
  home: [[0.38999, 0.6239], [0.37793, 0.61914], [0.32167, 0.5986], [0.27969, 0.58285]],
  grid: [[0.39957, 0.65202], [0.40054, 0.72279], [0.33619, 0.7962], [0.60542, 0.89657], [0.61304, 0.88546], [0.61403, 0.82352]],
  cable: [[0.619, 0.75509], [0.63136, 0.72346], [0.64409, 0.68966], [0.65673, 0.65264], [0.66935, 0.61104], [0.68199, 0.56395], [0.69469, 0.51103], [0.70747, 0.4525], [0.72033, 0.38917], [0.73326, 0.32234], [0.74622, 0.25371], [0.80296, 0.26556], [0.85921, 0.27373], [0.91521, 0.27554], [0.97118, 0.26968]],
  a_solar: [[0.35227, 0.16482]],
  a_home: [[0.26583, 0.54657]],
  a_grid: [[0.61495, 0.78128]],
  a_meter: [[0.61495, 0.78128]],
  a_inv: [[0.39895, 0.62623]],
  a_pole: [[0.78204, 0.27329]],
};
const OVERCAST = { cloudy: 0.67, rain: 1, storm: 1 };

const within = (value, low, high) => Math.min(high, Math.max(low, value));
const ramp = (value, from, to) => within((value - from) / (to - from), 0, 1);

/** How far the night, the dusk and the clouds have come, from 0 to 1. `hour` is from sceneHour(). */
function sky({ hour: time, weather }) {
  const hour = time % 24, dawn = ramp(hour, 5.9, 6.8), dark = ramp(hour, 19.3, 20.3);
  const night = 1 - dawn + dark;
  const dusk = Math.min(dawn, 1 - ramp(hour, 7.1, 8.6)) + Math.min(ramp(hour, 16.8, 18.6), 1 - dark);
  return { night, dusk, grey: (OVERCAST[weather] ?? 0) * (1 - night) * (1 - dusk * 0.45) };
}

/** The opacity of each light's picture, in layers. What is covered completely is 0 and need not be loaded. */
export function lights(when) {
  const { night, dusk, grey } = sky(when);
  // While the night fades, there is only the dusk behind it.
  const all = { day: 1, dusk: night > 0 ? 1 : dusk, night, grey };
  const top = LIGHTS.map((light) => all[light]).lastIndexOf(1);
  for (const light of LIGHTS.slice(0, top)) all[light] = 0;
  return all;
}

/** Whether words on the sky must be white. */
export function darkSky(when) {
  const { night, dusk, grey } = sky(when);
  if (when.weather === "haze") return night > 0.45; // It covers the colours of the evening.
  return night > 0.35 || (dusk > 0.55 && grey < 0.5);
}

const variants = ({ solar, decoration }) => [!solar && "nosolar", decoration].filter((name) => Object.hasOwn(BOXES, name));
const fileOf = (light, variant) => `house-${light}${variant ? `-${variant}` : ""}.webp`;

/** The pictures that are needed now, the light that covers most first. */
export function files(view) {
  const all = lights(view), seen = {};
  let left = 1;
  for (const light of [...LIGHTS].reverse()) {
    seen[light] = left * all[light];
    left -= seen[light];
  }
  return LIGHTS.filter((light) => all[light] > 0).sort((a, b) => seen[b] - seen[a])
    .flatMap((light) => ["", ...variants(view)].map((variant) => fileOf(light, variant)));
}

// ---- where things are ----

const UNITS = { house: [1000, 720], flat: [1200, 540] }; // The size of each drawing in units. Lanes and labels use them.
const NARROW = 760, NO_LABELS = 340, FLAT_POLE = 540; // In px.
/** What each label points at and where its line ends, in units: on a wide card, and on a narrow one. */
const LABELS = {
  house: [
    ["solar", "a_solar", [352, 4, "right"], [352, -40, "right"]],
    ["home", "a_home", [266, 592, "left"], [266, 592, "left"]],
    ["grid", "a_pole", [782, 112, "right"], [782, 96, "left"]],
  ],
  flat: [
    ["solar", [470, 176], [470, 104, "right"], [470, 104, "right"]],
    ["home", [430, 400], [430, 482, "right"], [430, 482, "right"]],
    ["grid", [800, 402], [800, 482, "left"], [800, 482, "left"]],
  ],
};

/**
 * Where the NEM credit starts and where its last line ends, in units: at the top of the pole. Where the flat
 * drawing shows its pole, it is on the left of it, because a white cloud is on the right.
 */
const CREDIT = { house: { wide: [782, 109], small: [782, 93] }, flat: { wide: [915, 172, "left"], small: [930, 168] } };

/** The place of the drawing, the labels, the NEM credit and the tag beside the meter, in px of the card's picture. */
export function layout(width, height, flat) {
  const kind = flat ? "flat" : "house", [w, h] = UNITS[kind], narrow = width < NARROW;
  let scale, x, y;
  if (flat) { // As the drawing's own preserveAspectRatio: it covers everything.
    scale = Math.max(width / w, height / h);
    [x, y] = [(width - w * scale) / 2, (height - h * scale) / 2];
  } else if (narrow) {
    scale = Math.min(width * 1.2 / w, (height - 96) / h);
    [x, y] = [(width - w * scale) / 2, height - h * scale - 10];
  } else {
    scale = Math.min(height * 1.03 / h, width * 0.9 / w);
    [x, y] = [width * 0.55 - w * scale / 2, (height - h * scale) / 2 + 4];
  }
  const at = ([a, b]) => [within(x + a * scale, 0, width), within(y + b * scale, 0, height)];
  const credit = (place) => ({ x: at(place)[0], bottom: at(place)[1], side: place[2] });
  const spot = (place) => (typeof place === "string" ? [PATHS[place][0][0] * w, PATHS[place][0][1] * h] : place);
  return {
    scale, box: { x, y, width: w * scale, height: h * scale },
    labels: width < NO_LABELS ? null : LABELS[kind].map(([name, from, wide, small]) => {
      const to = narrow ? small : wide;
      return { name, from: at(spot(from)), to: at(to), side: to[2] };
    }),
    credit: width < NO_LABELS ? null : credit(CREDIT[kind][width < (flat ? FLAT_POLE : NARROW) ? "small" : "wide"]),
    tag: at(flat ? [828, 372] : [spot("a_meter")[0] + 28, spot("a_meter")[1]]),
  };
}

const FLAT = {
  solar: [[470, 188], [588, 188], [588, 362]],
  home: [[570, 376], [562, 376], [562, 343], [438, 343], [438, 358]],
  grid: [[580, 402], [580, 458], [800, 458], [800, 400]],
  cable: [[800, 346], [812, 318], [830, 292], [852, 268], [874, 244], [892, 222], [905, 202], [950, 214], [1000, 221], [1060, 224], [1120, 221], [1200, 210]],
};

/** A line with round corners. */
function rounded(corners, radius) {
  const points = [corners[0]];
  for (let i = 1; i < corners.length - 1; i++) {
    const [a, b, c] = corners.slice(i - 1, i + 2);
    const before = Math.hypot(b[0] - a[0], b[1] - a[1]), after = Math.hypot(c[0] - b[0], c[1] - b[1]);
    const r = Math.min(radius, before / 2, after / 2);
    const from = b.map((v, k) => v + (a[k] - v) * r / before), to = b.map((v, k) => v + (c[k] - v) * r / after);
    for (let step = 0; step <= 5; step++) {
      const t = step / 5, u = 1 - t;
      points.push(b.map((v, k) => u * u * from[k] + 2 * u * t * v + t * t * to[k]));
    }
  }
  return [...points, corners.at(-1)];
}

/** The cables of a drawing, in its units: from the panels, to the home, to the meter, and to the pole and away. */
export function lanes(flat) {
  const [w, h] = UNITS.house;
  return Object.fromEntries(["solar", "home", "grid", "cable"].map((name) => {
    const corners = flat ? FLAT[name] : PATHS[name].map(([x, y]) => [x * w, y * h]);
    const points = name === "cable" ? corners : rounded(corners, flat ? 20 : 9), ends = [0];
    for (let i = 1; i < points.length; i++) ends.push(ends[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]));
    return [name, { points, ends, length: ends.at(-1) }];
  }));
}

// ---- the pulses ----

const LONGEST = 70; // The tail of a pulse, in units.
const tailOf = (power) => within(34 + power / 70, 34, LONGEST);
const gapOf = (power) => within(190 - power / 36, 105, 190);
const speedOf = (power) => 30 + 132 * Math.sqrt(within(power / 4000, 0, 1)); // Units in a second.

/**
 * A cable's pulses `dt` seconds later. Each keeps its own place, so another power changes how fast they go and how
 * close they follow each other, and never makes them jump. `cable` is from cables(), and null is a dark one.
 */
export function step(state, cable, length, dt) {
  if (!cable) return null;
  if (state?.back !== cable.back) { // It starts, or turns around.
    const gap = gapOf(cable.power), pulses = [];
    for (let head = Math.ceil(length / gap) * gap - gap / 2; head > 0; head -= gap) pulses.push({ head, id: pulses.length });
    state = { power: cable.power, back: cable.back, pulses };
  }
  const power = state.power + (cable.power - state.power) * (1 - Math.exp(-dt / 0.4));
  // On a short cable the next pulse comes at the latest when the last one has left.
  const gone = length + LONGEST, gap = Math.min(gapOf(power), gone);
  const pulses = state.pulses.map(({ head, id }) => ({ head: head + speedOf(power) * dt, id })), last = pulses.at(-1);
  if (last.head >= gap) pulses.push({ head: Math.min(last.head - gap, speedOf(power) * dt), id: last.id + 1 });
  return { power, back: cable.back, pulses: pulses.filter(({ head }) => head < gone) };
}

/** Where the arrows of a cable stand when nothing moves. */
export function arrows({ points, ends, length }, back) {
  const count = Math.max(1, Math.round(length / 170));
  return Array.from({ length: count }, (_, i) => {
    const at = length * (i + 0.5) / count, next = Math.max(1, ends.findIndex((end) => end >= at));
    const [a, b] = [points[next - 1], points[next]], share = (at - ends[next - 1]) / (ends[next] - ends[next - 1]);
    return {
      x: a[0] + (b[0] - a[0]) * share, y: a[1] + (b[1] - a[1]) * share,
      angle: Math.atan2(b[1] - a[1], b[0] - a[0]) + (back ? Math.PI : 0),
    };
  });
}

// ---- New Year ----

/** A number from 0 to 1 that belongs to `i` and `seed`, and looks like chance. */
const chance = (i, seed) => { const v = Math.sin((i + 1) * seed) * 43758.5; return v - Math.floor(v); };
const PARTY = ["#ffc02e", "#4b9bff", "#ff7442", "#4fd0a5", "#c58bff"]; // No red: that is for what is wrong.
const LAUNCHERS = 3, ROUND = 4.8, LIFE = 3.6, RISE = 0.24; // Seconds, and the part of its life in which it rises.
const RAYS = 22, BITS = 54;
const STILL = 2.4; // The moment that is shown when nothing may move: three fireworks, one of them wide open.

/**
 * The fireworks in the sky `time` seconds after the start. `x` and `y` are shares of the picture, right of the card's
 * words. `size` is how far one is open, 0 while it rises, and `light` how bright it is.
 */
export function fireworks(time) {
  const all = [];
  for (let k = 0; k < LAUNCHERS; k++) {
    const since = time + ROUND * (1 - k / LAUNCHERS), turn = Math.floor(since / ROUND), age = (since - turn * ROUND) / LIFE;
    if (age >= 1) continue;
    const id = turn * LAUNCHERS + k, up = Math.min(1, age / RISE), open = Math.max(0, (age - RISE) / (1 - RISE));
    all.push({
      id, colour: PARTY[id % PARTY.length],
      x: 0.6 + 0.35 * (Math.floor(chance(id, 12.99) * 5) + 0.5) / 5,
      y: 0.24 + chance(id, 78.23) * 0.2 + 0.4 * (1 - up) ** 2,
      size: 1 - (1 - open) ** 3, light: open ? (1 - open) ** 0.8 : 0.7,
    });
  }
  return all;
}

/** The confetti by day: where each piece is, as shares of the picture, and how it is turned. */
export const confetti = (time) => Array.from({ length: BITS }, (_, i) => {
  const speed = 0.035 + chance(i, 37.72) * 0.03;
  return {
    x: (i + 0.5) / BITS + 0.012 * Math.sin(time * (0.6 + chance(i, 4.13)) + i), y: (chance(i, 78.23) + time * speed) % 1,
    size: 0.7 + chance(i, 12.99) * 0.6, turn: time * (0.5 + chance(i, 9.17)) + i, colour: PARTY[i % PARTY.length],
  };
});

// ---- on the page ----

const NAMES = ["solar", "home", "grid"];
const layers = (kind, more = "") => LIGHTS.map((light) => `<div class="${kind} ${light}" data-${kind}="${light}">${more}</div>`).join("");

/** All that is over and in the picture. The words of the card go on top of it. */
export const HOUSE_MARKUP = `<div class="skies" aria-hidden="true">${layers("sky")}<div class="sky haze" data-h="haze"></div>
  <div class="clouds" data-h="clouds"><i></i><i></i><i></i><i></i></div><canvas data-h="sparks" hidden></canvas></div>
  <div class="box" data-h="box" role="img"><div class="ground"></div>${layers("light")}</div>
  <div class="mist" data-h="mist" hidden></div><div class="flash" data-h="flash" hidden></div>
  <div class="flat" data-h="flat" hidden></div>
  <svg class="leads" aria-hidden="true">${NAMES.map((name) => `<g data-lead="${name}" hidden><path/><circle r="3.4"/></g>`).join("")}</svg>
  <canvas data-h="cables" aria-hidden="true"></canvas>
  ${NAMES.map((name) => `<div class="tag" data-tag="${name}" hidden><b><span></span><small></small></b><span></span></div>`).join("")}
  <div class="credit" data-h="credit" hidden></div>
  <div class="afa" data-h="afa" hidden></div>`;
/** Where the NEM credit is said on a card without labels. It goes below `.house`. */
export const UNDER_MARKUP = `<p class="sub" data-h="under" hidden></p>`;

export const HOUSE_CSS = `
  .house { color: #1a1e21; }
  .house.white { color: #fff; }
  .house > .skies, .house > .flat, .house canvas, .house > .leads, .house > .mist, .house > .flash { position: absolute; inset: 0; width: 100%; height: 100%; }
  .house > canvas, .house > .leads, .house > .tag, .house > .credit, .house > .afa { pointer-events: none; }
  .sky { position: absolute; inset: 0; opacity: 0; }
  .sky.day { background: linear-gradient(#cbd9e3, #eef0ed 72%); }
  .sky.dusk { background: linear-gradient(#3a3c55, #6d5a66 70%, #7a6261); }
  .sky.night { background: linear-gradient(#0d1118, #1b222d); }
  .sky.grey { background: linear-gradient(#a5afb6, #cdd1d1); }
  .sky.haze { background: linear-gradient(#cdbfa4, #e4dccb); transition: opacity .8s; }
  .mist { background: linear-gradient(#cdbfa400, #cdbfa466 60%, #cdbfa433); }
  .clouds { position: absolute; inset: 0; opacity: 0; transition: opacity .8s; }
  .clouds i {
    position: absolute; left: 0; top: -4%; width: 46%; height: 30%; border-radius: 50%;
    background: radial-gradient(closest-side, #fffc, #fff0); animation: cloud 70s ease-in-out infinite alternate;
  }
  .clouds i:nth-child(2) { left: 46%; top: -10%; width: 58%; animation-duration: 95s; }
  .clouds i:nth-child(3) { left: 22%; top: 8%; width: 34%; opacity: .7; animation-duration: 55s; }
  .clouds i:nth-child(4) { left: 70%; top: 9%; width: 38%; opacity: .6; animation-duration: 80s; }
  .box { position: absolute; }
  .ground { position: absolute; left: 8%; right: 6%; top: 58%; height: 42%; background: radial-gradient(closest-side, #000a, #0000); opacity: .34; }
  .light { position: absolute; inset: 0; opacity: 0; }
  .light img { position: absolute; display: block; }
  .flash { background: #eef4ff; opacity: 0; animation: flash 6s linear infinite; }
  .leads path { stroke: currentColor; opacity: .55; }
  .leads circle { fill: currentColor; }
  .tag { position: absolute; left: 0; top: 0; line-height: 1.15; font-size: 14px; font-weight: 500; white-space: nowrap; }
  .tag b { display: block; font-size: clamp(20px, 2.3cqw, 28px); font-weight: 700; }
  .tag.plain b { font-size: 15px; }
  .tag small { font-size: 14px; }
  .credit { position: absolute; left: 0; top: 0; line-height: 1.15; font-size: 14px; font-weight: 500; text-wrap: balance; }
  .credit.side { text-align: right; }
  .afa {
    position: absolute; left: 0; top: 0; display: flex; align-items: center; gap: 7px; padding: 7px 11px 7px 9px; border-radius: 99px;
    background: #15191d; color: #fff; font-size: 13px; font-weight: 700; line-height: 1; white-space: nowrap;
  }
  .afa::before { content: ""; width: 9px; height: 9px; border-radius: 50%; background: #ffc02e; }
  .afa.near { background: #ffc02e; color: #231800; }
  .afa.near::before { background: #231800; }
  .flat-drawing .tag, .flat-drawing .credit { text-shadow: 0 1px 3px rgba(8,24,46,.9), 0 0 14px rgba(8,24,46,.75); }
  .white.party .tag, .white.party .credit { text-shadow: 0 0 3px #0d1118, 0 0 6px #0d1118, 0 0 12px #0d1118; }
  @keyframes cloud { from { transform: translateX(-9%); } to { transform: translateX(14%); } }
  @keyframes flash { 0%, 91% { opacity: 0; } 92% { opacity: .5; } 94% { opacity: .1; } 95% { opacity: .4; } 98%, 100% { opacity: 0; } }
`;

const LINE = 100; // The longest part of the NEM credit that stays on one line, in px.
const LONG = 270; // On a wide card it takes a second line from here on. The headline can be long too.
const SOLAR = 85; // The widest usual label of the panels, so that the credit does not move with the power.
const PATIENCE = 5000; // How long the place of the house stays empty before the flat drawing comes.
const PAUSES = [1000, 2000, 5000, 10000, 30000]; // After each failed try. The last one goes on.
const FRAME = 31; // ms. On a screen with 60 or 120 pictures a second this gives 30.
const GOLD = "#ffc02e", TNB = { blue: "#4b9bff", orange: "#ff7442", grey: "#dfe6ec" };
const CLOUDS = { partly: 0.7, cloudy: 1, rain: 1, storm: 1, haze: 0.3 };
const DROPS = Array.from({ length: 130 }, (_, i) => {
  const of = (seed) => { const v = Math.sin(i * seed) * 43758.5; return v - Math.floor(v); };
  return { x: of(12.99), y: of(78.23), size: 0.6 + of(37.72) * 0.7 };
});
/** Whether pulse `id` is from the roof, so that `share` of all of them are. */
const isGold = (id, share) => {
  const v = Math.sin((id % 64) * 12.9898) * 43758.5;
  return v - Math.floor(v) < share;
};

/** The place on a lane that is `at` units from its start. */
function pointAt({ points, ends, length }, at) {
  const s = within(at, 0, length);
  let i = 1;
  while (i < ends.length - 1 && ends[i] < s) i++;
  const share = (s - ends[i - 1]) / (ends[i] - ends[i - 1] || 1), [a, b] = [points[i - 1], points[i]];
  return [a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share];
}

/**
 * The house in the element `.house` under `root`, which holds HOUSE_MARKUP. `base` is the address of tnb-cards.js,
 * and `onFlat` hears whether the flat drawing is needed: it is chosen, or there is no picture yet.
 */
export class House {
  #node;
  #under; // For the NEM credit. Null when the page has no place for it.
  #base;
  #onFlat;
  #view = null;
  #running = false;
  #pictures = new Map(); // By file: { img, loaded, tries, timer }.
  #shown = null; // The light on the screen: { all, view }.
  #flat = false;
  #patience = null;
  #sizes = null; // A ResizeObserver.
  #place = null;
  #size = "";
  #lanes = lanes(false);
  #states = {};
  #frame = null;
  #last = 0;
  #rained = 0;
  #partied = 0;

  constructor(root, base, onFlat) {
    this.#node = root.querySelector(".house");
    this.#under = root.querySelector('[data-h="under"]');
    this.#base = base;
    this.#onFlat = onFlat;
  }

  /**
   * Show this. `view` is { hour, weather, solar, decoration, cables, labels, credit, tag, still, flat, title }: `cables` from
   * cables(), `labels` a list of { name, text, more, note } (`more`: small words after the text), `credit` from nemLabel(), `tag` from limitTag(), `still` when nothing may move.
   */
  update(view) {
    this.#view = view;
    this.#part("box").setAttribute("aria-label", view.title);
    for (const name of NAMES) {
      const label = view.labels.find((l) => l.name === name), node = this.#node.querySelector(`[data-tag="${name}"]`);
      if (label) {
        const [text, note] = node.children;
        text.children[0].textContent = label.text;
        text.children[1].textContent = label.more ?? "";
        note.textContent = label.note;
        node.classList.toggle("plain", !/\d/.test(label.text));
      }
    }
    // A line ends only between its parts: "NEM credit", "20 kWh," and "expires 31 Dec".
    if (view.credit) for (const node of [this.#part("credit"), this.#under]) if (node) node.textContent = view.credit.replace(/ (?=credit|kWh|31|Dec)/g, "\u00a0");
    const afa = this.#part("afa");
    if (view.tag) afa.textContent = view.tag.text;
    afa.classList.toggle("near", Boolean(view.tag?.near));
    if (!this.#shown && !view.flat) this.#wait();
    this.#load();
    this.#arrange();
    this.#move();
  }

  /** Before the first picture there is only the sky. */
  #wait() {
    for (const [light, share] of Object.entries(lights(this.#view))) this.#node.querySelector(`[data-sky="${light}"]`).style.setProperty("opacity", share);
    this.#weather();
  }

  /** On the screen, or not. Off it nothing moves and nothing is asked for. */
  run(on) {
    if (on === this.#running) return;
    this.#running = on;
    if (on) {
      if (globalThis.ResizeObserver) {
        this.#sizes = new ResizeObserver(() => { this.#arrange(); this.#move(); });
        this.#sizes.observe(this.#node);
      }
      this.#load();
      this.#arrange();
    } else {
      this.#sizes?.disconnect();
      clearTimeout(this.#patience);
      this.#patience = null;
      for (const [file, picture] of this.#pictures) if (!picture.loaded) this.#drop(file, picture);
    }
    this.#move();
  }

  stop() {
    this.run(false);
  }

  #part(name) {
    return this.#node.querySelector(`[data-h="${name}"]`);
  }

  // ---- pictures ----

  #load() {
    const view = this.#view;
    if (!view || !this.#running) return;
    const wanted = view.flat ? [] : files(view);
    for (const [file, picture] of this.#pictures) if (!picture.loaded && !wanted.includes(file)) this.#drop(file, picture);
    for (const file of wanted) if (!this.#pictures.has(file)) this.#ask(file, { tries: 0 });
    if (view.flat) this.#setFlat(true);
    else if (!this.#shown) this.#patience ??= setTimeout(() => this.#setFlat(!this.#shown || this.#flat), PATIENCE);
    this.#settle();
  }

  #drop(file, picture) {
    clearTimeout(picture.timer);
    picture.img.onload = picture.img.onerror = null;
    this.#pictures.delete(file);
  }

  #ask(file, picture) {
    this.#pictures.set(file, picture);
    const img = picture.img = document.createElement("img"), url = new URL(`./${file}`, this.#base);
    url.search = new URL(this.#base).search;
    // A browser may remember that an address failed, so each new try has its own.
    if (picture.tries) url.searchParams.set("try", `${picture.tries + 1}-${Date.now()}`);
    img.alt = "";
    img.decoding = "async";
    img.onload = () => {
      picture.loaded = true;
      this.#hang(file, img);
      this.#settle();
    };
    img.onerror = () => {
      picture.timer = setTimeout(() => this.#ask(file, picture), PAUSES[Math.min(picture.tries, PAUSES.length - 1)]);
      picture.tries++;
      if (!this.#shown) this.#setFlat(true);
    };
    img.src = url.href;
  }

  /** Put a loaded picture in the layer of its light, not shown yet. */
  #hang(file, img) {
    const [, light, variant] = file.match(/^house-([a-z]+)(?:-([a-z]+))?\.webp$/);
    const [x, y, width, height] = variant ? BOXES[variant] : [0, 0, WIDTH, HEIGHT];
    img.setAttribute("data-variant", variant ?? "");
    for (const [key, share] of [["left", x / WIDTH], ["top", y / HEIGHT], ["width", width / WIDTH], ["height", height / HEIGHT]]) {
      img.style.setProperty(key, `${share * 100}%`);
    }
    img.hidden = true;
    const layer = this.#node.querySelector(`[data-light="${light}"]`);
    // The house itself below what lies on it.
    if (variant) layer.append(img); else layer.prepend(img);
  }

  /** Show what is wanted once all of it is there. Until then what is on the screen stays. */
  #settle() {
    const view = this.#view;
    if (!view || view.flat) return;
    const ready = (light) => ["", ...variants(view)].every((variant) => this.#pictures.get(fileOf(light, variant))?.loaded);
    let all = lights(view);
    if (!LIGHTS.every((light) => !all[light] || ready(light))) {
      const [first] = files(view), main = LIGHTS.find((light) => first === fileOf(light, ""));
      if (this.#shown || !ready(main)) return;
      all = Object.fromEntries(LIGHTS.map((light) => [light, light === main ? 1 : 0]));
    }
    const before = this.#shown?.all;
    this.#shown = { all, view };
    clearTimeout(this.#patience);
    this.#patience = null;
    const patches = variants(view);
    LIGHTS.forEach((light, i) => {
      for (const img of this.#node.querySelector(`[data-light="${light}"]`).children) {
        const variant = img.getAttribute("data-variant");
        img.hidden = variant !== "" && !patches.includes(variant);
      }
      // One light fades over the other, so the house is never see-through: what lies below comes at once and goes last.
      const covered = (lit) => lit && LIGHTS.slice(i + 1).some((above) => lit[above] === 1);
      const fade = !before ? "none" : covered(before) ? "none" : covered(all) ? "opacity 0s .8s" : "opacity .8s";
      for (const kind of ["light", "sky"]) {
        const { style } = this.#node.querySelector(`[data-${kind}="${light}"]`);
        style.setProperty("transition", fade);
        style.setProperty("opacity", all[light]);
      }
    });
    this.#setFlat(false);
    this.#weather();
  }

  #setFlat(on) {
    if (on !== this.#flat) {
      this.#flat = on;
      this.#lanes = lanes(on);
      this.#states = {};
      this.#size = "";
      this.#part("flat").hidden = !on;
      this.#part("box").hidden = on;
      this.#node.classList.toggle("flat-drawing", on);
      this.#onFlat(on);
    }
    this.#weather();
    this.#arrange();
    this.#move();
  }

  /** The sky and the colour of the words on it, both as in the picture that is shown. */
  #weather() {
    const { hour, weather } = this.#shown?.view ?? this.#view, night = lights({ hour, weather: "clear" }).night;
    this.#part("haze").style.setProperty("opacity", weather === "haze" ? 0.95 * (1 - night) : 0);
    this.#part("clouds").style.setProperty("opacity", (CLOUDS[weather] ?? 0) * (1 - night * 0.88));
    this.#part("mist").hidden = this.#flat || weather !== "haze";
    this.#part("flash").hidden = this.#flat || weather !== "storm";
    this.#node.classList.toggle("white", this.#flat || darkSky({ hour, weather }));
  }

  // ---- places ----

  #arrange() {
    // On a phone, a label is right below the sentence. The card's picture grows with each more line of it.
    const { clientWidth: width } = this.#node, line = this.#node.querySelector('[data-t="line"]');
    const lines = width >= NO_LABELS && width < NARROW ? Math.max(1, Math.round((line?.offsetHeight || 0) / 20)) : 1;
    this.#node.style.setProperty("--more", `${(lines - 1) * 24}px`);
    const { clientHeight: height } = this.#node, view = this.#view;
    if (!view || !width || !height) return;
    const size = `${width} ${height}`;
    if (size !== this.#size) {
      this.#size = size;
      const place = this.#place = layout(width, height, this.#flat), { style } = this.#part("box");
      for (const [key, value] of [["left", place.box.x], ["top", place.box.y], ["width", place.box.width], ["height", place.box.height]]) style.setProperty(key, `${value}px`);
      const canvas = this.#part("cables"), ratio = Math.min(globalThis.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      place.ratio = ratio;
    }
    const { labels, credit, tag } = this.#place, bare = !this.#flat && !this.#shown; // Nothing to point at yet.
    for (const name of NAMES) {
      const at = labels?.find((l) => l.name === name), shown = !bare && at && view.labels.some((l) => l.name === name);
      const node = this.#node.querySelector(`[data-tag="${name}"]`), lead = this.#node.querySelector(`[data-lead="${name}"]`);
      node.hidden = !shown;
      lead.toggleAttribute("hidden", !shown);
      if (!shown) continue;
      const [path, dot] = lead.children, { from, to, side } = at;
      path.setAttribute("d", `M${from[0]} ${from[1]} L${to[0]} ${to[1]}`);
      dot.setAttribute("cx", from[0]);
      dot.setAttribute("cy", from[1]);
      const wide = node.offsetWidth || 0, high = node.offsetHeight || 0;
      this.#put(node, within(side === "left" ? to[0] - wide - 8 : to[0] + 8, 8, Math.max(8, width - wide - 8)), within(to[1], 4, height - high - 4));
    }
    this.#credit(credit, labels, width, bare);
    const afa = this.#part("afa");
    afa.hidden = bare || !view.tag;
    if (!afa.hidden) this.#put(afa, Math.min(tag[0], width - (afa.offsetWidth || 0) - 8), tag[1] - (afa.offsetHeight || 0) / 2);
  }

  /** The NEM credit at the top of the pole, in one to four lines, or below the picture when there is no room for it. */
  #credit(at, labels, width, bare) {
    const node = this.#part("credit"), text = this.#view.credit, solar = this.#node.querySelector('[data-tag="solar"]');
    const beside = !at ? 0 : solar.hidden ? 0 : labels.find((l) => l.name === "solar").to[0] + 8 + Math.max(SOLAR, solar.offsetWidth || 0);
    const left = at?.side === "left", room = Math.min(LONG, (left ? at.x : width - 8) - beside - 8), fits = Boolean(at) && room >= LINE;
    node.hidden = bare || !text || !fits;
    if (this.#under) this.#under.hidden = !text || fits;
    if (node.hidden) return;
    node.style.setProperty("max-width", `${Math.floor(room)}px`);
    const wide = node.offsetWidth || 0, high = node.offsetHeight || 0;
    const x = left ? at.x - wide : Math.min(at.x + 8, width - wide - 8);
    node.classList.toggle("side", left || x < at.x + 8); // It ends at the pole, or at the side of the card.
    this.#put(node, Math.max(8, x), Math.max(4, at.bottom - high));
  }

  #put(node, x, y) {
    node.style.setProperty("transform", `translate(${Math.round(x)}px, ${Math.round(y)}px)`);
  }

  // ---- what moves ----

  /** Start or stop the frames, or draw the one picture that stays. */
  #move() {
    cancelAnimationFrame(this.#frame);
    this.#frame = null;
    const view = this.#view;
    if (!view || !this.#running || !this.#place) return;
    if (this.#still()) this.#draw(0);
    else if (!this.#moves()) this.#draw(0);
    else this.#frame = requestAnimationFrame(this.#tick);
  }

  #still() {
    return this.#view.still || matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  #rain() {
    return !this.#flat && ["rain", "storm"].includes((this.#shown?.view ?? this.#view).weather);
  }

  /** New Year. It needs the sky of a picture, or the flat drawing. */
  #party() {
    return this.#view.decoration === "ny" && Boolean(this.#flat || this.#shown);
  }

  #moves() {
    return this.#rain() || this.#party() || ((this.#flat || this.#shown) && Object.values(this.#view.cables).some(Boolean));
  }

  #tick = (now) => {
    this.#frame = requestAnimationFrame(this.#tick);
    if (now - this.#last < FRAME) return;
    const seconds = Math.min(0.1, (now - this.#last) / 1000);
    this.#last = now;
    this.#draw(seconds);
  };

  #draw(seconds) {
    const canvas = this.#part("cables"), pen = canvas.getContext("2d"), { scale, ratio, box } = this.#place;
    pen.setTransform(1, 0, 0, 1, 0, 0);
    pen.clearRect(0, 0, canvas.width, canvas.height);
    this.#celebrate(pen, canvas, seconds);
    if (this.#flat || this.#shown) {
      pen.setTransform(scale * ratio, 0, 0, scale * ratio, box.x * ratio, box.y * ratio);
      pen.lineCap = pen.lineJoin = "round";
      const { solar, home, grid } = this.#view.cables;
      for (const [name, cable] of Object.entries({ solar, home, grid, cable: grid })) {
        // Without panels there is no cable from them.
        if (name !== "solar" || this.#view.solar) this.#cable(pen, name, cable, seconds, 1 / scale);
      }
    }
    if (this.#rain()) this.#drawRain(pen, canvas, seconds, ratio);
    pen.globalAlpha = 1;
  }

  /** One cable and its light. `px` is the size of a pixel in units. */
  #cable(pen, name, cable, seconds, px) {
    const lane = this.#lanes[name], thin = name === "cable", hot = cable?.hot ? 1 : 0;
    const line = (colour, alpha, width) => {
      pen.strokeStyle = colour;
      pen.globalAlpha = alpha;
      pen.lineWidth = width * px;
      pen.stroke();
    };
    pen.beginPath();
    lane.points.forEach(([x, y], i) => (i ? pen.lineTo(x, y) : pen.moveTo(x, y)));
    line("#15181b", 0.85, thin ? 1.8 : 3.4);
    this.#states[name] = step(this.#states[name], cable, lane.length, seconds);
    if (!cable) return;
    const own = cable.gold > 0.5 ? GOLD : TNB[cable.tnb];
    if (hot) line(own, 0.2, 13);
    line(own, hot ? 1 : 0.5, (thin ? 1.3 : 1.9) * (1 + hot * 0.9));
    if (this.#still()) {
      for (const { x, y, angle } of arrows(lane, cable.back)) this.#arrow(pen, x, y, angle, own, px);
      return;
    }
    const { power, pulses } = this.#states[name], tail = tailOf(power), at = (s) => pointAt(lane, cable.back ? lane.length - s : s);
    for (const { head, id } of pulses) {
      const colour = isGold(id, cable.gold) ? GOLD : TNB[cable.tnb];
      for (let part = 0; part < 9; part++) {
        const from = head - tail * (1 - part / 9), to = from + tail / 9, share = (part + 1) / 9;
        if (to < 0 || from > lane.length) continue;
        pen.beginPath();
        pen.moveTo(...at(from));
        pen.lineTo(...at(to));
        line(colour, (0.16 + hot * 0.12) * share, 11 + hot * 5);
        line(part < 7 ? colour : colour === GOLD ? "#fff6dd" : "#eef5ff", share * share, (thin ? 2.4 : 3.4) + hot * 1.6);
      }
    }
  }

  #arrow(pen, x, y, angle, colour, px) {
    const corner = (turn, far) => [x + Math.cos(angle + turn) * far * px, y + Math.sin(angle + turn) * far * px];
    pen.beginPath();
    pen.moveTo(...corner(2.5, 8));
    pen.lineTo(...corner(0, 6));
    pen.lineTo(...corner(-2.5, 8));
    for (const [ink, width] of [["#15181b", 6], [colour, 3]]) {
      pen.strokeStyle = ink;
      pen.globalAlpha = 1;
      pen.lineWidth = width * px;
      pen.stroke();
    }
  }

  /** In the sky behind the house, on a canvas of its own. The flat drawing would cover that, so there it is below the cables. */
  #celebrate(over, full, seconds) {
    const sparks = this.#part("sparks"), on = this.#party(), behind = on && !this.#flat;
    // What flies there needs no sharp edges, so a sharp screen gets no more work from it.
    const ratio = behind ? Math.min(1, this.#place.ratio) : this.#place.ratio, share = ratio / this.#place.ratio;
    const [width, height] = [Math.round(full.width * share), Math.round(full.height * share)];
    if (sparks.hidden === behind) sparks.hidden = !behind;
    // Without New Year it takes no memory.
    const [wide, high] = behind ? [width, height] : [0, 0];
    if (sparks.width !== wide || sparks.height !== high) [sparks.width, sparks.height] = [wide, high];
    this.#node.classList.toggle("party", on);
    if (!on) return;
    const pen = behind ? sparks.getContext("2d") : over;
    if (behind) pen.clearRect(0, 0, width, height);
    this.#partied = this.#still() ? STILL : this.#partied + seconds;
    if (darkSky(this.#flat ? this.#view : this.#shown.view)) this.#drawFireworks(pen, width, height, ratio);
    else this.#drawConfetti(pen, width, height, ratio);
    pen.globalAlpha = 1;
  }

  #drawFireworks(pen, width, height, ratio) {
    const reach = Math.min(width, height) * (this.#flat ? 0.15 : 0.23);
    pen.lineCap = "round";
    for (const { id, x, y, size, light, colour } of fireworks(this.#partied)) {
      const left = x * width, top = y * height * (this.#flat ? 0.6 : 1);
      const stroke = (ink, alpha, wide) => {
        pen.strokeStyle = ink;
        pen.globalAlpha = alpha * light;
        pen.lineWidth = wide * ratio;
        pen.stroke();
      };
      if (!size) { // It rises.
        pen.beginPath();
        pen.moveTo(left, top + reach * 0.22);
        pen.lineTo(left, top);
        stroke(colour, 0.9, 1.8);
        continue;
      }
      // Two paths for all rays: the tails, and their bright ends.
      const rays = Array.from({ length: RAYS }, (_, i) => {
        const angle = (i + chance(id * RAYS + i, 5.31) * 0.5) * 2 * Math.PI / RAYS, far = reach * size * (i % 2 ? 0.62 : 1) * (0.85 + chance(id * RAYS + i, 7.77) * 0.15);
        const at = (share) => [left + Math.cos(angle) * far * share, top + Math.sin(angle) * far * share + reach * 0.22 * (size * share) ** 2];
        return at;
      });
      for (const [from, ink, alpha, wide] of [[0.5, colour, 0.9, 2], [0.97, "#fff3d6", 0.8, 2.2]]) {
        pen.beginPath();
        for (const at of rays) { pen.moveTo(...at(from)); pen.lineTo(...at(1)); }
        stroke(ink, alpha, wide);
      }
    }
  }

  #drawConfetti(pen, width, height, ratio) {
    const bits = confetti(this.#partied);
    pen.globalAlpha = 0.85;
    for (const colour of PARTY) {
      pen.fillStyle = colour;
      pen.beginPath();
      for (const { x, y, size, turn, colour: own } of bits) {
        if (own !== colour) continue;
        // A small piece of paper that turns over while it falls.
        const long = 4.4 * size * ratio, thin = 2.8 * size * ratio * Math.cos(turn * 2.3), [c, s] = [Math.cos(turn), Math.sin(turn)];
        const [left, top] = [x * width, (y * 1.06 - 0.03) * height];
        [[long, thin], [-long, thin], [-long, -thin], [long, -thin]].forEach(([a, b], i) => {
          const to = [left + a * c - b * s, top + a * s + b * c];
          if (i) pen.lineTo(...to); else pen.moveTo(...to);
        });
        pen.closePath();
      }
      pen.fill();
    }
  }

  #drawRain(pen, { width, height }, seconds, ratio) {
    this.#rained += seconds;
    pen.setTransform(1, 0, 0, 1, 0, 0);
    pen.strokeStyle = "#f2f6f8";
    pen.lineWidth = ratio;
    const strength = (this.#shown?.view ?? this.#view).weather === "storm" ? 1 : 0.6;
    for (const near of [0, 1]) {
      pen.globalAlpha = (near ? 0.5 : 0.26) * strength;
      pen.beginPath();
      DROPS.forEach(({ x, y, size }, i) => {
        if (i % 2 !== near) return;
        const fallen = y + this.#rained * size * 1.7, long = height * 0.035 * size;
        const left = ((x + Math.floor(fallen) * 0.37) % 1) * width, top = (fallen % 1) * height * 1.1 - long;
        pen.moveTo(left, top);
        pen.lineTo(left - long * 0.16, top + long);
      });
      pen.stroke();
    }
  }
}
