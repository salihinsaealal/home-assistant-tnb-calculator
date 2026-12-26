// Words, numbers and states of the TNB Calculator cards. No browser needed; tested with node --test.
// Text is plain: whoever puts it in HTML must escape it. Bills are not calculated here.

const UNKNOWN = "—";
const WATTS = { W: 1, kW: 1000 };
const MONTHS = ["January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December"];
const WEATHER = {
  cloudy: "cloudy", "windy-variant": "cloudy",
  rainy: "rain", pouring: "rain", lightning: "rain", "lightning-rainy": "rain",
  hail: "rain", snowy: "rain", "snowy-rainy": "rain",
  fog: "haze",
};
const DECORATIONS = [
  ["raya", /hari raya/i],
  ["cny", /chinese.*new year/i],
  ["dee", /deepavali|diwali/i],
  ["mer", /national day|malaysia day|merdeka/i],
];

const known = (v) => typeof v === "number" && Number.isFinite(v);
// Up to one decimal. Rounded up, so that a little over or left never reads as 0.
const amount = (kwh) => Math.ceil(Math.round(kwh * 1e6) / 1e5) / 10;
const used = (kwh) => Math.round(kwh * 10) / 10;

export function money(value) {
  if (!known(value)) return UNKNOWN;
  const text = Math.abs(value).toFixed(2);
  return `${value < 0 && text !== "0.00" ? "-" : ""}RM${text}`;
}

/** A power sensor's reading in W, or null when it cannot be told. */
export function watts(state) {
  const factor = WATTS[state?.attributes?.unit_of_measurement];
  const text = String(state?.state ?? "").trim();
  const value = text === "" ? NaN : Number(text) * factor;
  return Number.isFinite(value) ? value : null;
}

/** Live power in W. `grid` is positive when buying, and null is unknown. */
export function flow({ data, settings, states }) {
  let grid = watts(states[settings.grid_power]);
  if (grid !== null && settings.grid_power_reversed) grid = 0 - grid;
  let solar = data.solar ? watts(states[settings.solar_power]) : null;
  if (solar !== null) solar = Math.max(0, solar); // Inverters can report a little below 0 at night.
  let home = null;
  if (grid !== null) {
    // The two sensors do not report at the same moment, so the sum can dip below 0.
    if (data.solar) home = solar === null ? null : Math.max(0, grid + solar);
    else if (grid >= 0) home = grid;
  }
  const whole = Math.round(grid ?? 0);
  return { grid, solar, home, dir: whole > 0 ? "in" : whole < 0 ? "out" : null };
}

/** Weekday and hour of a time in Home Assistant's time zone, not the browser's. */
function local(date, timeZone) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat("en-US", {
    timeZone, hourCycle: "h23", weekday: "short", hour: "numeric", minute: "numeric", second: "numeric",
  }).formatToParts(date).map((p) => [p.type, p.value]));
  return { day: parts.weekday, hour: Number(parts.hour) + Number(parts.minute) / 60 + Number(parts.second) / 3600 };
}

/** The time on the drawing's clock, where the sun rises at 7 and sets at 19.3. */
export function sceneHour(now, sun, timeZone) {
  const hourOf = (text) => {
    const date = new Date(typeof text === "string" ? text : NaN);
    return Number.isNaN(date.getTime()) ? null : local(date, timeZone).hour;
  };
  const t = local(now, timeZone).hour;
  // These are the next rising and setting, maybe tomorrow's: only the time of day counts.
  const rise = hourOf(sun?.attributes?.next_rising);
  const set = hourOf(sun?.attributes?.next_setting);
  if (rise === null || set === null || set <= rise) return t;
  if (t >= rise && t <= set) return 7 + 12.3 * (t - rise) / (set - rise);
  return (19.3 + 11.7 * ((t - set + 24) % 24) / (24 - (set - rise))) % 24;
}

export function weatherKind(condition) {
  return Object.hasOwn(WEATHER, condition) ? WEATHER[condition] : "clear";
}

export function decoration(name) {
  return DECORATIONS.find(([, pattern]) => pattern.test(name ?? ""))?.[0] ?? "";
}

/** Why the rate is what it is now. The data says whether it is the peak; the clock only says until when. */
function why(data, now, timeZone) {
  if (data.free_day === "holiday") return `${data.holiday || "public holiday"}, off-peak all day`;
  if (data.free_day === "weekend") return "weekend, off-peak all day";
  if (data.peak_now) return "peak until 10 PM";
  const { day, hour } = local(now, timeZone);
  if (hour < 14) return "off-peak until 2 PM";
  // In peak hours the data is older than the clock.
  if (hour < 22) return "off-peak now";
  return day === "Fri" ? "off-peak all weekend" : "off-peak until 2 PM tomorrow";
}

/** The two lines over the house. */
export function headline(data, flow, now, timeZone) {
  const { grid, dir } = flow;
  const reason = data.tou ? why(data, now, timeZone) : "";
  if (grid === null) {
    if (!data.tou) return { title: "This month", line: `${used(data.usage)} kWh used so far` };
    return {
      title: data.peak_now ? "Peak rate now" : "Off-peak now",
      line: reason[0].toUpperCase() + reason.slice(1),
    };
  }
  const power = `${Math.abs(Math.round(grid)).toLocaleString("en-US")} W`;
  const then = reason && `, ${reason}`;
  if (dir === null) return { title: "Not using the grid", line: data.tou ? power + then : `${power} from TNB` };
  if (dir === "out") {
    return { title: data.export ? "Selling to TNB" : "Sending out", line: `${power} going out${then}` };
  }
  const buying = data.peak_now ? "Buying at the peak rate" : "Buying off-peak";
  return { title: data.tou ? buying : "Buying from TNB", line: `${power} coming in${then}` };
}

/** Where usage stands against the limit. `label` is the flag's text, and empty well below it. */
export function limitText(data) {
  const { usage, over, near, extra } = data;
  const limit = data.limit.value;
  if (over) {
    // Over, but nothing to pay: a cycle over two months with different limits.
    const cost = extra ? `: ${extra > 0 ? "+" : ""}${money(extra)} on this bill` : "";
    return {
      title: `${amount(usage - limit)} kWh over the limit`,
      line: `AFA now applies to all ${used(usage)} kWh, plus the retail charge and service tax.`,
      label: `AFA limit passed${cost}`,
      flag: "over",
    };
  }
  const left = amount(Math.max(0, limit - usage));
  const title = left === 0 ? "Exactly at the limit" : near ? `${left} kWh before the limit` : "Below the limit";
  return {
    title,
    line: near
      ? `Above ${limit} kWh, AFA applies to everything you used, plus the retail charge and service tax.`
      : `${left} kWh left before AFA, the retail charge and service tax start.`,
    label: near ? `${left} kWh left` : "",
    flag: near ? "near" : "none",
  };
}

/** "today" next to the data's own date, or else "on 5 December". Both times carry Home Assistant's offset. */
function when(time, updated) {
  if (time.slice(0, 10) === updated.slice(0, 10)) return "today";
  const [, month, day] = time.slice(0, 10).split("-").map(Number);
  return `on ${day} ${MONTHS[month - 1]}`;
}

/** The AFA rate and where it comes from. */
export function afaText(data) {
  const { rate, source, tnb_rate: tnb, last_checked: checked } = data.afa;
  const fixed = (v) => (known(v) ? v.toFixed(4) : UNKNOWN);
  const since = checked ? `, checked ${when(checked, data.updated)}` : "";
  const own = source === "manual";
  const lines = {
    manual: known(tnb) ? `Your own rate. TNB's is ${fixed(tnb)}.` : "Your own rate.",
    tnb: `From TNB${since}.`,
    link: `From your link${since}.`,
    webhook: "Set by your webhook.",
    built_in: "The rate known when this version was released.",
  };
  return { value: fixed(rate), line: lines[source] ?? "", own };
}

/** The bill, line by line. `hot` marks what passing the limit costs. */
export function billRows(data) {
  const bill = data.bill;
  const row = (name, value, cost = false) => ({ name, value, hot: cost && data.over && value > 0 });
  // After the export sensor is removed, the running cycle's credit still counts, so it keeps a line.
  const credit = data.export ? "Solar credit" : bill.solar_credit ? "Credit from earlier this cycle" : null;
  return [
    row("Energy", bill.energy),
    row("Capacity and network", bill.capacity_network),
    row("Efficiency rebate", bill.incentive),
    ...(credit ? [row(credit, bill.solar_credit)] : []),
    row("KWTBB", bill.kwtbb),
    row("AFA", bill.afa, true),
    row("Retail charge", bill.retail, true),
    row("Service tax", bill.service_tax, true),
  ];
}

/** When the red breathes: at first sight above the limit and when the limit is passed, never on an update. */
export class Breath {
  #done = false;

  /** The card was put on the page again. */
  load() {
    this.#done = false;
  }

  /** True when the red must start now. */
  over(isOver, isVisible) {
    if (!isOver) this.#done = false;
    if (!isOver || !isVisible || this.#done) return false;
    this.#done = true;
    return true;
  }
}
