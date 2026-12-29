// Words, numbers and states of the TNB Calculator cards. No browser needed; tested with node --test.
// Text is plain: whoever puts it in HTML must escape it. Bills are not calculated here.

export const VERSION = "5.0.2"; // Checked by tnb-cards.js.
const UNKNOWN = "—";
const DIP = 50; // In W.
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
/** Energy used, up to one decimal. */
export const kwhText = (kwh) => String(Math.round(kwh * 10) / 10);
/** " 2025" when a date is not of this year, which is the one of `updated`. */
const otherYear = (iso, updated) => (iso.slice(0, 4) === updated.slice(0, 4) ? "" : ` ${iso.slice(0, 4)}`);

export function money(value) {
  if (!known(value)) return UNKNOWN;
  const text = Math.abs(value).toFixed(2);
  return `${value < 0 && text !== "0.00" ? "-" : ""}RM${text}`;
}

/** Power without its direction. */
export function powerText(value) {
  return known(value) ? `${Math.abs(Math.round(value)).toLocaleString("en-US")} W` : UNKNOWN;
}

/** "5 December", of a date or a time in ISO form. */
export function dateText(iso) {
  const [, month, day] = iso.slice(0, 10).split("-").map(Number);
  return `${day} ${MONTHS[month - 1]}`;
}

/** "3:05 PM", of a time in ISO form. It carries Home Assistant's offset, so its own hour is the one to show. */
function clockText(iso) {
  const [hour, minute] = iso.slice(11, 16).split(":");
  return `${hour % 12 || 12}:${minute} ${hour < 12 ? "AM" : "PM"}`;
}

/** The dates of a cycle: "1 to 31 December", "20 December to 19 January". */
export function cycleText({ start, end }) {
  const from = start.slice(0, 7) === end.slice(0, 7) ? Number(start.slice(8, 10)) : dateText(start);
  return `${from} to ${dateText(end)}`;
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
    // The two sensors do not report at the same moment, so the sum can dip below 0. Far below, one is wrong.
    if (data.solar) home = solar === null || grid + solar < -DIP ? null : Math.max(0, grid + solar);
    else if (grid >= 0) home = grid;
  }
  const whole = Math.round(grid ?? 0);
  return { grid, solar, home, dir: whole > 0 ? "in" : whole < 0 ? "out" : null };
}

const SOLAR_FROM = 40; // In W. Less is what an inverter reports at dusk.

/**
 * What runs through each cable: null when nothing does or nobody can be certain, else
 * `power` in W (0 when it runs but is not known), `gold` the share that is from the roof, `tnb` the colour of the
 * rest, `back` when it runs from TNB to the house, and `hot` when it is bought above the AFA limit.
 * `flow` is from flow(), `peak` from isPeak().
 */
export function cables({ grid, solar, home, dir }, { solar: has, peak, over }) {
  const tnb = has || dir !== "out" ? (peak === null ? "grey" : peak ? "orange" : "blue") : "grey";
  const sold = dir === "out" ? -grid : 0, bought = dir === "in" ? grid : 0, hot = Boolean(over && bought);
  const cable = (power, gold, back = false, isHot = false) => ({ power, gold, tnb, back, hot: isHot });
  // Only the roof can give what is sold, whatever its sensor says.
  const roof = has && sold ? Math.max(solar ?? 0, sold) : has && solar >= SOLAR_FROM ? solar : 0;
  let house = null;
  if (home) house = cable(home, sold ? 1 : roof ? Math.min(1, solar / home) : 0, false, hot);
  else if (home === null && has && sold) house = cable(0, 1);
  else if (home === null && bought) house = cable(bought, 0, false, hot);
  return {
    solar: roof ? cable(roof, 1) : null,
    home: house,
    grid: sold ? cable(sold, has ? 1 : 0) : bought ? cable(bought, 0, true, hot) : null,
  };
}

/** Date, weekday and hour of a time in Home Assistant's time zone, not the browser's. */
function local(date, timeZone) {
  const parts = Object.fromEntries(new Intl.DateTimeFormat("en-US", {
    timeZone, hourCycle: "h23", weekday: "short", year: "numeric", month: "2-digit", day: "2-digit", hour: "numeric", minute: "numeric", second: "numeric",
  }).formatToParts(date).map((p) => [p.type, p.value]));
  return { date: `${parts.year}-${parts.month}-${parts.day}`, day: parts.weekday, hour: Number(parts.hour) + Number(parts.minute) / 60 + Number(parts.second) / 3600 };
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

/** The two readings of the clock that matter, and whether the data is of this day. */
function moment(data, now, timeZone) {
  const { date, day, hour } = local(now, timeZone);
  return { day, hour, between: hour >= 14 && hour < 22, today: data.updated.slice(0, 10) === date };
}

/**
 * Whether it is the peak now, or null when nobody knows. The clock says it: the data can be some minutes old.
 * From the data comes only whether its day has a peak. About another day it says nothing.
 */
export function isPeak(data, now, timeZone) {
  const { between, today } = moment(data, now, timeZone);
  if (!data.tou || !between) return false;
  return today ? !data.free_day : null;
}

/** Why the rate is what it is now. */
function why(data, now, timeZone) {
  const { day, hour, today } = moment(data, now, timeZone), peak = isPeak(data, now, timeZone);
  if (peak === null) return "rate not known yet";
  if (!today) return "off-peak now";
  if (data.free_day === "holiday") return `${data.holiday || "public holiday"}, off-peak all day`;
  if (data.free_day === "weekend") return "weekend, off-peak all day";
  if (peak) return "peak until 10 PM";
  if (hour < 14) return "off-peak until 2 PM";
  return day === "Fri" ? "off-peak all weekend" : "off-peak overnight";
}

/** The holiday of today, or null. Data of another day does not know it. */
export const holidayNow = (data, now, timeZone) => (moment(data, now, timeZone).today ? data.holiday : null);

/** The price of energy now, in RM per kWh, or null. */
export function rateNow(data, now, timeZone) {
  const { now: last, peak: high, offpeak: low } = data.rates, peak = isPeak(data, now, timeZone);
  if (!data.tou || peak === data.peak_now) return last;
  return (peak === null ? null : peak ? high : low) ?? null;
}

const capital = (text) => text[0].toUpperCase() + text.slice(1);

/** Today's peak and off-peak: what is now, how far the day has gone in %, and what 2 PM to 10 PM is. */
export function ratesToday(data, now, timeZone) {
  const { hour, today } = moment(data, now, timeZone);
  return {
    line: isPeak(data, now, timeZone) === null ? "Not updated today yet" : capital(why(data, now, timeZone)),
    now: Math.round(hour / 24 * 1000) / 10,
    middle: !today ? "unknown" : data.free_day ? "off-peak" : "peak",
  };
}

/** The two lines over the house. */
export function headline(data, flow, now, timeZone) {
  const { grid, dir } = flow;
  const reason = data.tou ? why(data, now, timeZone) : "", peak = isPeak(data, now, timeZone);
  if (grid === null) {
    if (!data.tou) {
      const used = uncounted(data) ? "No usage counted yet" : `${usageText(data)} kWh ${silent(data, "import") ? "counted" : "used"} so far`;
      return { title: cycleText(data.cycle), line: used };
    }
    const title = peak === null ? "Rate not known yet" : peak ? "Peak rate now" : "Off-peak now", { line } = ratesToday(data, now, timeZone);
    return { title, line: line === title ? "" : line };
  }
  const power = powerText(grid);
  const then = reason && `, ${reason}`;
  if (dir === null) return { title: "Not using the grid", line: data.tou ? power + then : `${power} from TNB` };
  if (dir === "out") {
    return { title: data.export ? "Selling to TNB" : "Sending out", line: `${power} going out${then}` };
  }
  const buying = !data.tou || peak === null ? "Buying from TNB" : peak ? "Buying at the peak rate" : "Buying off-peak";
  return { title: buying, line: `${power} coming in${then}` };
}

// ---- meters that give no reading ----

const silent = (data, name) => data.meters?.[name]?.ok === false;

/** Nothing is counted in this cycle because the meter is silent. Then 0 is not the usage: nobody knows it. */
export const uncounted = (data) => silent(data, "import") && data.usage === 0;
const unsent = (data) => silent(data, "export") && !data.nem?.exported;

/** Which of the meters in `names` give no reading, since when, and what that means. "" when all do. */
export function silentText(data, names) {
  const groups = new Map();
  for (const name of names.filter((n) => silent(data, n))) {
    const { since } = data.meters[name], today = since?.slice(0, 10) === data.updated.slice(0, 10);
    const from = !since ? "" : today ? clockText(since) : dateText(since) + otherYear(since, data.updated);
    groups.set(from, [...(groups.get(from) ?? []), name]);
  }
  return [...groups].map(([from, group]) => {
    const both = group.length > 1, what = both ? "Usage and energy sent" : group[0] === "import" ? "Usage" : "Energy sent";
    const meter = `The ${group.join(" and ")} meter${both ? "s" : ""}`;
    return from
      ? `${meter} ${both ? "have" : "has"} given no reading since ${from}. ${what} since then ${both ? "are" : "is"} not counted yet.`
      : `${meter} ${both ? "give" : "gives"} no reading. ${what} ${both ? "are" : "is"} not counted until ${both ? "they do" : "it does"}.`;
  }).join(" ");
}

/** The usage of this cycle. Just over the limit it does not read as the limit itself. */
export function usageText(data) {
  if (uncounted(data)) return UNKNOWN;
  return data.over && Math.round(data.usage) === data.limit.value ? String(amount(data.usage)) : kwhText(data.usage);
}

/** The bill so far. */
export const totalText = (data) => money(uncounted(data) ? null : data.bill.total);

/** The energy sent to TNB in this cycle, and the credit for it. */
export function solarTexts(data) {
  const none = unsent(data);
  return {
    sent: none ? UNKNOWN : energyText(data.nem.exported),
    // On the bill it is a line below zero. Here the name says that it is a credit.
    credit: money(none || uncounted(data) ? null : 0 - data.bill.solar_credit),
    // What this bill leaves over is part of it, so it is as unknown as the bill.
    balance: uncounted(data) ? UNKNOWN : energyText(data.nem.balance),
  };
}

const CREDIT = ({ export: exports }) => (exports ? "solar credit" : "credit");

/** Where usage stands against the limit. `label` is the flag's text, and empty well below it. */
export function limitText(data) {
  const { usage, over, near, extra } = data;
  const limit = data.limit.value;
  const unknown = silent(data, "import");
  if (over) {
    // Over, but nothing extra to pay, as when an AFA rebate cancels the other charges.
    // The credit can cover a part of it, and then this is not what the bill goes up by.
    const cost = extra ? `: ${extra > 0 ? "+" : ""}${money(extra)} ${data.extra_paid === false ? `before ${CREDIT(data)}` : "on this bill"}` : "";
    const more = `${amount(usage - limit)} kWh over the limit`;
    return {
      title: unknown ? `At least ${more}` : more,
      line: "AFA, the retail charge and service tax now apply.",
      label: `AFA limit passed${cost}`,
      flag: "over",
    };
  }
  if (unknown) {
    const counted = usage ? `${usageText(data)} kWh is counted so far, and the limit is ${limit} kWh. The real usage can be higher.`
      : `No usage is counted yet in this cycle. The limit is ${limit} kWh.`;
    return { title: "Not known right now", line: counted, label: "", flag: "none" };
  }
  const left = amount(Math.max(0, limit - usage));
  const title = left === 0 ? "Exactly at the limit" : near ? `${left} kWh before the limit` : "Below the limit";
  return {
    title,
    line: extra
      // In a cycle over a month end, each month has its own limit.
      ? "AFA, the retail charge and service tax on this bill are for the earlier month of this cycle, which had a lower limit."
      : near ? `Above ${limit} kWh, AFA, the retail charge and service tax apply.`
      : `${left} kWh left before AFA, the retail charge and service tax start.`,
    label: near ? `${left} kWh left` : "",
    flag: near ? "near" : "none",
  };
}

const MARK = 80; // Where the limit is on a bar, in %. So going over it still shows.

/** The widths of a usage bar in %: up to the limit, and past it. */
export function limitBar(data) {
  const { usage, over, limit: { value } } = data;
  const all = value > 0 ? Math.min(100, usage / value * MARK) : usage > 0 ? 100 : 0, used = Math.min(all, MARK);
  const { flag } = limitText(data), round = (v) => Math.round(v * 10) / 10;
  return { used: round(used), past: over ? round(all - used) : 0, near: flag === "near", known: !uncounted(data) };
}

/** The few words beside the meter in the picture, or null. */
export function limitTag(data) {
  const { flag } = limitText(data);
  if (flag === "over") return { text: "AFA applies", near: false };
  if (flag !== "near") return null;
  const left = amount(Math.max(0, data.limit.value - data.usage));
  return { text: left ? `${left} kWh to AFA` : "At the limit", near: true };
}

/** The limit and how long it stays. */
export function limitSpan({ limit, updated }) {
  const { value, until, confirmed } = limit;
  if (!confirmed) return `${value} kWh, not confirmed yet`;
  if (!until) return `${value} kWh`;
  return `${value} kWh until ${dateText(until)}${otherYear(until, updated)}`;
}

/** "today" next to the data's own date, or else "on 5 December". Both times carry Home Assistant's offset. */
function when(time, updated) {
  if (time.slice(0, 10) === updated.slice(0, 10)) return "today";
  return `on ${dateText(time)}${otherYear(time, updated)}`;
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

/** A typed AFA rate as { value }, or { problem } in words. */
function readRate(text) {
  // Phones type a long minus, and a comma can be the decimal sign.
  const typed = text.trim().replace(/^[\u2212\u2013]/, "-").replace(",", ".");
  if (!typed) return { problem: "Type a rate first, e.g. 0.0379." };
  if (!/^[+-]?(\d+\.?\d*|\.\d+)$/.test(typed)) return { problem: "This is not a number. Type a rate like 0.0379." };
  const value = Number(typed) + 0; // Without the minus of -0.
  if (Math.abs(value) > 1) return { problem: "The rate must be from -1 to 1. It is in RM per kWh, so 3.79 sen is 0.0379." };
  // Not rounded: the rate that is sent is the one that was typed.
  if (/\.\d{4}\d*[1-9]/.test(typed)) return { problem: "Use at most 4 decimals, e.g. 0.0379." };
  return { value };
}

/** The AFA rate in a typed text, in RM per kWh, or null. */
export const parseRate = (text) => readRate(text).value ?? null;

/** Why a typed text is not a rate, or "". */
export const rateProblem = (text) => readRate(text).problem ?? "";

/** The bill, line by line. `kind` is "charge", "rebate", "credit", or "extra" for what passing the limit costs. */
export function billRows(data) {
  const nothing = Object.fromEntries(Object.keys(data.bill).map((key) => [key, null]));
  const bill = uncounted(data) ? nothing : unsent(data) ? { ...data.bill, solar_credit: null } : data.bill;
  const row = (name, value, kind = "charge") => ({ name, value, kind: value < 0 && kind !== "credit" ? "rebate" : kind });
  const extra = (name, value) => row(name, value, data.over && value > 0 ? "extra" : "charge");
  // After the export sensor is removed, the running cycle's credit still counts, so it keeps a line.
  const credit = data.export ? "Solar credit" : data.bill.solar_credit ? "Credit from earlier this cycle" : null;
  return [
    row("Energy", bill.energy),
    row("Capacity and network", bill.capacity_network),
    row("Efficiency rebate", bill.incentive),
    ...(credit ? [row(credit, bill.solar_credit, "credit")] : []),
    row("KWTBB", bill.kwtbb),
    extra("AFA", bill.afa),
    extra("Retail charge", bill.retail),
    extra("Service tax", bill.service_tax),
  ];
}

/** What passing the limit does to this bill. Empty when it does nothing. */
export function billNote(data) {
  const { over, extra } = data, charges = "AFA, retail charge and service tax";
  const before = data.extra_paid === false ? ` before ${CREDIT(data)}` : "";
  if (extra) return `${charges} ${extra > 0 ? "add" : "take off"} ${money(Math.abs(extra))}${before}.`;
  return over || silent(data, "import") ? "" : `${charges} are RM0 up to the limit.`;
}

// ---- history ----

const DAY = 86400000;

/** The date of a moment in Home Assistant's time zone. */
export const dayOf = (date, timeZone) => local(date, timeZone).date;

/**
 * The daily rows of one entity's statistics as { "2026-12-15": kWh }. Days without a number are left out.
 * NaN is a change below 0: the meter was corrected or replaced, and nobody knows the usage.
 */
export function dailyKwh(rows, timeZone) {
  const days = {};
  for (const { start, change } of rows ?? []) {
    if (!known(change)) continue;
    // Less than a meter counts is only rounding.
    days[dayOf(new Date(start), timeZone)] = Math.abs(change) < 0.001 ? 0 : change < 0 ? NaN : change;
  }
  return days;
}

/** The date `days` after a date. In UTC, where every day has 24 hours. */
export const addDays = (iso, days) => new Date(Date.parse(iso) + days * DAY).toISOString().slice(0, 10);

/** Each day from `from` to `to`. `statistics` holds dailyKwh() of import and export; null is no data. */
export function dayBars(statistics, from, to) {
  const days = [];
  for (let day = from; day <= to; day = addDays(day, 1)) {
    days.push({ day, import: statistics.import?.[day] ?? null, export: statistics.export?.[day] ?? null });
  }
  return days;
}

/** Energy with its unit. A little is not nothing. */
export function energyText(kwh) {
  if (!known(kwh)) return "not known";
  return kwh > 0 && kwh < 0.05 ? "less than 0.1 kWh" : `${kwhText(kwh)} kWh`;
}

/** The name of a day. `open`: its numbers were asked for before it was over. */
export const dayName = (day, today, open) => (day === today ? "Today" : dateText(day)) + (open ? ", so far" : "");

export const AFTER_GAP = "This may include energy of the days before it.";

/**
 * Whether a day may hold the usage of the days before it: they have none, and the meter was there already.
 * While a meter is offline the statistics have no rows, or say 0, and all of it comes on the day it is back.
 * `before` tells that there are statistics from before the first of `bars`.
 */
export function afterGap(bars, index, before = false) {
  return bars[index].import > 0 && index > 0 && !(bars[index - 1].import > 0) && (before || bars.slice(0, index).some((bar) => bar.import !== null));
}

/**
 * Both ways of a day in words; "" says nothing about export. A 0 from TNB is not called no usage:
 * the statistics also say 0 while the meter is offline. To TNB it is normal, but not on a day that may be such a one.
 */
export function dayWords(bar, { open, exports }) {
  const { import: used, export: sent } = bar, out = exports && (sent > 0 || used > 0);
  const none = open ? (out ? "no usage recorded yet" : "nothing recorded yet") : "no usage recorded";
  return { import: used === null ? "no data" : used === 0 ? none : energyText(used), export: out ? energyText(sent) : "" };
}

/** The name over a day's numbers. Without any number there is nothing "so far" either. */
export const dayTitle = (bar, about) =>
  dayName(bar.day, about.today, about.open && (known(bar.import) || dayWords(bar, about).export !== ""));

/** A day in words. `after` is afterGap(). */
export function dayText(bar, about) {
  const words = dayWords(bar, about), out = words.export, name = dayTitle(bar, about);
  let used = words.import;
  if (bar.import > 0) used += " from TNB";
  else if (out && bar.import !== 0) used = `from TNB ${used}`;
  const sent = out && (known(bar.export) ? `, ${out} to TNB` : `, to TNB ${out}`);
  return `${name}: ${used}${sent}${about.after ? `. ${AFTER_GAP}` : ""}`;
}

/** The period of a past bill, with the year when it is not this one. */
export function billPeriod({ key, start, end }, updated) {
  const year = (iso) => otherYear(iso, updated);
  const month = (iso) => MONTHS[Number(iso.slice(5, 7)) - 1];
  if (!start || !end) {
    // Entries of 4.5.0 have no dates, only the month or the day they start.
    if (!/^\d{4}-(0[1-9]|1[0-2])(-\d{2})?$/.test(key)) return key;
    return key.length === 7 ? month(key) + year(key) : `From ${dateText(key)}${year(key)}`;
  }
  const same = start.slice(0, 7) === end.slice(0, 7), next = new Date(Date.parse(end) + DAY).toISOString();
  if (same && start.endsWith("-01") && next.slice(8, 10) === "01") return month(start) + year(start);
  const short = (iso) => `${Number(iso.slice(8, 10))} ${month(iso).slice(0, 3)}`;
  return `${same ? Number(start.slice(8, 10)) : short(start)} to ${short(end)}${year(end)}`;
}

// ---- billing cycles ----

const DATE = /^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/;
const MOST_CYCLES = 600; // 50 years. More than that is a damaged date.
const dayOfMonth = (iso) => Number(iso.slice(8, 10));

/** The last date before `start` on this day of the month, or on the last day of a month that is too short. */
function before(start, day) {
  const [year, month] = start.split("-").map(Number);
  for (let back = 0; ; back++) {
    const last = new Date(Date.UTC(year, month - back, 0)).getUTCDate();
    const at = new Date(Date.UTC(year, month - back - 1, Math.min(day, last))).toISOString().slice(0, 10);
    if (at < start) return at;
  }
}

/** The day of the month on which a cycle starts, also when its own month is too short to have it. */
function billingDay({ start, end }) {
  const day = dayOfMonth(start), next = dayOfMonth(addDays(end, 1));
  // A cycle is never longer than a month, so a later day next time means that this one was cut.
  return dayOfMonth(addDays(start, 1)) === 1 ? Math.max(day, next) : day;
}

/**
 * All billing cycles, the oldest first and without a day between them: { start, end, bill, now }.
 * The dates come from the present cycle and from the past bills that have them. What is missing is taken back
 * from the next known start, on the same day of the month, as far as `first`, the first day with statistics
 * or null, and the oldest bill.
 */
export function billingCycles({ cycle, history }, first) {
  const cycles = [{ start: cycle.start, end: cycle.end, bill: null, now: true }], months = []; // The newest first, until the end.
  const oldest = () => cycles[cycles.length - 1];
  /** One more, that starts on `from` at the earliest. */
  const back = (from = "") => {
    const { start } = oldest(), at = before(start, billingDay(oldest()));
    cycles.push({ start: at < from ? from : at, end: addDays(start, -1), bill: null, now: false });
  };
  const fill = (from) => { while (oldest().start > from && cycles.length < MOST_CYCLES) back(from); };

  const bills = history.map((bill) => ({ bill, start: bill.start ?? bill.key, end: bill.end }));
  for (const { bill, start, end } of bills.sort((a, b) => (a.start < b.start ? 1 : -1))) {
    // An entry of 4.5.0 has no dates. A key with only the month is matched below.
    if (/^\d{4}-(0[1-9]|1[0-2])$/.test(start)) months.push(bill);
    if (!DATE.test(start) || start >= oldest().start) continue;
    if (DATE.test(end ?? "") && end >= start) {
      fill(addDays(end, 1));
      cycles.push({ start, end: addDays(oldest().start, -1), bill, now: false });
    } else {
      fill(start);
      oldest().bill = bill;
    }
  }
  const month = months.length ? months[months.length - 1].key : null;
  while (((first && oldest().start > first) || (month && oldest().start.slice(0, 7) > month)) && cycles.length < MOST_CYCLES) back();
  for (const bill of months) {
    const own = cycles.find((c) => !c.now && !c.bill && c.start.startsWith(bill.key));
    if (own) own.bill = bill;
  }
  return cycles.reverse();
}

/** The name of a cycle, the same as in the list of bills. The year is left out when it is that of `updated`. */
export const cycleName = ({ start, end, bill }, updated = "") => billPeriod(bill ?? { key: start, start, end }, updated);

/** The first day to ask for with a cycle: the 1st of a month, so that the monthly statistics tell what was before it. */
export const leadOf = (start) => `${addDays(start, -1).slice(0, 7)}-01`;

/** Whether the energy of a cycle has to come from the statistics. A cycle belongs to the year it starts in. */
export const needsDays = ({ now, bill }) => !now && !known(bill?.kwh);

/**
 * The energy and bill of a cycle: from its own bill, so far for the present one, and else the sum of its days.
 * `bars` are dayBars() from some day before it, `before` as in afterGap(). Without `bars` its days are not known.
 * `sent` is false when there are no statistics of the energy to TNB.
 * Of the sum, `missing` and `unsent` count the days without a number from and to TNB (`alike` when they are the same
 * days), and `quiet` the last ones that say 0: after them the energy may have come later, in the next cycle.
 */
export function cycleNumbers(cycle, data, { bars = null, before = false, sent = true } = {}) {
  const { bill, now } = cycle, exports = data.export, found = { cycle, now, cost: null, actual: null, summed: false, missing: 0, unsent: 0, alike: true, quiet: 0, days: 0, after: false };
  if (now) {
    const none = uncounted(data);
    return { ...found, import: none ? null : data.usage, export: exports && !unsent(data) ? data.nem.exported : null, cost: none ? null : data.bill.total };
  }
  if (bill) Object.assign(found, { cost: bill.cost, actual: bill.actual_cost });
  if (!needsDays(cycle)) return { ...found, import: bill.kwh, export: exports ? bill.export_kwh : null };

  const at = (bars ?? []).findIndex((bar) => bar.day === cycle.start);
  if (at < 0) return { ...found, import: null, export: null };
  const own = bars.slice(at).filter((bar) => bar.day <= cycle.end), both = exports && sent;
  const lacks = (side) => own.filter((bar) => !known(bar[side])).length;
  const sum = (side) => {
    const numbers = own.map((bar) => bar[side]).filter(known);
    return numbers.length ? numbers.reduce((all, kwh) => all + kwh, 0) : null;
  };
  return {
    ...found, import: sum("import"), export: both ? sum("export") : null, summed: true, days: own.length,
    missing: lacks("import"), unsent: both ? lacks("export") : 0,
    alike: !both || own.every((bar) => known(bar.import) === known(bar.export)),
    quiet: [...own].reverse().findIndex((bar) => bar.import !== 0),
    // Only energy from before this cycle matters here: a gap within it is in the sum.
    after: own.some((bar) => bar.import > 0) && at > 0 && !(bars[at - 1].import > 0) && (before || bars.slice(0, at).some((bar) => bar.import !== null)),
  };
}

const partly = (numbers, side) =>
  numbers.summed && known(numbers[side]) && (side === "import" ? numbers.missing > 0 || numbers.quiet > 0 : numbers.unsent > 0);
/** Whether the bar of a cycle, "import" or "export", is not the whole of it. */
export const isPart = (numbers, side = "import") => numbers.now || partly(numbers, side);

/** What the days of a cycle do not tell, in words. One side is named when the other one has other days. */
function lacking(numbers) {
  const { missing, unsent, alike, quiet, days } = numbers, parts = [];
  const of = (count) => `missing for ${count} of ${days} days`;
  const say = (words, part) => parts.push(`${words}${part ? ", so this may not be all of it" : ""}.`);
  const imports = partly(numbers, "import"), exports = partly(numbers, "export");
  if (missing && alike) say(`Numbers are ${of(missing)}`, true);
  if (!missing && quiet > 0) say(`No usage is recorded for the last ${quiet > 1 ? `${quiet} days` : "day"}`, true);
  if (!alike) {
    const from = `Energy from TNB is ${of(missing)}`, to = missing ? `${from}, and energy to TNB for ${unsent} of ${days} days` : `Energy to TNB is ${of(unsent)}`;
    say(unsent ? to : from, (missing && imports) || exports);
  }
  return parts.join(" ");
}

/** The energy and bill of a cycle in words. `updated` as in cycleName(). */
export function cycleWords(numbers, exports, updated) {
  const { cycle, now, cost, actual, summed, after } = numbers, { import: used, export: sent } = numbers;
  const bill = (name, value) => `${name} ${known(value) ? money(value) : "not known"}`;
  const nothing = summed && used === null && sent === null;
  const part = partly(numbers, "import") || (used === null && partly(numbers, "export"));
  return {
    title: cycleName(cycle, updated) + (now ? ", so far" : part ? ", not complete" : ""),
    import: nothing ? "no data" : summed && used === 0 ? "no usage recorded" : energyText(used),
    export: exports && !nothing && (sent !== 0 || used > 0) ? energyText(sent) : "",
    bill: now ? bill("Bill so far", cost) : cycle.bill ? bill("Bill", cost) : "No bill kept for this month",
    theirs: known(actual) ? bill("TNB's bill", actual) : "",
    note: [summed && !nothing && lacking(numbers), after && AFTER_GAP].filter(Boolean).join(" "),
  };
}

/** The same in one line. */
export function cycleLine(numbers, exports, updated) {
  const { title, import: used, export: sent, bill, theirs, note } = cycleWords(numbers, exports, updated);
  const energy = numbers.import > 0 ? `${used} from TNB` : sent ? `from TNB ${used}` : used;
  const out = sent && (known(numbers.export) ? `${sent} to TNB` : `to TNB ${sent}`);
  return `${title}: ${[energy, out, bill[0].toLowerCase() + bill.slice(1), theirs].filter(Boolean).join(", ")}${note ? `. ${note}` : ""}`;
}

/** The energy of a past bill, as far as it is known. */
export function billEnergy({ kwh, export_kwh: out }, exports) {
  const way = (word) => (exports ? ` ${word}` : ""); // Without an export sensor there is only one way.
  return [known(kwh) && energyText(kwh) + way("in"), exports && known(out) && energyText(out) + way("out")].filter(Boolean).join(", ");
}

/** A round number at or above a value, for the top of a chart. At least 1. */
export function niceTop(value) {
  if (value <= 1) return 1;
  const unit = 10 ** Math.floor(Math.log10(value));
  return [1, 1.5, 2, 3, 4, 5, 6, 8, 10].map((n) => n * unit).find((n) => n >= value) ?? 10 * unit;
}

const HOUR = 3600000;
export const isOld = (updated, now) => now - new Date(updated) > HOUR;

export function lastUpdated(updated, now, timeZone) {
  return `Last updated ${updated.slice(0, 10) === local(now, timeZone).date ? "today" : `on ${dateText(updated)}`} at ${clockText(updated)}`;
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
