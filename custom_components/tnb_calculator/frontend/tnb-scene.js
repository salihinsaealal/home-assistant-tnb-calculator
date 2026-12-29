// The house of the TNB Calculator cards: what it shows (sceneView), its drawing (sceneMarkup, SCENE_CSS),
// and the two together (paint). No imports: the card passes in what tnb-core.js works out.

export const VERSION = "5.0.2"; // Checked by tnb-cards.js.

// ---- what it shows ----

// Hour, sky at the top, middle and horizon, daylight, colour and strength of the light on the land.
const SKY = [
  [0, "#070d24", "#12224a", "#26406e", 0, "#081233", 0.6],
  [5.75, "#0b1533", "#253a6b", "#5c6796", 0.05, "#0d1a40", 0.55],
  [6.9, "#3b5a9c", "#d99aa4", "#ffc98a", 0.55, "#6b3f66", 0.22],
  [8.5, "#3a86d0", "#8cc3ea", "#e4f1f2", 1, "#ffffff", 0],
  [12, "#2477cc", "#74b7ea", "#d5edf5", 1, "#ffffff", 0],
  [16.5, "#2f7ac6", "#8cc0e2", "#f3e6c6", 1, "#ffb45c", 0.05],
  [18.5, "#40508f", "#e08a72", "#ffc66e", 0.7, "#b04a2e", 0.2],
  [19.4, "#272c66", "#9a4f80", "#ff9560", 0.3, "#3a1f55", 0.4],
  [20.4, "#0b1433", "#1f2f60", "#46517f", 0.04, "#0a1538", 0.56],
  [24, "#070d24", "#12224a", "#26406e", 0, "#081233", 0.6],
];
// Sky by day and how much of it shows, the veil over the land, and how clear the sun and moon are.
const WX = {
  clear: { day: ["#ffffff", "#ffffff"], cover: 0, veil: "#ffffff", strength: 0, sun: 1, moon: 1 },
  partly: { day: ["#ffffff", "#ffffff"], cover: 0, veil: "#ffffff", strength: 0, sun: 1, moon: 1 },
  cloudy: { day: ["#7d93a3", "#cbd6db"], cover: 0.6, veil: "#5b6a75", strength: 0.12, sun: 0.45, moon: 0.5 },
  rain: { day: ["#465662", "#94a4ad"], cover: 0.85, veil: "#2c3e4c", strength: 0.3, sun: 0, moon: 0 },
  storm: { day: ["#465662", "#94a4ad"], cover: 0.85, veil: "#2c3e4c", strength: 0.3, sun: 0, moon: 0 },
  haze: { day: ["#a99a83", "#dcc9a6"], cover: 0.75, veil: "#c9a56a", strength: 0.3, sun: 0.9, moon: 0.5 },
};
const NIGHT = ["#0c1320", "#222d3b"];
// The AFA flag and the meter: below the limit, near it and over it.
const FLAG = {
  none: { mast: 215, shown: 0, cloth: ["#ffc02e", "#ee9a08"], edge: "#7a4a00", ink: "#2b1a00", knob: "#ffcf4d" },
  near: { mast: 92, shown: 1, cloth: ["#ffc02e", "#ee9a08"], edge: "#7a4a00", ink: "#2b1a00", knob: "#ffcf4d" },
  over: { mast: 0, shown: 1, cloth: ["#ff1f2d", "#b80012"], edge: "#ffffff", ink: "#ffffff", knob: "#ff2d2d" },
};
const METER = {
  none: { rim: "#f3f5f6", face: "#141a20", track: "#36414b", ring: "#62a4ff", ink: "#c5ced6" },
  near: { rim: "#ffc02e", face: "#141a20", track: "#36414b", ring: "#f2b84b", ink: "#c5ced6" },
  over: { rim: "#ff2d2d", face: "#a30010", track: "#6e000b", ring: "#ffffff", ink: "#ffffff" },
};
const SELLING = "#ffc94d", PEAK = "#ff6f4a", OFF_PEAK = "#62a4ff", NOT_KNOWN = "#dfe6ec";
const SOLAR_FROM = 40; // W. Less than this is only the inverter's own noise.

const round = (value, digits) => Number(value.toFixed(digits));
const within = (value, low, high) => Math.min(high, Math.max(low, value));
const mix = (from, to, share) => `#${[1, 3, 5].map((i) => {
  const a = parseInt(from.slice(i, i + 2), 16), b = parseInt(to.slice(i, i + 2), 16);
  return Math.round(a + (b - a) * share).toString(16).padStart(2, "0");
}).join("")}`;

function skyAt(hour) {
  const next = SKY.findIndex(([from]) => from > hour);
  const a = SKY[next - 1], b = SKY[next], share = (hour - a[0]) / (b[0] - a[0]);
  const [, top, middle, horizon, day, light, strength] =
    a.map((x, i) => (typeof x === "string" ? mix(x, b[i], share) : x + (b[i] - x) * share));
  return { colours: [top, middle, horizon], day, light, strength };
}

/** Whether a weather entity's condition comes with lightning. */
export function hasLightning(condition) {
  return ["lightning", "lightning-rainy", "pouring"].includes(condition);
}

/**
 * What the drawing shows.
 * `hour` is from sceneHour(), `weather` from weatherKind(), `lightning` from hasLightning(), `flow` from flow(),
 * `decoration` from decoration(), and `label` from limitText(): the flag says it when near the limit.
 */
export function sceneView({
  hour: time, weather, lightning, usage, limit, over, near, label, solar, flow, peak, decoration, silent,
}) {
  const hour = time % 24;
  const wx = WX[weather], clear = weather === "clear" || weather === "partly", rain = weather === "rain" || weather === "storm";
  const { colours, day, light, strength } = skyAt(hour);
  const low = hour > 17.3 || hour < 8; // The sun is near the horizon.
  const way = (hour - 7) / 12.3; // Of the sun, from east to west.
  const cloud = (night, white, grey) => mix(night, rain ? grey : white, 0.15 + day * 0.85);
  const state = over ? "over" : near ? "near" : "none";
  const making = solar && flow.solar > SOLAR_FROM;
  const out = flow.dir === "out";
  // Nothing counted by a meter that gives no reading is not 0. Just over the limit does not read as the limit.
  const whole = Math.round(usage), about = silent && !usage ? "—"
    : over && whole === limit ? Math.ceil(Math.round(usage * 1e6) / 1e5) / 10 : whole;
  const used = limit > 0 ? (usage / limit) * 100 : usage > 0 ? 100 : 0;
  return {
    title: [
      solar ? "House with solar panels." : "House.",
      making && "The panels are making power.",
      flow.dir && (out ? "Power flows out to TNB." : "Power flows in from TNB."),
      about === "—" ? "The usage is not known." : `${about} of ${limit} kWh ${silent ? "counted so far" : "used"}.`,
      over && "The red flag is up: usage is over the AFA limit.",
      near && !over && `The amber flag is at half mast: ${label} before the AFA limit.`,
    ].filter(Boolean).join(" "),
    // Bad weather hides the colours of the sky.
    sky: colours.map((c, i) => mix(c, mix(NIGHT[i && 1], wx.day[i && 1], day), wx.cover)),
    stars: clear ? round(Math.max(0, 1 - day * 3), 3) : 0,
    sun: {
      x: Math.round(1080 - 460 * way),
      y: Math.round(300 - 235 * Math.sin(Math.PI * within(way, 0, 1))),
      radius: weather === "haze" ? 30 : 34,
      colour: weather === "haze" ? "#ff9a5c" : low ? "#ffc56b" : "#fff0b0",
      halo: low ? "#ff9d5a" : "#fff3c0",
      opacity: hour > 6.5 && hour < 19.8 ? wx.sun : 0,
    },
    moon: hour >= 20 || hour < 5.75 ? wx.moon : 0,
    clouds: {
      few: clear,
      many: weather === "cloudy" || rain,
      colour: cloud("#33405a", "#ffffff", "#7f8d98"),
      shade: cloud("#222c42", "#cfdde6", "#5e6c77"),
    },
    rain,
    bolt: Boolean(lightning),
    birds: clear && day > 0.6,
    sway: rain ? 1.3 : 6, // Seconds a palm takes to swing over.
    light: { colour: light, opacity: round(strength, 3) },
    veil: { colour: wx.veil, opacity: round(wx.strength * (0.35 + day * 0.65), 3) },
    windows: round(Math.max(rain ? 0.75 : 0, within(1.25 - day * 1.6, 0, 1)), 3),
    panels: Boolean(solar),
    shine: Boolean(solar) && clear && day > 0.8,
    solarDots: Boolean(making),
    // Speed in steps, because each change of it makes the dots jump. Null when nothing flows or nobody knows.
    gridDots: flow.dir && {
      colour: out ? SELLING : peak === null ? NOT_KNOWN : peak ? PEAK : OFF_PEAK,
      out,
      seconds: round(2.2 - Math.min(1.5, Math.abs(flow.grid) / 1100), 1),
    },
    flag: { ...FLAG[state], text: over ? `OVER ${limit}` : near ? label : "" },
    meter: { ...METER[state], usage: String(about), limit: `of ${limit}`, full: round(within(used, 0, 100), 2) },
    over: Boolean(over),
    decoration,
  };
}

// ---- its drawing ----

// Shapes that repeat, as "x y r" or "x y rx ry", with a comma between them.
const each = (list, draw) => list.split(",").map((item, i) => draw(...item.split(" "), i)).join("");
const circles = (list) => each(list, (x, y, r) => `<circle cx="${x}" cy="${y}" r="${r}"/>`);
const ellipses = (list) => each(list, (x, y, rx, ry) => `<ellipse cx="${x}" cy="${y}" rx="${rx}" ry="${ry}"/>`);
const bush = (dark, bright, leaves, tops) =>
  `<g fill="${dark}">${circles(leaves)}</g><g fill="${bright}">${ellipses(tops)}</g>`;
const down = `x1="0" y1="0" x2="0" y2="1"`;
const gradient = (id, from, to, direction = down) =>
  `<linearGradient id="${id}" ${direction}><stop offset="0" stop-color="${from}"/><stop offset="1" stop-color="${to}"/></linearGradient>`;
const glow = (id, colour, opacity) =>
  `<radialGradient id="${id}"><stop offset="0" stop-color="${colour}" stop-opacity="${opacity}"/><stop offset="1" stop-color="${colour}" stop-opacity="0"/></radialGradient>`;

const STARS = "663 250 1.3,808 174 1.3,148 218 2.5,192 101 2.5,118 240 2.5,439 17 1.3,888 115 1.3,492 31 2.5,869 23 2.5,253 250 1.3,1193 250 1.3,1181 157 1.7,101 64 1.3,1140 227 1.3,593 115 1.3,1107 38 2.5,631 151 2.5,370 34 2.5,1169 171 1.3,762 32 2.5,128 152 1.3,421 135 2.5,1088 117 1.7,953 157 1.7,740 84 1.3,368 186 1.3,167 155 1.7,1075 134 1.7,919 81 2.5,149 38 2.5,856 50 1.7,311 246 1.7,863 18 2.5,158 203 2.5,1173 210 1.7,696 185 1.7,1017 156 1.7,140 223 1.3,552 129 2.5,133 23 2.5,634 173 2.5,912 80 2.5,790 235 2.5,710 13 1.7,727 51 2.5,239 134 1.3,446 204 1.7,264 197 1.3,814 108 1.7,165 50 1.7,822 148 1.7,280 217 1.7,1126 79 2.5,850 99 2.5,779 67 1.3,169 53 1.3,475 176 1.3,24 132 2.5,373 75 1.7,8 45 1.7,1094 102 2.5,1159 89 1.3,1055 166 2.5,110 124 2.5,1145 108 1.7,817 108 1.3,986 170 1.7,127 56 1.3,427 120 1.3,225 95 2.5";
const TREES = [
  ["-10 378 25,19 379 27,49 378 31,85 387 40,130 382 27,161 383 30,196 390 26,226 385 42,274 379 33,312 383 26,341 390 29,374 378 27,405 385 41,453 386 27,483 385 24,511 390 42,559 382 37,601 380 31,637 385 38,680 383 38,724 389 28,756 390 42,804 389 39,848 381 37,891 383 33,930 378 25,958 382 29,991 391 36,1033 391 32,1070 391 42,1118 381 31,1153 381 28,1185 387 28",
    "-4 368 14 9,25 368 15 10,57 366 17 11,94 370 22 14,137 370 15 10,168 370 17 11,202 379 14 9,236 367 23 15,282 365 18 12,318 372 14 9,349 378 16 10,381 367 15 10,416 368 23 15,459 374 15 10,489 375 13 9,522 373 23 15,568 366 20 13,609 367 17 11,646 370 21 14,690 367 21 14,731 378 15 10,766 372 23 15,814 373 21 14,858 366 21 13,900 369 18 12,936 368 13 9,965 369 16 10,1000 376 20 13,1041 378 18 12,1080 374 23 15,1126 368 17 11,1160 369 15 10,1192 375 15 10"],
  ["300 430 25,329 427 23",
    "306 419 14 9,335 418 13 8"],
  ["378 431 12,392 443 12,405 441 12,419 432 11,432 435 12,446 444 12,460 436 11,472 440 13,487 432 10,498 443 10",
    "381 426 7 4,395 438 6 4,408 435 7 4,422 428 6 4,435 430 7 4,449 438 7 4,463 431 6 4,475 435 7 5,489 428 5 3,500 439 5 3"],
  ["60 488 32,96 500 32,133 491 30,168 488 29,200 500 22,226 493 30",
    "68 475 17 11,104 486 18 11,141 478 16 11,175 476 16 10,206 490 12 8,233 481 16 11"],
  ["1010 494 33,1048 500 32,1086 492 25,1114 491 26,1143 492 29,1176 490 27,1208 493 33",
    "1018 480 18 12,1056 486 18 12,1092 481 13 9,1120 481 14 9,1150 479 16 10,1183 478 15 10,1216 479 18 12"],
];
const RAIN = "427 133 19,1176 485 24,1129 67 23,-34 480 18,1068 239 17,903 487 20,248 237 24,250 535 20,-29 65 16,1150 43 18,3 275 21,1158 396 25,814 404 25,1121 455 16,688 99 14,218 506 17,468 446 26,1223 308 20,978 395 23,658 417 23,415 344 24,-2 286 23,274 334 22,1111 106 25,372 273 18,194 64 21,930 90 19,76 420 16,-19 300 20,790 121 14,1179 46 20,1140 338 22,511 517 17,13 317 14,97 110 23,1036 32 17,775 298 23,479 159 25,26 347 19,677 141 20,711 471 22,730 105 23,978 277 20,1239 243 18,835 264 22,560 347 14,790 322 14,711 136 14,1237 340 21,662 361 23,511 501 14,1147 62 24,-17 378 18,1226 467 18,1153 327 16,685 189 19,696 270 18,712 107 26,-5 134 18,964 227 24,491 244 19,323 445 24,138 104 23,599 341 24,399 448 26,286 81 19,386 461 18,400 123 14,1024 195 19,1117 187 18,636 87 26,1208 353 23,205 431 18,1001 277 21,649 426 18,799 419 14,786 159 17,-51 488 23,984 444 22,394 33 25,875 531 18,1053 349 17,79 293 15,440 46 14,989 203 20,1121 50 14,925 123 16,970 307 17,-20 537 22,787 54 23,172 349 16,457 488 26,65 360 17,344 125 22,184 175 17,500 131 14,938 409 14,495 254 18,1205 539 22,806 52 21,601 1 14,199 47 15,42 70 21,7 88 22,968 501 19,261 322 15,659 395 24,737 311 19,482 195 19,817 126 16,1077 3 25,718 81 23,305 43 19,883 389 24,28 441 14,702 508 26,585 430 25,796 471 14,441 223 22,493 73 26,810 229 20,206 28 19,706 268 15,890 126 25,1025 385 24,162 326 23,1029 105 26,1143 5 21,233 241 26,736 45 22,128 101 24,709 183 14,639 124 14,175 493 25,522 306 26,121 37 26,1094 523 22,428 109 22,144 62 22,604 184 15,435 184 24,451 465 23,746 258 19,1167 406 19,1079 428 15,708 512 17,785 164 20,1104 529 24,930 159 24,761 152 16,136 509 25,930 529 21,1141 190 16,487 203 16,1139 527 19,415 302 24,786 273 17,569 23 18,921 391 17,292 369 17,599 494 26,234 428 25,922 210 21,1128 28 21,88 409 26,33 478 17,420 70 17,460 247 17,469 140 16,1213 37 18";
const RAIN_FAR = "1215 261 25,674 29 21,450 53 16,171 380 21,444 389 22,148 255 14,383 417 18,312 398 16,87 142 23,1204 455 16,210 1 14,368 220 16,280 296 19,347 209 16,343 392 18,-16 369 20,279 149 18,73 339 18,1175 3 23,632 67 18,667 313 21,586 189 21,907 180 14,464 23 25,672 413 14,1064 428 19,710 9 21,35 185 23,342 121 26,443 473 19,989 363 22,453 473 15,1147 376 18,15 443 15,366 348 22,1190 371 16,636 282 25,1056 94 18,588 313 16,100 152 25,573 495 16,39 82 23,1032 415 14,426 352 18,873 431 16,54 33 26,950 342 17,207 135 24,787 109 16,829 381 16,60 430 18,229 464 23,286 534 21,939 325 21,501 298 21,766 150 15,712 183 24,962 346 16,122 503 18,995 514 19,69 364 25,1143 35 26,566 372 22,515 497 18,541 348 24,305 11 21,1060 256 19,500 474 18,964 365 19,500 353 25,776 358 16,861 373 19,1001 145 22,280 203 19,917 289 25,101 426 16,1203 528 24,801 309 23,1072 277 25,-4 200 16,1141 451 23,310 224 26,309 42 21,403 169 14,213 113 19,311 494 17,1062 36 20,892 359 20,1192 73 23,358 243 25,705 0 19,770 285 20,175 382 14,1066 308 15,544 524 19,1129 300 19,204 429 20,1094 378 21,231 160 23,723 488 17,212 93 19,-59 391 15,607 144 19,1229 384 20,824 231 21,536 491 25,717 393 16,1160 266 25,556 508 18,790 20 19,569 503 18,233 488 14,189 454 17,540 40 26,219 401 14,923 280 17,911 37 17,943 274 16,525 300 21,1185 486 22,1176 121 14,198 307 18,1032 344 23,547 27 21,656 369 24,1149 135 14,-55 258 22,873 110 24,1057 195 14,819 437 23,1118 493 20,914 401 24,342 303 21,75 310 14,826 293 24,907 318 16,278 489 25,1064 509 19,1041 157 20,1139 49 15,411 273 15,68 26 19,819 70 20,936 50 15,190 224 23,167 137 18,836 153 16,1190 189 20,270 68 23,376 44 22";

const star = (x, y, r, i) => `<circle cx="${x}" cy="${y}" r="${r}"${i % 4 ? "" : ` class="twinkle"`}/>`;

const cloud = (x, y, scale, drift) => `<g class="${drift}"><g transform="translate(${x} ${y}) scale(${scale})">
<path class="cloud" d="M-92 24 C-122 24 -122 -8 -92 -10 C-90 -40 -48 -48 -32 -26 C-16 -62 44 -58 50 -20 C82 -32 112 2 90 24Z"/>
<path class="shade" d="M-92 24 C-110 24 -116 12 -110 2 C-84 16 -40 4 -14 12 C20 2 60 14 98 6 C100 14 96 20 90 24Z"/></g></g>`;

const pylon = (x, y, scale) => `<path transform="translate(${x} ${y}) scale(${scale})" d="M-16 100 L-5 0 L5 0 L16 100 M-26 18 H26 M-22 38 H22 M-9 38 L12 70 M9 38 L-12 70 M-12 70 L15 98 M12 70 L-15 98 M-5 0 L0 -12 L5 0" fill="none" stroke="#4f6b76" stroke-width="2.6"/>`;

/** Two rows of five panels, lying on the slope of the roof. */
function panels() {
  const at = (u, v) => {
    const left = 404 - 36 * v, right = 540 + 22 * v;
    return `${(left + (right - left) * u).toFixed(1)} ${(162 + 62 * v).toFixed(1)}`;
  };
  const area = (u0, v0, u1, v1) => `M${at(u0, v0)} L${at(u1, v0)} L${at(u1, v1)} L${at(u0, v1)}Z`;
  const line = (u0, v0, u1, v1) => `M${at(u0, v0)} L${at(u1, v1)}`;
  let glass = "", cells = "";
  for (const row of [0, 1]) {
    for (let column = 0; column < 5; column++) {
      const u0 = column / 5 + 0.006, u1 = (column + 1) / 5 - 0.006, third = (u1 - u0) / 3;
      const v0 = row / 2 + 0.012, v1 = (row + 1) / 2 - 0.012, middle = (v0 + v1) / 2;
      // One path each, because the gradient has to start again on every panel.
      glass += `<path d="${area(u0, v0, u1, v1)}" fill="url(#panel)"/>`;
      cells += line(u0 + third, v0, u0 + third, v1) + line(u1 - third, v0, u1 - third, v1) + line(u0, middle, u1, middle);
    }
  }
  return `<g data-p="panels" hidden><path d="${area(-0.015, -0.04, 1.015, 1.05)}" fill="#dfe6ec"/>${glass}
<path d="${cells}" stroke="#8fb0e2" stroke-width="0.8" opacity="0.6"/></g>
<g data-p="shine" fill="#ffffff" hidden><path class="shine" d="${area(0.1, 0, 0.24, 1)}"/><path class="shine" d="${area(0.55, 0, 0.62, 1)}"/></g>`;
}

// Direction in degrees and length of each leaf.
const LEAVES = [[-172, 1], [-150, 1.05], [-122, 0.95], [-95, 0.8], [-62, 0.95], [-32, 1.05], [-8, 1], [-195, 0.82], [14, 0.82]];

function palm(x, y, height, lean, size, dark, bright) {
  const tx = x + lean, ty = y - height, n = Math.round;
  const trunk = `M${n(x - 7 * size)} ${y} C${n(x - 4 * size)} ${n(y - height * 0.4)} ${n(tx - 9 * size)} ${n(y - height * 0.7)} ${n(tx - 3 * size)} ${ty} L${n(tx + 4 * size)} ${ty} C${n(tx + size)} ${n(y - height * 0.65)} ${n(x + 7 * size)} ${n(y - height * 0.4)} ${n(x + 8 * size)} ${y}Z`;
  const leaves = LEAVES.map(([degrees, part], i) => {
    const length = 92 * size * part, cos = Math.cos((degrees * Math.PI) / 180), sin = Math.sin((degrees * Math.PI) / 180);
    const ex = tx + length * cos, ey = ty + length * sin * 0.62 + 34 * size * Math.abs(cos);
    const mx = tx + length * 0.5 * cos, my = ty + length * 0.62 * sin - 10 * size;
    const far = Math.hypot(ex - tx, ey - ty) / (13 * size), wx = (ty - ey) / far, wy = (ex - tx) / far;
    const tip = `${n(ex)} ${n(ey)}`;
    return `<path d="M${tx} ${ty} Q${n(mx + wx)} ${n(my + wy)} ${tip} Q${n(mx - wx)} ${n(my - wy)} ${tx} ${ty}Z" fill="${i % 2 ? bright : dark}"/>`
      + `<path d="M${tx} ${ty} Q${n(mx)} ${n(my)} ${tip}" stroke="#a9d078" stroke-width="${(1.1 * size).toFixed(1)}" fill="none" opacity="0.55"/>`;
  }).join("");
  const nut = (4.6 * size).toFixed(1);
  return `<path d="${trunk}" fill="url(#trunk)"/><g class="sway" style="transform-origin: ${tx}px ${ty}px">${leaves}<g fill="#8b5a2b">${
    circles(`${n(tx - 6 * size)} ${n(ty + 8 * size)} ${nut},${n(tx + 6 * size)} ${n(ty + 9 * size)} ${nut}`)}</g></g>`;
}

const flame = (x, y, size) => {
  const top = (y - 11 * size).toFixed(1), foot = (y + 6 * size).toFixed(1), wide = 7 * size;
  return `<circle cx="${x}" cy="${y}" r="${Math.round(26 * size)}" fill="url(#warm)"/><path class="flame" style="transform-origin: ${x}px ${
    Math.round(y + 6 * size)}px" d="M${x} ${top} Q${(x + wide).toFixed(1)} ${y} ${x} ${foot} Q${(x - wide).toFixed(1)} ${y} ${x} ${top}Z" fill="#ffb52e"/>`;
};

const lantern = (x, y) => `<g transform="translate(${x} ${y})"><path d="M0 -8 V0" stroke="#7a1a12" stroke-width="1.5"/><ellipse cy="12" rx="13" ry="12" fill="#e0301e"/><path d="M-6 1 Q-10 12 -6 23 M0 0 V24 M6 1 Q10 12 6 23" stroke="#a81a10" stroke-width="1.3" fill="none"/><path d="M-6 -2 H6 V2 H-6Z M-6 22 H6 V26 H-6Z" fill="#ffcf4d"/><path d="M0 26 V37 M-3 26 V34 M3 26 V34" stroke="#ffcf4d" stroke-width="1.6"/></g>`;

const orangeTree = (x) => `<g transform="translate(${x} 440)"><path d="M-10 -16 H10 L7 2 H-7Z" fill="#c8281a"/><circle cy="-30" r="17" fill="#2f7a3f"/><g fill="#ff9d2e">${
  circles("-7 -34 3.6,5 -39 3.6,8 -26 3.6,-3 -24 3.6")}</g></g>`;

const ketupat = (x) => `<g transform="translate(${x} 354)"><path d="M0 -14 V0" stroke="#d9c46a" stroke-width="1.5"/><path d="M0 0 L12 12 L0 24 L-12 12Z" fill="#9cc653"/><path d="M-8 8 L4 20 M-4 4 L8 16 M8 8 L-4 20 M4 4 L-8 16" stroke="#5f8f2c" stroke-width="1.6"/><path d="M-2 24 V36 M2 24 V34" stroke="#9cc653" stroke-width="1.6"/></g>`;

const torch = (x, y, foot) => `<rect x="${x - 3}" y="${y}" width="6" height="${foot - y}" rx="2" fill="#b98d4a"/><rect x="${x - 6}" y="${y - 5}" width="12" height="8" rx="2" fill="#8a6230"/>${flame(x, y - 11, 0.95)}`;

const oilLamp = (x, y) => `<path d="M${x - 10} ${y} H${x + 10} Q${x + 6} ${y + 9} ${x} ${y + 9} Q${x - 6} ${y + 9} ${x - 10} ${y}Z" fill="#b5552b"/>${flame(x, y - 6, 0.8)}`;

const petal = (_, i) => `<g transform="rotate(${i * 30})"><path d="M0 0 Q10 -18 0 -36 Q-10 -18 0 0Z" fill="${
  ["#ff5f8f", "#ffb52e", "#3fc1c9"][i % 3]}"/><circle cy="-43" r="3.4" fill="#ffffff"/></g>`;

const stripe = (_, i) => `<rect y="${i * 5}" width="112" height="5" fill="${i % 2 ? "#ffffff" : "#cc1f2f"}"/>`;

const many = (draw, ...places) => places.map((place) => draw(...[place].flat())).join("");

const DECORATIONS = `
<g data-p="cny" hidden><ellipse cx="654" cy="364" rx="110" ry="42" fill="url(#alarm)" opacity="0.7"/>
${many(lantern, [592, 350], [626, 350], [684, 350], [718, 350], [344, 256], [506, 256], [592, 256])}${many(orangeTree, 500, 580)}</g>
<g data-p="raya" hidden>${many(ketupat, 604, 638, 672, 700)}
${many(torch, [330, 430, 470], [400, 440, 482], [470, 446, 490], [540, 452, 498], [842, 450, 494], [905, 444, 486])}</g>
<g data-p="dee" hidden><g transform="translate(672 492) scale(1.35 0.52)"><circle r="50" fill="#7a2f8f"/><circle r="50" fill="none" stroke="#ffffff" stroke-width="2.5"/>${
  Array.from({ length: 12 }, petal).join("")}<circle r="8" fill="#fff3c4"/></g>
${many(oilLamp, [590, 470], [762, 470], [580, 518], [790, 520], [516, 430], [562, 430])}</g>
<g data-p="mer" hidden><rect x="228" y="262" width="5" height="188" rx="2" fill="#e8ecee"/><circle cx="230.5" cy="260" r="5" fill="#ffcf4d"/>
<g class="flutter" style="transform-origin: 233px 300px"><g transform="translate(233 268)">${Array.from({ length: 14 }, stripe).join("")}
<rect width="60" height="40" fill="#1d2f7c"/><path d="M30 7 A14 14 0 1 0 30 33 A11.5 11.5 0 1 1 30 7Z" fill="#ffcf2e"/>
<polygon points="39.0,9.0 40.2,14.9 43.8,10.1 42.2,15.9 47.6,13.1 43.7,17.7 49.7,17.6 44.2,20.0 49.7,22.4 43.7,22.3 47.6,26.9 42.2,24.1 43.8,29.9 40.2,25.1 39.0,31.0 37.8,25.1 34.2,29.9 35.8,24.1 30.4,26.9 34.3,22.3 28.3,22.4 33.8,20.0 28.3,17.6 34.3,17.7 30.4,13.1 35.8,15.9 34.2,10.1 37.8,14.9" fill="#ffcf2e"/></g></g></g>`;

const drops = (list, width, opacity, name) => {
  const path = each(list, (x, y, length) => `M${x} ${y} l-${Math.round(length * 0.28)} ${length}`);
  // The same drops again, one whole fall back: at the end of a loop they are where the first ones were at its start.
  return `<g class="${name}" stroke="#dbe9f2" stroke-width="${width}" opacity="${opacity}"><path d="${path}"/><path transform="translate(151 -540)" d="${path}"/></g>`;
};

// Each dot with a soft glow around it. Without a colour here it takes the group's.
const dots = (path, wide, narrow, glowing = "", colour = "") =>
  `<path class="dots" d="${path}"${glowing} stroke-width="${wide}" opacity="0.3"/><path class="dots" d="${path}"${colour} stroke-width="${narrow}"/>`;
const CABLE = "M905 204 C880 262 838 268 800 292"; // Pole to meter.
const INLET = "M764 356 C748 372 738 372 720 366"; // Meter to house.
const FROM_ROOF = "M548 226 C590 232 604 256 604 286 V352 H700 C712 352 716 360 720 366";

/** The drawing, once per card. Everything that changes has a data-p name, and paint() fills it in. */
export function sceneMarkup() {
  return `<div class="scene"><svg data-p="scene" viewBox="0 0 1200 540" preserveAspectRatio="xMidYMid slice" role="img">
<title data-p="title">House</title>
<defs>
<linearGradient id="sky" ${down}><stop data-p="sky-0" offset="0"/><stop data-p="sky-1" offset="0.55"/><stop data-p="sky-2" offset="0.85"/></linearGradient>
<radialGradient id="scrim" gradientUnits="userSpaceOnUse" cx="120" cy="20" r="560" gradientTransform="translate(0 8) scale(1 0.42)"><stop offset="0" stop-color="#08182e" stop-opacity="0.5"/><stop offset="0.55" stop-color="#08182e" stop-opacity="0.3"/><stop offset="1" stop-color="#08182e" stop-opacity="0"/></radialGradient>
${gradient("hill-far", "#8fb4c9", "#b9d3da")}${gradient("hill-near", "#5d9399", "#8fbcae")}${gradient("lawn", "#7db35c", "#3f7d45")}
${gradient("roof", "#d9785a", "#a9472f")}${gradient("wall", "#fbf4e6", "#ecdfc8")}${gradient("drive", "#d8d2c6", "#b3aca0")}
${gradient("glass", "#bfe3ee", "#5f9db4", `x1="0" y1="0" x2="1" y2="1"`)}${gradient("panel", "#3d6fb8", "#142a5c", `x1="1" y1="0" x2="0" y2="1"`)}
${gradient("car", "#f4f6f8", "#aeb9c4")}${gradient("trunk", "#6f5641", "#a88662", `x1="0" y1="0" x2="1" y2="0"`)}
<radialGradient id="halo" class="halo"><stop offset="0" stop-opacity="0.85"/><stop offset="0.35" stop-opacity="0.32"/><stop offset="1" stop-opacity="0"/></radialGradient>
${glow("moonlight", "#dfe8ff", 0.45)}${glow("warm", "#ffd27a", 0.75)}${glow("alarm", "#ff5a3c", 0.55)}
<radialGradient id="danger" cx="0.62" cy="0.55" r="0.75"><stop offset="0.25" stop-color="#ff1a1a" stop-opacity="0"/><stop offset="0.7" stop-color="#e00812" stop-opacity="0.38"/><stop offset="1" stop-color="#a80010" stop-opacity="0.8"/></radialGradient>
<linearGradient id="cloth" x1="0" y1="0" x2="1" y2="0.12"><stop class="fold" offset="0"/><stop class="cloth" offset="0.3"/><stop class="fold" offset="0.6"/><stop class="cloth" offset="1"/></linearGradient>
</defs>
<rect width="1200" height="540" fill="url(#sky)"/>
<g data-p="stars" fill="#ffffff">${each(STARS, star)}</g>
<g data-p="sun"><circle r="150" fill="url(#halo)"/><circle data-p="sun-disc" r="34"/></g>
<g data-p="few-clouds" opacity="0.92">${cloud(600, 92, 0.62, "drift")}${cloud(1040, 150, 0.85, "drift-slow")}${cloud(250, 190, 0.6, "drift-slow")}</g>
<g data-p="many-clouds" hidden>${cloud(640, 84, 1.3, "drift")}${cloud(760, 120, 1.5, "drift-slow")}${cloud(1010, 72, 1.6, "drift")}${cloud(170, 206, 1.2, "drift-slow")}</g>
<g data-p="bolt" hidden><path class="bolt" d="M1012 118 L984 186 L1006 184 L972 262 L1034 172 L1010 174 L1036 118Z" fill="#fff6c8"/></g>
<rect width="1200" height="260" fill="url(#scrim)"/>
<!-- hills, garden and drive -->
<path d="M0 310 C70 290 120 246 200 252 S330 290 420 272 S560 214 650 232 S790 276 860 258 S980 206 1060 222 S1160 256 1200 246 V440 H0Z" fill="url(#hill-far)"/>
<path d="M0 344 C90 336 150 304 250 312 S420 338 520 322 S690 290 780 304 S920 330 1010 312 S1140 288 1200 296 V450 H0Z" fill="url(#hill-near)"/>
${pylon(1090, 236, 0.95)}${pylon(1010, 262, 0.55)}
<path d="M1067 253 Q1036 278 996 272 M1113 253 Q1050 290 1024 272 M1115 253 Q1160 262 1200 244 M1067 253 Q1140 276 1200 256" stroke="#4f6b76" stroke-width="1.2" fill="none"/>
${bush("#3b7a55", "#5a9c66", ...TREES[0])}
<path d="M0 392 C260 372 520 384 760 380 S1090 372 1200 384 V540 H0Z" fill="url(#lawn)"/>
<path d="M0 470 C220 440 420 480 700 462 S1040 474 1200 446 V540 H0Z" fill="#2f6b3e" opacity="0.35"/>
<path d="M592 440 H704 L800 540 H560Z" fill="url(#drive)"/><path d="M584 474 H732 M572 506 H764" stroke="#9c958a" stroke-width="1.5" opacity="0.7"/>
<ellipse cx="520" cy="444" rx="240" ry="14" fill="#1f4a2e" opacity="0.45"/>
${bush("#2f7043", "#4f9958", ...TREES[1])}
<!-- house -->
<rect x="352" y="232" width="226" height="106" fill="url(#wall)"/><path d="M352 232 H578 V250 H352Z" fill="#cdbb9b"/><path d="M352 232 H374 V440 H352Z" fill="#d9cab0"/>
<rect x="352" y="332" width="240" height="108" fill="url(#wall)"/><rect x="352" y="332" width="240" height="7" fill="#c6b392"/><path d="M352 338 H374 V440 H352Z" fill="#d6c6aa"/>
<rect x="346" y="432" width="250" height="10" fill="#9c9184"/>
<rect x="520" y="250" width="58" height="84" fill="#a56a43"/><path d="M529 250 V334 M538 250 V334 M547 250 V334 M556 250 V334 M565 250 V334" stroke="#7f4c2e" stroke-width="2"/>
<rect x="388" y="260" width="112" height="60" rx="2" fill="#4a4038"/><rect x="392" y="264" width="104" height="52" fill="url(#glass)"/><path d="M404 316 L436 264 H454 L423 316Z" fill="#ffffff" opacity="0.28"/><path d="M427 264 V316" stroke="#4a4038" stroke-width="3"/><path d="M461 264 V316" stroke="#4a4038" stroke-width="3"/><rect x="385" y="320" width="118" height="5" fill="#fffaf0"/>
<rect x="388" y="354" width="100" height="64" rx="2" fill="#4a4038"/><rect x="392" y="358" width="92" height="56" fill="url(#glass)"/><path d="M403 414 L431 358 H447 L420 414Z" fill="#ffffff" opacity="0.28"/><path d="M438 358 V414" stroke="#4a4038" stroke-width="3"/><rect x="385" y="418" width="106" height="5" fill="#fffaf0"/>
<rect x="516" y="352" width="46" height="82" fill="#4a4038"/><rect x="520" y="356" width="27" height="78" fill="#8a4f2d"/><rect x="549" y="356" width="10" height="78" fill="url(#glass)"/><path d="M525 366 H542 M525 380 H542 M525 394 H542 M525 408 H542" stroke="#6b3a20" stroke-width="2"/><circle cx="543" cy="398" r="2.2" fill="#f2d28a"/>
<rect x="508" y="434" width="62" height="7" fill="#c9bfae"/>
<path d="M326 240 L382 152 H556 L606 240Z" fill="url(#roof)"/><path d="M326 240 L382 152 L390 152 L350 240Z" fill="#8d3825"/>
<path d="M382 163 H562 M378 174 H568 M374 185 H575 M369 196 H581 M365 207 H587 M361 218 H594 M357 229 H600" stroke="#8d3825" stroke-width="1.3" opacity="0.55"/>
<path d="M380 152 H558" stroke="#f0a98d" stroke-width="5" stroke-linecap="round"/><path d="M322 240 H610 V248 H322Z" fill="#6d3021"/>
${panels()}
<!-- porch and car -->
<rect x="592" y="338" width="122" height="102" fill="#8f836f"/><rect x="592" y="338" width="122" height="26" fill="#6f6555"/>
<ellipse cx="656" cy="438" rx="58" ry="6" fill="#3c372f" opacity="0.6"/><path d="M600 424 C599 408 606 402 620 400 C630 384 642 378 662 378 C682 378 692 386 700 400 C710 402 713 410 712 424 C712 430 708 432 704 432 H608 C603 432 600 430 600 424Z" fill="url(#car)"/><path d="M628 400 C636 388 644 384 656 384 V400Z M661 384 C676 384 684 390 691 400 H661Z" fill="#334a5c"/><path d="M602 414 H711" stroke="#8b97a3" stroke-width="1.5"/><rect x="601" y="408" width="9" height="5" rx="2" fill="#ffe9a8"/><rect x="704" y="408" width="8" height="5" rx="2" fill="#d2432f"/><g fill="#22272c"><circle cx="624" cy="431" r="10"/><circle cx="689" cy="431" r="10"/></g><g fill="#c3ccd4"><circle cx="624" cy="431" r="5"/><circle cx="689" cy="431" r="5"/></g>
<rect x="708" y="338" width="12" height="102" fill="#f7eedd"/><rect x="708" y="338" width="4" height="102" fill="#cfbf9f"/><rect x="588" y="338" width="10" height="102" fill="#e4d6bc"/>
<path d="M574 334 L606 288 H700 L734 334Z" fill="url(#roof)"/><path d="M596 303 H711 M586 318 H722" stroke="#8d3825" stroke-width="1.3" opacity="0.55"/><path d="M604 288 H702" stroke="#f0a98d" stroke-width="4" stroke-linecap="round"/><rect x="570" y="334" width="168" height="8" fill="#6d3021"/>
${bush("#2f7043", "#5aa55c", ...TREES[2])}
<g fill="#e84f6b">${circles("384 428 3.2,402 432 3.2,424 426 3.2,446 431 3.2,468 427 3.2,488 432 3.2,312 414 3.2,334 408 3.2")}</g>
<!-- pole and palms -->
<path d="M925 440 L928 196 H936 L940 440Z" fill="#b9bcbd"/><path d="M925 440 L928 196 H931 L930 440Z" fill="#8b9092"/><rect x="898" y="208" width="68" height="7" rx="2" fill="#6f7577"/><g fill="#e9eef0"><rect x="902" y="199" width="6" height="10" rx="2"/><rect x="929" y="187" width="6" height="10" rx="2"/><rect x="956" y="199" width="6" height="10" rx="2"/></g><path d="M959 200 Q1080 240 1200 196 M932 188 Q1070 226 1200 182 M905 200 Q1070 256 1200 210" stroke="#39464d" stroke-width="1.8" fill="none"/><ellipse cx="933" cy="441" rx="20" ry="5" fill="#1f4a2e" opacity="0.4"/>
${palm(262, 452, 214, -26, 1.05, "#2c7a45", "#4c9e53")}${palm(170, 470, 262, -30, 1.25, "#23693c", "#3f8f4a")}${palm(1062, 474, 226, 34, 1.2, "#23693c", "#3f8f4a")}
${bush("#1f5c38", "#3a8449", ...TREES[3])}${bush("#1f5c38", "#3a8449", ...TREES[4])}
<!-- light, and what shines through it -->
<rect data-p="light" width="1200" height="540"/><rect data-p="veil" width="1200" height="540"/>
<g data-p="moon"><circle cx="880" cy="104" r="110" fill="url(#moonlight)"/><path d="M890 72 A33 33 0 1 0 912 118 A27 27 0 0 1 890 72Z" fill="#f4efd9"/></g>
<g data-p="windows"><ellipse cx="444" cy="300" rx="130" ry="80" fill="url(#warm)"/><ellipse cx="438" cy="396" rx="120" ry="70" fill="url(#warm)"/><ellipse cx="654" cy="396" rx="100" ry="66" fill="url(#warm)"/><rect x="392" y="264" width="104" height="52" fill="#ffd98c"/><path d="M392 264 h15 q-4 31 -10 52 h-4Z M496 264 h-15 q4 31 10 52 h4Z" fill="#e9a95a"/><path d="M427 264 V316" stroke="#4a4038" stroke-width="3"/><path d="M461 264 V316" stroke="#4a4038" stroke-width="3"/><rect x="392" y="358" width="92" height="56" fill="#ffd98c"/><path d="M392 358 h13 q-4 34 -9 56 h-4Z M484 358 h-13 q4 34 9 56 h4Z" fill="#e9a95a"/><path d="M438 358 V414" stroke="#4a4038" stroke-width="3"/><rect x="549" y="356" width="10" height="78" fill="#ffd98c"/><circle cx="654" cy="346" r="4" fill="#fff1c9"/></g>
${DECORATIONS}
<!-- AFA flag -->
<ellipse cx="746" cy="447" rx="14" ry="4" fill="#1f4a2e" opacity="0.45"/><rect x="743" y="140" width="6" height="306" rx="3" fill="#dfe5e9"/><rect x="743" y="140" width="2.4" height="306" rx="1.2" fill="#98a3ac"/><circle data-p="knob" cx="746" cy="138" r="6.5"/>
<g data-p="flag" class="mast"><g class="flap" style="transform-origin: 743px 184px"><path data-p="flag-edge" d="M743 150 C716 138 694 164 664 152 C642 143 622 152 604 146 L618 183 L604 220 C622 226 642 217 664 226 C694 238 716 212 743 224Z" fill="url(#cloth)" stroke-width="2.5" stroke-linejoin="round"/><g data-p="flag-ink" text-anchor="middle" font-weight="700"><text x="683" y="192" font-size="36">AFA</text><text data-p="flag-text" x="683" y="211" font-size="15"></text></g></g></g>
<!-- power -->
<path d="${CABLE}" stroke="#2c373d" stroke-width="3" fill="none"/>
<g data-p="grid-dots" fill="none" hidden>${dots(CABLE, 15, 8)}${dots(INLET, 15, 8)}</g>
<g data-p="solar-dots" fill="none" hidden>${dots(FROM_ROOF, 14, 7, ` stroke="#ffc94d"`, ` stroke="#ffd75e"`)}</g>
<!-- meter -->
<g data-p="alarm" hidden><circle cx="800" cy="338" r="92" fill="url(#alarm)" opacity="0.7"/></g>
<g fill="none" stroke="#ff2a2a" stroke-width="7"><circle class="ping" cx="800" cy="338" r="54"/><circle class="ping late" cx="800" cy="338" r="54"/></g>
<ellipse cx="800" cy="445" rx="26" ry="6" fill="#1f4a2e" opacity="0.45"/><rect x="793" y="376" width="14" height="68" fill="#515c65"/><rect x="793" y="376" width="5" height="68" fill="#3a434a"/><circle data-p="rim" cx="800" cy="338" r="52"/><circle data-p="face" cx="800" cy="338" r="47"/>
<circle data-p="track" cx="800" cy="338" r="39" fill="none" stroke-width="8"/><circle data-p="ring" class="ring" cx="800" cy="338" r="39" fill="none" stroke-width="8" stroke-linecap="round" pathLength="100" stroke-dasharray="0 100" transform="rotate(-90 800 338)"/>
<g text-anchor="middle"><text data-p="usage" x="800" y="342" font-size="25" font-weight="700" fill="#ffffff"></text><text data-p="limit" x="800" y="358" font-size="12.5" font-weight="600"></text></g>
<g data-p="rain" hidden><g fill="#c4dbe6" opacity="0.45">${ellipses("640 512 54 7,446 496 42 5,884 504 48 6")}</g>${drops(RAIN, 1.8, 0.6, "rain")}${drops(RAIN_FAR, 1.2, 0.4, "rain-far")}</g>
<rect class="glow" width="1200" height="540" fill="url(#danger)"/>
<g data-p="birds" hidden><path class="drift" d="M430 118 q8 -9 14 0 q7 -9 14 0 M480 96 q7 -8 12 0 q6 -8 12 0 M512 126 q6 -7 11 0 q5 -7 11 0" stroke="#22394a" stroke-width="2.2" fill="none" stroke-linecap="round"/></g>
</svg></div>`;
}

/**
 * Styles of the drawing. On an element around it, these classes work:
 * `breathing` runs the red once (3 s), here and on a card's own `.glow` layer; it only makes sense over the limit.
 * `paused` holds everything where it is. `still` stops all movement and the red, as prefers-reduced-motion does.
 */
export const SCENE_CSS = `
.scene { container-type: inline-size; }
/* The last height keeps the meter and the whole house in view on a very narrow card. */
.scene svg { display: block; width: 100%; height: 360px; height: clamp(min(360px, 96cqw), 45cqw, 554px); }
.scene [hidden] { display: none; }
.scene .cloud { fill: var(--cloud); }
.scene .shade { fill: var(--shade); }
.scene .halo stop { stop-color: var(--halo); }
.scene .cloth { stop-color: var(--cloth); }
.scene .fold { stop-color: var(--fold); }
.scene .twinkle { animation: twinkle 3s ease-in-out infinite alternate; }
.scene .drift { animation: drift 26s ease-in-out infinite alternate; }
.scene .drift-slow { animation: drift 38s ease-in-out infinite alternate-reverse; }
.scene .bolt { opacity: 0; animation: bolt 6s linear infinite; }
.scene .shine { opacity: .22; animation: shine 5s ease-in-out infinite; }
.scene .sway { animation: sway var(--sway, 6s) ease-in-out infinite alternate; }
.scene .flame { animation: flame .5s ease-in-out infinite alternate; }
.scene .flutter { animation: flutter 1.8s ease-in-out infinite alternate; }
.scene .flap { animation: flutter 1.1s ease-in-out infinite alternate; }
.scene .mast {
  transform: translateY(var(--mast, 215px)); opacity: var(--shown, 0);
  transition: transform 1.4s cubic-bezier(.3, 1.25, .5, 1), opacity .5s;
}
.scene .dots {
  stroke-dasharray: 0 26; stroke-linecap: round;
  animation: flow var(--seconds, 1.2s) linear infinite var(--direction, normal);
}
.scene .ring { transition: stroke-dasharray .8s, stroke .4s; }
.scene .rain { animation: fall 1s linear infinite; }
.scene .rain-far { animation: fall 1.5s linear infinite; }
.scene .ping { opacity: 0; transform-origin: 800px 338px; }
.glow { opacity: 0; }
.breathing .ping { animation: ping 1.2s ease-out 2; }
.breathing .late { animation-delay: .6s; }
.breathing .glow { animation: glow 3s ease-in-out 1; }
.paused .scene *, .paused .glow { animation-play-state: paused !important; }
.still .scene *, .still .glow { animation: none !important; transition: none !important; }
@media (prefers-reduced-motion: reduce) {
  .scene *, .glow { animation: none !important; transition: none !important; }
}
@keyframes twinkle { from { opacity: .25; } to { opacity: 1; } }
@keyframes drift { from { transform: translateX(-26px); } to { transform: translateX(30px); } }
@keyframes bolt { 0%, 91% { opacity: 0; } 92% { opacity: 1; } 94% { opacity: .2; } 95% { opacity: 1; } 98%, 100% { opacity: 0; } }
@keyframes shine { 0%, 60% { opacity: 0; } 75% { opacity: .4; } 100% { opacity: 0; } }
@keyframes sway { from { transform: rotate(-1.6deg); } to { transform: rotate(2deg); } }
@keyframes flame { from { transform: scale(.9, .86); } to { transform: scale(1.05, 1.12); } }
@keyframes flutter { from { transform: skewY(-3deg); } to { transform: skewY(3deg); } }
@keyframes flow { from { stroke-dashoffset: 26; } to { stroke-dashoffset: 0; } }
@keyframes fall { to { transform: translate(-151px, 540px); } }
@keyframes ping { from { transform: scale(1); opacity: .9; } to { transform: scale(2.1); opacity: 0; } }
@keyframes glow {
  0% { opacity: 0; } 18% { opacity: 1; } 36% { opacity: .3; } 54% { opacity: 1; }
  72% { opacity: .3; } 84% { opacity: .75; } 100% { opacity: 0; }
}
`;

// ---- the two together ----

/** Put a view in the drawing under `root`. The elements stay, so running animations go on. */
export function paint(root, view) {
  const part = (name) => root.querySelector(`[data-p="${name}"]`);
  const set = (name, attributes) => {
    const node = part(name);
    for (const [key, value] of Object.entries(attributes)) {
      // Chromium starts the ring's transition again even when the same value is set.
      if (node.getAttribute(key) !== String(value)) node.setAttribute(key, value);
    }
  };
  const style = (name, values) => {
    const node = part(name);
    for (const [key, value] of Object.entries(values)) node.style.setProperty(key, value);
  };
  // `hidden` as an attribute: SVG elements have no property for it.
  const show = (name, shown) => part(name).toggleAttribute("hidden", !shown);
  const fade = (name, opacity) => {
    show(name, opacity > 0);
    set(name, { opacity });
  };
  const write = (name, text) => {
    const node = part(name);
    if (node.textContent !== text) node.textContent = text;
  };
  const { sun, clouds, light, veil, gridDots, flag, meter } = view;

  write("title", view.title);
  style("scene", {
    "--halo": sun.halo, "--cloud": clouds.colour, "--shade": clouds.shade, "--sway": `${view.sway}s`,
    "--cloth": flag.cloth[0], "--fold": flag.cloth[1],
  });
  view.sky.forEach((colour, i) => set(`sky-${i}`, { "stop-color": colour }));
  fade("stars", view.stars);
  fade("sun", sun.opacity);
  set("sun", { transform: `translate(${sun.x} ${sun.y})` });
  set("sun-disc", { r: sun.radius, fill: sun.colour });
  fade("moon", view.moon);
  show("few-clouds", clouds.few);
  show("many-clouds", clouds.many);
  for (const name of ["bolt", "rain", "birds", "panels", "shine"]) show(name, view[name]);
  set("light", { fill: light.colour, opacity: light.opacity });
  set("veil", { fill: veil.colour, opacity: veil.opacity });
  fade("windows", view.windows);
  for (const name of ["raya", "cny", "dee", "mer"]) show(name, view.decoration === name);

  show("solar-dots", view.solarDots);
  show("grid-dots", gridDots);
  if (gridDots) {
    set("grid-dots", { stroke: gridDots.colour });
    style("grid-dots", { "--seconds": `${gridDots.seconds}s`, "--direction": gridDots.out ? "reverse" : "normal" });
  }

  style("flag", { "--mast": `${flag.mast}px`, "--shown": flag.shown });
  set("flag-edge", { stroke: flag.edge });
  set("flag-ink", { fill: flag.ink });
  write("flag-text", flag.text);
  set("knob", { fill: flag.knob });

  show("alarm", view.over);
  set("rim", { fill: meter.rim });
  set("face", { fill: meter.face });
  set("track", { stroke: meter.track });
  // At 0 the round end of the line would still show as a dot.
  set("ring", { stroke: meter.ring, "stroke-dasharray": `${meter.full} 100`, opacity: meter.full > 0 ? 1 : 0 });
  write("usage", meter.usage);
  write("limit", meter.limit);
  set("limit", { fill: meter.ink });
}
