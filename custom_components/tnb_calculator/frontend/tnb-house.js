// The house on the home card: which pictures it is made of, and the light that runs through its cables.
// The pictures come from art/house/. Without them tnb-scene.js draws a flat house, with the same cables on it.

export const VERSION = "5.0.2"; // Checked by tnb-cards.js.

// ---- the pictures ----

const LIGHTS = ["day", "dusk", "night", "grey"]; // From the lowest layer to the highest.
const WIDTH = 1600, HEIGHT = 1152;
/** Where the part of a picture lies that a variant changes: x, y, width and height in its pixels. */
export const BOXES = {
  nosolar: [272, 102, 622, 344],
  raya: [118, 364, 1246, 736],
  cny: [114, 576, 1212, 392],
  dee: [196, 382, 1170, 690],
  mer: [162, 364, 528, 500],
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
const NARROW = 760, NO_LABELS = 340; // In px.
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

/** The place of the drawing, the labels and the tag beside the meter, in px of the card's picture. */
export function layout(width, height, flat) {
  const kind = flat ? "flat" : "house", [w, h] = UNITS[kind], narrow = width < NARROW;
  let scale, x, y;
  if (flat) { // As the drawing's own preserveAspectRatio: it covers everything.
    scale = Math.max(width / w, height / h);
    [x, y] = [(width - w * scale) / 2, (height - h * scale) / 2];
  } else if (narrow) {
    scale = Math.min(width * 1.2 / w, (height - 74) / h);
    [x, y] = [(width - w * scale) / 2, height - h * scale - 10];
  } else {
    scale = Math.min(height * 1.03 / h, width * 0.9 / w);
    [x, y] = [width * 0.55 - w * scale / 2, (height - h * scale) / 2 + 4];
  }
  const at = ([a, b]) => [within(x + a * scale, 0, width), within(y + b * scale, 0, height)];
  const spot = (place) => (typeof place === "string" ? [PATHS[place][0][0] * w, PATHS[place][0][1] * h] : place);
  return {
    scale, box: { x, y, width: w * scale, height: h * scale },
    labels: width < NO_LABELS ? null : LABELS[kind].map(([name, from, wide, small]) => {
      const to = narrow ? small : wide;
      return { name, from: at(spot(from)), to: at(to), side: to[2] };
    }),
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
  const power = state.power + (cable.power - state.power) * (1 - Math.exp(-dt / 0.4)), gap = gapOf(power);
  const pulses = state.pulses.map(({ head, id }) => ({ head: head + speedOf(power) * dt, id })).filter(({ head }) => head - LONGEST < length);
  const last = pulses.at(-1);
  if (last.head >= gap) pulses.push({ head: Math.min(last.head - gap, speedOf(power) * dt), id: last.id + 1 });
  return { power, back: cable.back, pulses };
}
