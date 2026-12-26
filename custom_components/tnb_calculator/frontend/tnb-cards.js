// TNB Calculator cards. Served and loaded by the integration; no build step, no libraries.
// tnb-core.js holds the words and sums, tnb-scene.js the drawing. This file is the cards.

// The other files get the same ?v= as this one, so a change never meets an old copy.
const HERE = new URL(import.meta.url);
const load = (name) => import(new URL(name + HERE.search, HERE).href);
const [core, scene] = await Promise.all([load("./tnb-core.js"), load("./tnb-scene.js")]);

const DOCS = "https://github.com/salihinsaealal/home-assistant-tnb-calculator";
const EDITOR = "tnb-card-editor";

// ---- data: one feed for all cards on the page ----

const MINUTE = 60000;
const FIRST_RETRY = 2000;

/** Asks the integration once for all cards, and again when it has something new. */
export class Feed {
  cards = new Set();
  entries = null;
  version = 0; // Goes up when what the cards show from here changes.
  #hass = null;
  #read = null; // The last_update states that `entries` belongs to.
  #text = "";
  #states = "";
  #busy = false;
  #failed = false;
  #delay = FIRST_RETRY;
  #retry = null;
  #clock = null;
  #peeking = new Set(); // Cards off the page that wait for the request that is under way.
  #asked = 0;

  /** A card on the page got a new hass. */
  see(hass, card) {
    this.cards.add(card);
    // Data turns old, and the sun moves, without anything new from Home Assistant.
    this.#clock ??= setInterval(() => this.#render(), MINUTE);
    if (!this.#take(hass)) this.#plan();
  }

  /**
   * A card off the page got a new hass. It may be dropped at any time without a word,
   * so it gets no timer, and is only held until the answer is there.
   */
  peek(hass, card) {
    // Without a timer to try again, its own updates have to do that.
    if (!this.#take(hass) && !this.#ok && Date.now() - this.#asked >= MINUTE) this.load();
    if (this.#busy) this.#peeking.add(card);
  }

  /** Use a new hass, and ask when it says that there is something new. */
  #take(hass) {
    const back = hass.connected !== false && this.#hass?.connected === false;
    this.#hass = hass;
    if (back) this.#delay = FIRST_RETRY;
    const news = back || this.#read === null || this.#stamp() !== this.#read;
    if (news) this.load();
    return news;
  }

  leave(card) {
    this.cards.delete(card);
    if (this.cards.size) return;
    clearInterval(this.#clock);
    clearTimeout(this.#retry);
    this.#clock = this.#retry = null;
  }

  async load() {
    // Without a connection there is nothing to ask. see() notices when it is back.
    if (this.#busy || this.#hass.connected === false) return;
    clearTimeout(this.#retry);
    this.#retry = null;
    this.#busy = true;
    this.#asked = Date.now();
    const hass = this.#hass;
    try {
      const entries = await hass.callWS({ type: "tnb_calculator/cards" });
      const text = JSON.stringify(entries);
      if (text !== this.#text) {
        this.entries = entries;
        this.#text = text;
        this.version++;
      }
      this.#failed = false;
    } catch {
      this.#failed = true; // Home Assistant or the integration is still starting. What is known stays.
    }
    this.#busy = false;
    this.#read = this.#stamp(hass);
    const states = this.#failed ? "failed" : this.entries.map((entry) => entry.state).join();
    if (states !== this.#states) this.#delay = FIRST_RETRY;
    this.#states = states;
    const waiting = [...this.#peeking];
    if (this.#stamp() !== this.#read && (this.cards.size || waiting.length)) this.load(); // Something came in meanwhile.
    else if (this.cards.size) this.#plan();
    if (!this.#busy) this.#peeking.clear();
    this.#render();
    for (const card of waiting) card.render();
  }

  /** The states that change with each update. */
  #stamp(hass = this.#hass) {
    return (this.entries ?? []).flatMap(({ entities }) =>
      // Without last_update, which can be disabled, any of the entry's entities tells.
      (entities.last_update ? [entities.last_update] : Object.values(entities)).map((id) => hass.states[id]?.state)).join();
  }

  get #ok() {
    return !this.#failed && this.entries?.length > 0 && this.entries.every((entry) => entry.state === "ok");
  }

  /** Ask again later, less and less often, for as long as something is not ok. */
  #plan() {
    if (this.#ok || this.#busy || this.#retry !== null) return;
    this.#retry = setTimeout(() => this.load(), this.#delay);
    this.#delay = Math.min(this.#delay * 2, MINUTE);
  }

  #render() {
    for (const card of this.cards) card.render();
  }
}

const FEED = new Feed();

/** The entry a card shows, or why there is none in `words`. */
function choose(entries, config) {
  if (!entries) return { words: "Waiting for TNB Calculator. This fills in by itself." };
  if (!entries.length) return { words: "TNB Calculator is not set up yet. Add it under Settings, Devices & services." };
  const entry = config.entry ? entries.find((e) => e.entry_id === config.entry) : entries[0];
  if (!entry) return { words: "This home is no longer set up. Pick another one in this card's settings." };
  if (entry.data) return { entry };
  return {
    words: entry.state === "stopped"
      ? "TNB Calculator is not running. Look under Settings, Devices & services."
      : "Waiting for TNB Calculator. This fills in by itself.",
  };
}

// ---- what all cards share ----

const CSS = `
  :host { display: block; }
  :host([hidden]) { display: none; }
  [hidden] { display: none !important; }
  ha-card {
    --radius: var(--ha-card-border-radius, 12px); --border: var(--ha-card-border-width, 1px);
    --gold: #8a5a00; --blue: #1f5fbf; --orange: #b23c17; --red: #b3151f; --amber: #8a5a00;
    --track: #dfe4e9; --tank: #52606d;
    display: block; position: relative; height: 100%; box-sizing: border-box; container-type: inline-size;
    color: var(--primary-text-color); font-size: 14px; line-height: 1.45; font-variant-numeric: tabular-nums;
  }
  ha-card.dark {
    --gold: #ffc94d; --blue: #7fb0ff; --orange: #ff9d7f; --red: #ff8a80; --amber: #f2b84b;
    --track: #2a3037; --tank: #2a3037;
  }
  h2, p, dl, dt, dd { margin: 0; }
  .pad { padding: 20px; display: flex; flex-direction: column; gap: 14px; }
  .row { display: flex; justify-content: space-between; align-items: baseline; gap: 2px 12px; }
  .top { flex-wrap: wrap; }
  .top h2 { font-size: 16px; font-weight: 600; }
  .sub, .old, .who { color: var(--secondary-text-color); }
  .fade { display: flex; flex-direction: column; gap: 14px; }
  .stale .fade { opacity: .7; filter: saturate(.35); }
  /* On top of the card's own border, so the line is 2 px whatever the theme. */
  .edge {
    display: none; position: absolute; inset: calc(-1 * var(--border)); border-radius: var(--radius);
    border: 2px solid; pointer-events: none;
  }
  .over > .edge { display: block; border-color: #ff2d2d; }
  .near > .edge { display: block; border-color: #f2b84b; }
  .paused * { animation-play-state: paused !important; }
  .still * { animation: none !important; transition: none !important; }
  @media (prefers-reduced-motion: reduce) { * { animation: none !important; transition: none !important; } }
`;

const SEEN = 0.3; // The part of a card on the screen from which it counts as seen.

/** Home Assistant's time zone, or the browser's when the browser does not know it. */
function zoneOf(hass) {
  try {
    return new Intl.DateTimeFormat("en-US", { timeZone: hass.config.time_zone }).resolvedOptions().timeZone;
  } catch {
    return undefined;
  }
}

/**
 * A card has `static title`, `content` (its markup, without any text from data), `css` and `size`,
 * and fill() writes the data in. The markup stays when data changes, so animations go on.
 */
export class TnbCard extends HTMLElement {
  static content = "";
  static css = "";
  static size = 5; // In rows of 50 px, for the masonry view.
  static minColumns = 9; // Of 12, for the sections view. On a phone that is about 230 to 280 px.
  static hiddenWords = ""; // Said in the dashboard editor by a card that shows() hides.

  static get markup() {
    return `<div class="pad"><div class="row top"><h2>${this.title}</h2><span class="sub" data-t="side"></span></div>
      <p class="who" data-t="who" hidden></p><p class="old" data-t="old" hidden></p><div class="fade">${this.content}</div></div>`;
  }

  static getConfigElement() {
    return document.createElement(EDITOR);
  }

  static getStubConfig() {
    return {};
  }

  feed = FEED;
  // Keeps a hidden card on the page from Home Assistant 2025.4. Older versions take it off, see #active().
  connectedWhileHidden = true;
  visible = false; // Any part of it on the screen, in a tab that is shown.
  seen = false; // Enough of it to notice.
  #hass = null;
  #config = null;
  #preview = false;
  #connected = false;
  #ratio = -1; // How much is on the screen; below 0 is nothing.
  #used = [];
  #shown = null; // "card" or "words": the markup in place.
  #zone = {};
  #observer = null;
  #onTab = () => this.#look();

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
  }

  // ---- for each card to fill in ----

  /** Write the data. `ctx` is { data, settings, entities, states, now, zone }. */
  fill() {}

  /** The entities whose live states fill() uses. */
  live() {
    return [];
  }

  /** False hides the card: it has nothing for this home. */
  shows() {
    return true;
  }

  /** `visible` or `seen` changed. Only called while the card's markup is there. */
  looked() {}

  // ---- what Home Assistant calls ----

  setConfig(config) {
    this.#config = { ...config };
    this.render();
  }

  set hass(hass) {
    this.#hass = hass;
    if (this.#connected) this.feed.see(hass, this);
    else if (this.hidden) this.feed.peek(hass, this);
    this.render();
  }

  get hass() {
    return this.#hass;
  }

  // Set in the card picker and while the dashboard is edited, sometimes after hass.
  set preview(value) {
    this.#preview = Boolean(value);
    this.render();
  }

  get preview() {
    return this.#preview;
  }

  getCardSize() {
    return this.constructor.size;
  }

  getGridOptions() {
    return { columns: 12, min_columns: this.constructor.minColumns };
  }

  connectedCallback() {
    this.#connected = true;
    if (globalThis.IntersectionObserver) {
      this.#observer = new IntersectionObserver((changes) => {
        const last = changes[changes.length - 1];
        this.#ratio = last.isIntersecting ? last.intersectionRatio : -1;
        this.#look();
      }, { threshold: [0, SEEN] });
      this.#observer.observe(this);
    } else this.#ratio = 1;
    document.addEventListener("visibilitychange", this.#onTab);
    if (this.#hass) this.feed.see(this.#hass, this);
    this.#look();
    this.render();
  }

  disconnectedCallback() {
    this.#connected = false;
    this.#observer?.disconnect();
    this.#observer = null;
    this.#ratio = -1;
    document.removeEventListener("visibilitychange", this.#onTab);
    this.feed.leave(this);
    this.#look();
  }

  // ---- drawing ----

  /**
   * On the page, or taken off it because it hid itself. Home Assistant before 2025.4 does that, still sends
   * hass and preview, and puts the card back when it is no longer hidden.
   */
  #active() {
    return this.#connected || this.hidden;
  }

  render() {
    const hass = this.#hass, config = this.#config;
    if (!this.#active() || !hass || !config) return;
    const now = new Date(), { entry, words } = choose(this.feed.entries, config);
    // Only these can change the card. Most changes in Home Assistant are of something else.
    const uses = [
      this.feed.version, words, config, this.#preview, Boolean(hass.themes?.darkMode), hass.config.time_zone,
      Math.floor(now / MINUTE), ...(entry ? this.live(entry).map((id) => hass.states[id]) : []),
    ];
    if (uses.length === this.#used.length && uses.every((use, i) => use === this.#used[i])) return;
    this.#used = uses;

    // Without data a hidden card stays hidden: it would only come up for a moment in a reload.
    const fits = entry ? this.shows(entry.data) : !this.hidden;
    this.#show(fits || this.#preview);
    if (this.hidden) return;
    if (words || !fits) {
      this.#build("words", '<div class="pad"><p class="sub" data-t="words"></p></div>');
      this.write("words", words ?? this.constructor.hiddenWords);
    } else {
      this.#build("card", this.constructor.markup);
      this.#write(entry, now, hass);
    }
    this.flag("dark", hass.themes?.darkMode);
    this.flag("still", config.motion === false || config.motion === "off");
    this.flag("paused", !this.visible);
  }

  #build(kind, markup) {
    if (this.#shown === kind) return;
    this.#shown = kind;
    const { css, title } = this.constructor;
    this.shadowRoot.innerHTML = `<style>${CSS}${css}</style><ha-card role="group" aria-label="${title}">${markup}<div class="edge"></div></ha-card>`;
  }

  #write({ title, data, settings, entities }, now, hass) {
    if (this.#zone.name !== hass.config.time_zone) {
      this.#zone = { name: hass.config.time_zone, value: zoneOf(hass) };
    }
    const zone = this.#zone.value, old = core.isOld(data.updated, now), several = this.feed.entries.length > 1;
    this.flag("stale", old);
    this.write("old", old ? core.lastUpdated(data.updated, now, zone) : "");
    this.write("who", several ? title : "");
    this.shadowRoot.querySelector("ha-card").setAttribute("aria-label", this.constructor.title + (several ? `, ${title}` : ""));
    this.fill({ data, settings, entities, states: hass.states, now, zone });
  }

  /** Put plain text in the element with this data-t. Without text the element is hidden. */
  write(name, text) {
    const node = this.shadowRoot.querySelector(`[data-t="${name}"]`);
    if (node.textContent !== text) node.textContent = text;
    node.hidden = text === "";
  }

  /** Set or clear a class of the whole card. */
  flag(name, on) {
    this.shadowRoot.querySelector("ha-card")?.classList.toggle(name, Boolean(on));
  }

  /** As many copies of `markup` in `node` as there are items, each filled in. Those there already stay. */
  list(node, markup, items, fill) {
    while (node.children.length < items.length) node.insertAdjacentHTML("beforeend", markup);
    while (node.children.length > items.length) node.lastElementChild.remove();
    items.forEach((item, i) => fill(node.children[i], item));
  }

  #look() {
    const shown = !document.hidden;
    this.visible = shown && this.#ratio >= 0;
    this.seen = shown && this.#ratio >= SEEN;
    this.flag("paused", !this.visible);
    if (this.#shown === "card") this.looked();
  }

  /** Tell the dashboard when there is nothing to show, so it leaves no gap. */
  #show(on) {
    if (this.hidden === !on) return;
    this.hidden = !on;
    fire(this, "card-visibility-changed", { value: on });
  }
}

const fire = (node, type, detail) => node.dispatchEvent(new CustomEvent(type, { detail, bubbles: true, composed: true }));

// ---- the house ----

const STAT = "<div><dt></dt><dd></dd></div>";
const BREATH = 3000; // As long as the red's animation in tnb-scene.js.

class HomeCard extends TnbCard {
  static title = "Home energy";
  static size = 10;
  static minColumns = 12; // Below 280 px the words would cover the flag.
  static css = `
    ${scene.SCENE_CSS}
    .house, .about, .stats { --side: 16px; }
    .house {
      position: relative; overflow: hidden;
      border-radius: calc(var(--radius) - var(--border)) calc(var(--radius) - var(--border)) 0 0;
    }
    /* Not see-through: the white words over it must stay readable on a light card. */
    .stale .scene { filter: saturate(.2); }
    .words {
      position: absolute; left: var(--side); right: 16px; top: 8px; color: #fff; font-size: 13px;
      text-shadow: 0 1px 3px rgba(8,24,46,.9), 0 0 14px rgba(8,24,46,.75);
    }
    .words h2 { font-size: 20px; font-weight: 700; line-height: 1.1; }
    .words p { margin-top: 3px; }
    .label {
      position: absolute; left: 12px; bottom: 12px; max-width: calc(100% - 24px); box-sizing: border-box; padding: 5px 10px;
      border-radius: 10px; color: #fff; background: #d0101d; border: 2px solid #fff; font-size: 12px; font-weight: 700; line-height: 1.3;
    }
    /* Smaller only where the flag would be behind the words. */
    @container (min-width: 360px) {
      .words { top: 12px; font-size: 14px; }
      .words h2 { font-size: 22px; }
      .label { padding: 7px 14px; font-size: 14px; }
    }
    @container (min-width: 700px) {
      .words { top: clamp(12px, 1.7cqw, 20px); font-size: clamp(14px, 1.3cqw, 16px); }
      .words h2 { font-size: clamp(22px, 2.6cqw, 32px); }
      .house, .about, .stats { --side: clamp(16px, 2cqw, 24px); }
      .label { left: clamp(12px, 2cqw, 24px); bottom: clamp(12px, 1.7cqw, 20px); font-size: clamp(14px, 1.4cqw, 17px); }
    }
    .about p { padding: 10px var(--side) 0; }
    .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(108px, 1fr)); gap: 12px; padding: 16px var(--side) 20px; }
    .stats div { display: flex; flex-direction: column-reverse; justify-content: flex-end; }
    .stats dt { color: var(--secondary-text-color); }
    .stats dd { font-size: 22px; font-weight: 700; line-height: 1.3; }
    .gold { color: var(--gold); } .blue { color: var(--blue); } .orange { color: var(--orange); } .red { color: var(--red); }
    .glow {
      position: absolute; inset: calc(-1 * var(--border)); border-radius: var(--radius); pointer-events: none;
      box-shadow: inset 0 0 0 4px #ff2d2d, inset 0 0 70px rgba(255,30,40,.75);
    }
  `;

  static get markup() {
    return `<div class="house">${scene.sceneMarkup()}
      <div class="words"><h2 data-t="title"></h2><p data-t="line"></p></div>
      <div class="label" data-t="label" hidden></div></div>
      <div class="about"><p class="who" data-t="who" hidden></p><p class="old" data-t="old" hidden></p></div><dl class="stats fade"></dl><div class="glow" aria-hidden="true"></div>`;
  }

  #breath = new core.Breath();
  #over = false;
  #timer = null;

  connectedCallback() {
    this.#breath.load();
    super.connectedCallback();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    this.#stop();
  }

  live({ settings }) {
    return [settings.grid_power, settings.solar_power, settings.weather, "sun.sun"];
  }

  fill({ data, settings, states, now, zone }) {
    const flow = core.flow({ data, settings, states });
    const limit = core.limitText(data), { title, line } = core.headline(data, flow, now, zone);
    const weather = states[settings.weather]?.state;
    this.write("title", title);
    this.write("line", line);
    this.write("label", data.over ? limit.label : "");
    scene.paint(this.shadowRoot, scene.sceneView({
      hour: core.sceneHour(now, states["sun.sun"], zone), weather: core.weatherKind(weather), lightning: scene.hasLightning(weather),
      usage: data.usage, limit: data.limit.value, over: data.over, near: data.near, label: limit.label,
      solar: data.solar, flow, peak: data.peak_now, decoration: core.decoration(data.holiday),
    }));
    this.list(this.shadowRoot.querySelector(".stats"), STAT, this.#stats(data, settings, flow), (node, [name, value, colour]) => {
      const [dt, dd] = node.children;
      dt.textContent = name;
      dd.textContent = value;
      dd.setAttribute("class", colour);
    });
    this.flag("over", data.over);
    this.flag("near", data.near);
    this.#over = data.over;
    this.looked();
  }

  /** The key numbers: name, value, colour. What this home does not measure is left out. */
  #stats(data, settings, flow) {
    const solar = data.solar && settings.solar_power, grid = settings.grid_power, out = flow.dir === "out";
    return [
      solar && ["Solar", core.powerText(flow.solar), "gold"],
      solar && grid && ["Home", core.powerText(flow.home), ""],
      grid && [out ? "To TNB" : "From TNB", core.powerText(flow.grid), out ? "gold" : data.peak_now ? "orange" : "blue"],
      ["Energy rate now", `RM${data.rates.now.toFixed(4)}`, data.peak_now ? "orange" : ""],
      ["Bill so far", core.money(data.bill.total), data.over ? "red" : ""],
    ].filter(Boolean);
  }

  looked() {
    if (!this.#breath.over(this.#over, this.seen)) return;
    this.#stop();
    this.flag("breathing", true);
    this.#timer = setTimeout(() => this.#stop(), BREATH);
  }

  #stop() {
    clearTimeout(this.#timer);
    this.flag("breathing", false);
  }
}

// ---- the AFA limit ----

class AfaCard extends TnbCard {
  static title = "AFA limit";
  static size = 8;
  static content = `
    <div class="tank"><div class="water"><svg class="wave" viewBox="0 0 800 14" preserveAspectRatio="none" aria-hidden="true">
      <path d="M0 7 Q50 -5 100 7 T200 7 T300 7 T400 7 T500 7 T600 7 T700 7 T800 7 V14 H0Z"/></svg></div>
      <div class="mark" data-t="mark"></div><div class="usage"><b data-t="usage"></b><span data-t="since"></span></div></div>
    <div><p class="state" data-t="state"></p><p class="sub" data-t="line"></p></div>`;
  static css = `
    .tank { position: relative; height: 250px; border-radius: 14px; background: var(--tank); color: #fff; overflow: hidden; --fill: #2f6fd0; }
    .near .tank { --fill: #8f5a08; }
    .over .tank { --fill: #cc0f1c; }
    .water { position: absolute; inset: auto 0 0; height: var(--level, 0%); background: var(--fill); transition: height .5s ease, background .4s; }
    .wave { position: absolute; left: 0; top: -13px; width: 200%; height: 14px; fill: var(--fill); animation: slide 5s linear infinite; }
    /* The limit is at 80% of the height, so going over it still shows. */
    .mark { position: absolute; inset: auto 0 80%; padding: 0 12px 3px; border-bottom: 2px dashed #fff; font-size: 13px; font-weight: 600; }
    .usage { position: absolute; inset: auto 0 16px; text-align: center; }
    .usage b { display: block; font-size: 40px; font-weight: 700; line-height: 1.05; }
    .usage span { font-size: 15px; font-weight: 600; }
    .state { font-size: 20px; font-weight: 700; line-height: 1.3; }
    .near .state { color: var(--amber); }
    .over .state { color: var(--red); }
    @keyframes slide { to { transform: translateX(-50%); } }
  `;

  fill({ data }) {
    const { usage, limit } = data, { title, line } = core.limitText(data);
    this.write("side", core.limitSpan(data));
    this.write("mark", `Limit ${limit.value}`);
    this.write("usage", core.kwhText(usage));
    this.write("since", `kWh since ${core.dateText(data.cycle.start)}`);
    this.write("state", title);
    this.write("line", line);
    const level = limit.value > 0 ? Math.min(100, usage / limit.value * 80) : usage > 0 ? 100 : 0;
    this.shadowRoot.querySelector(".water").style.setProperty("--level", `${round(level)}%`);
    this.flag("over", data.over);
    this.flag("near", data.near);
  }
}

const round = (value) => Math.round(value * 10) / 10;

// ---- the bill ----

const LINE = `<div class="line"><div class="row"><dt></dt><dd></dd></div><div class="track"><div class="bar"></div></div></div>`;

class BillCard extends TnbCard {
  static title = "Bill so far";
  static size = 10;
  static content = `<p class="total" data-t="total"></p><dl class="lines"></dl><p class="sub" data-t="note"></p>`;
  static css = `
    .total { font-size: 34px; font-size: min(44px, 16cqw); font-weight: 700; line-height: 1; }
    .lines { display: flex; flex-direction: column; gap: 9px; font-size: 15px; }
    .lines dd { font-weight: 600; white-space: nowrap; }
    .line { --bar: #5b8fe0; }
    .rebate { --bar: #8b96a3; }
    .credit { --bar: #f2b84b; }
    .extra { --bar: #ff3b30; color: var(--red); }
    .track { height: 6px; margin-top: 3px; border-radius: 3px; background: var(--track); }
    .bar { height: 6px; border-radius: 3px; width: var(--size, 0%); background: var(--bar); transition: width .4s; }
  `;

  fill({ data }) {
    const rows = core.billRows(data), most = Math.max(...rows.map((row) => Math.abs(row.value)));
    this.write("side", core.cycleText(data.cycle));
    this.write("total", core.money(data.bill.total));
    this.write("note", core.billNote(data));
    this.list(this.shadowRoot.querySelector(".lines"), LINE, rows, (node, { name, value, kind }) => {
      node.querySelector("dt").textContent = name;
      node.querySelector("dd").textContent = core.money(value);
      node.setAttribute("class", `line ${kind}`);
      node.querySelector(".bar").style.setProperty("--size", `${most ? round(Math.abs(value) / most * 100) : 0}%`);
    });
  }
}

// ---- today's rates ----

class RatesCard extends TnbCard {
  static title = "Today's rates";
  static size = 3;
  static hiddenWords = "This card needs the Time of Use tariff. Without it, the card is hidden on the dashboard.";
  static content = `<div><div class="day" role="img"><div class="bands"><span class="band">Off-peak</span><span class="band middle" data-t="middle"></span></div>
    <div class="now"></div></div><div class="hours sub" aria-hidden="true"><span>12 AM</span><span>2 PM</span><span>10 PM</span></div></div>`;
  static css = `
    .day { position: relative; padding-top: 12px; color: #fff; }
    .bands { display: grid; grid-template-columns: 14fr 8fr 2fr; height: 34px; border-radius: 8px; overflow: hidden;
      font-size: 13px; font-weight: 600; line-height: 34px; text-align: center; background: #2c4a78; }
    .band { padding: 0 5px; }
    .peak { background: #c2482c; }
    .unknown { background: #5d6875; }
    .left { text-align: left; }
    .right { text-align: right; }
    .now { position: absolute; top: 4px; bottom: -4px; left: var(--now, 0%); width: 4px; margin-left: -2px; border-radius: 2px;
      background: var(--primary-text-color); box-shadow: 0 0 0 1px var(--ha-card-background, var(--card-background-color, #fff)); transition: left .5s; }
    .hours { position: relative; height: 18px; margin-top: 4px; font-size: 13px; white-space: nowrap; }
    .hours span { position: absolute; left: 0; }
    .hours span + span { left: 58.33%; transform: translateX(-50%); }
    .hours span + span + span { left: 91.67%; }
    /* "Peak" has to fit beside the mark of now, in a third of the width. */
    @container (max-width: 290px) { .bands { font-size: 11px; } .band { padding: 0 2px; } }
  `;

  shows(data) {
    return data.tou;
  }

  fill({ data, now, zone }) {
    const today = core.ratesToday(data, now, zone);
    this.write("side", today.line);
    this.write("middle", { peak: "Peak", unknown: "?", "off-peak": "" }[today.middle]);
    for (const kind of ["peak", "unknown"]) this.shadowRoot.querySelector(".middle").classList.toggle(kind, today.middle === kind);
    // Each word stands in the middle of its band, or beside the mark of now when that is there.
    [...this.shadowRoot.querySelectorAll(".band")].forEach((band, i) => {
      const past = today.now - [29.2, 75][i];
      band.classList.toggle("left", past >= 0 && past < 12);
      band.classList.toggle("right", past < 0 && past > -12);
    });
    this.shadowRoot.querySelector(".now").style.setProperty("--now", `${today.now}%`);
    this.shadowRoot.querySelector(".day").setAttribute("aria-label",
      {
        peak: "Peak from 2 PM to 10 PM, off-peak before and after.",
        "off-peak": "Off-peak all day.",
        unknown: "Off-peak before 2 PM and after 10 PM. The hours between are not known yet.",
      }[today.middle]);
  }
}

// ---- the editor ----

const LABELS = { entry: "Home to show", motion: "Motion" };

/** The settings of every card. The entry is only asked for when there is a choice, or when the chosen one is gone. */
export function editorSchema(entries, chosen) {
  const gone = entries.length && chosen && !entries.some((entry) => entry.entry_id === chosen);
  const options = entries.map((entry) => ({ value: entry.entry_id, label: entry.title }));
  return [
    ...(entries.length > 1 || gone ? [{ name: "entry", selector: { select: { mode: "dropdown", options } } }] : []),
    { name: "motion", selector: { boolean: {} } },
  ];
}

class CardEditor extends HTMLElement {
  feed = FEED;
  #hass = null;
  #config = null;
  #form = null;
  #filled = "";

  setConfig(config) {
    this.#config = { ...config };
    this.render();
  }

  set hass(hass) {
    this.#hass = hass;
    if (this.isConnected) this.feed.see(hass, this);
    this.render();
  }

  connectedCallback() {
    if (!this.#hass) return;
    this.feed.see(this.#hass, this);
    this.feed.load(); // The dashboard may have been open since before an entry was added.
  }

  disconnectedCallback() {
    this.feed.leave(this);
  }

  render() {
    if (!this.#hass || !this.#config) return;
    this.#form ??= this.#make();
    this.#form.hass = this.#hass;
    const entries = this.feed.entries ?? [], { entry, motion } = this.#config;
    // New objects make the form draw again, also while someone picks from its list.
    const filled = JSON.stringify([entries.map((e) => [e.entry_id, e.title]), entry, motion]);
    if (filled === this.#filled) return;
    this.#filled = filled;
    this.#form.schema = editorSchema(entries, entry);
    this.#form.data = { entry: entry ?? entries[0]?.entry_id, motion: motion !== false && motion !== "off" };
  }

  #make() {
    const form = document.createElement("ha-form");
    form.computeLabel = (field) => LABELS[field.name];
    form.addEventListener("value-changed", (event) => {
      event.stopPropagation?.();
      const { entry, motion } = event.detail.value, config = { ...this.#config };
      delete config.entry;
      delete config.motion;
      // What is the same as without a setting is not written down.
      if (entry && entry !== this.feed.entries?.[0]?.entry_id) config.entry = entry;
      if (motion === false) config.motion = false;
      this.#config = config;
      fire(this, "config-changed", { config });
    });
    this.appendChild(form);
    return form;
  }
}

// ---- registration ----

// After an update the page can load this file a second time under another ?v=.
const register = (type, cls) => {
  if (!customElements.get(type)) customElements.define(type, cls);
};

/** Register a card, and offer it in the card picker. */
export function define(type, cls, name, description) {
  register(type, cls);
  window.customCards ??= [];
  if (!window.customCards.some((card) => card.type === type)) {
    window.customCards.push({ type, name: `TNB: ${name}`, description, preview: true, documentationURL: DOCS });
  }
}

register(EDITOR, CardEditor);
define("tnb-home-card", HomeCard, "house", "Your home with its power flow, the meter, the AFA flag and key numbers.");
define("tnb-afa-card", AfaCard, "AFA limit", "Usage against the AFA limit, and what happens above it.");
define("tnb-bill-card", BillCard, "bill so far", "The bill of this cycle, line by line.");
define("tnb-rates-card", RatesCard, "today's rates", "Today's peak and off-peak hours, and now. For the Time of Use tariff.");

console.info("TNB Calculator cards");
