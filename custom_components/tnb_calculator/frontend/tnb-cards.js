// TNB Calculator cards. Served and loaded by the integration; no build step, no libraries.
// tnb-core.js holds the words and sums, tnb-house.js the 3D house, tnb-scene.js the flat one. This file is the cards.
//
// Home Assistant shows "Configuration error" for a card that is not defined within 2 seconds. So this file
// defines them all without waiting for anything, and they show a placeholder until the others are there.

const VERSION = "5.2.1"; // The same in all four files, see Files.
const DOCS = "https://github.com/salihinsaealal/home-assistant-tnb-calculator";
const EDITOR = "tnb-card-editor";

// ---- the other files ----

let core = null, scene = null, house = null;
const HERE = new URL(import.meta.url);
const PAUSES = [1000, 2000, 5000, 10000, 30000]; // After each failed try. The last one goes on.
const STALLED = 30000; // A try that says nothing for so long is not waited for.
const LATE = 10000; // From here on the cards say that they are not loaded.
const WAITING = new Set(); // Cards on the page without the files.

/** Loads the other files, side by side and for as long as it takes. */
class Files {
  words = ""; // Why there is no card yet, once that takes long.
  #paused = new Set(); // The next try of each file that failed.
  #wakes = ["visibilitychange", "online"];

  /** Resolves to all of them. */
  async start() {
    for (const type of this.#wakes) (type === "online" ? window : document).addEventListener(type, this.again);
    const late = setTimeout(() => this.#say(this.words || "This card could not be loaded yet. It is tried again by itself."), LATE);
    const files = await Promise.all(["./tnb-core.js", "./tnb-scene.js", "./tnb-house.js"].map((name) => this.#get(name)));
    clearTimeout(late);
    for (const type of this.#wakes) (type === "online" ? window : document).removeEventListener(type, this.again);
    return files;
  }

  /** Do not wait for the next try: the page is looked at again, or the connection is back. */
  again = () => {
    if (!document.hidden) for (const next of [...this.#paused]) next();
  };

  #get(name) {
    return new Promise((done) => {
      let tries = 0, timer = null;
      const next = () => {
        clearTimeout(timer);
        this.#paused.delete(next);
        // The same ?v= as this file, so a change never meets an old copy. A browser remembers that an address
        // failed, so each new try has its own.
        const url = new URL(name + HERE.search, HERE), mine = ++tries;
        if (mine > 1) url.searchParams.set("try", `${mine}-${Date.now()}`);
        timer = setTimeout(next, STALLED);
        import(url.href).then((file) => {
          clearTimeout(timer);
          this.#paused.delete(next);
          if (file.VERSION === VERSION) done(file);
          // The files were replaced between two requests. The browser may keep such a mix until the address
          // changes, which it does when Home Assistant starts.
          else this.#say("TNB Calculator was updated. Restart Home Assistant if you have not done that yet, then reload this page.");
        }, () => {
          if (mine !== tries) return; // A later try is under way.
          clearTimeout(timer);
          this.#paused.add(next);
          timer = setTimeout(next, PAUSES[Math.min(mine, PAUSES.length) - 1]);
        });
      };
      next();
    });
  }

  #say(words) {
    this.words = words;
    for (const card of WAITING) draw(card);
  }
}

const FILES = new Files();
const BROKEN = new WeakSet(); // Cards that could not be drawn, which the log has already.

/** One card that fails must not stop the others. */
function draw(card) {
  try {
    card.render();
  } catch (error) {
    if (BROKEN.has(card)) return;
    BROKEN.add(card);
    console.error("TNB Calculator: a card could not be drawn.", error);
  }
}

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
    for (const card of waiting) draw(card);
  }

  /** The states that change with each update. */
  #stamp(hass = this.#hass) {
    return (this.entries ?? []).flatMap(({ entities }) =>
      // Without last_update, which can be disabled, any of the entry's entities tells.
      (entities.last_update ? [entities.last_update] : Object.values(entities)).map((id) => hass.states[id]?.state)).join();
  }

  /** A disabled entry is not waited for: when it is back, the next update of another one brings it. */
  get #ok() {
    const wanted = (this.entries ?? []).filter((entry) => !entry.disabled);
    return !this.#failed && wanted.length > 0 && wanted.every((entry) => entry.state === "ok");
  }

  /** Ask again later, less and less often, for as long as something is not ok. */
  #plan() {
    if (this.#ok || this.#busy || this.#retry !== null) return;
    this.#retry = setTimeout(() => this.load(), this.#delay);
    this.#delay = Math.min(this.#delay * 2, MINUTE);
  }

  #render() {
    for (const card of this.cards) draw(card);
  }

  /** The last request got no answer. */
  get failed() {
    return this.#failed;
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
  /* Beside a longer card in a grid, a card fills the height. Alone it has no height to fill. */
  :host, .pad, .all { height: 100%; box-sizing: border-box; }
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
  /* One margin inside all cards. With too few rows set for a card, it scrolls inside. */
  .pad, .all { --side: 20px; overflow-y: auto; }
  @container (max-width: 450px) { .pad, .all { --side: 16px; } }
  .pad { padding: var(--side); display: flex; flex-direction: column; gap: 14px; }
  .pad > * { flex: none; }
  /* About as high as the card will be, so that nothing jumps when it comes. */
  .wait { min-height: var(--narrow); }
  @container (min-width: 600px) { .wait { min-height: var(--wide); } }
  .blank { visibility: hidden; }
  .row { display: flex; justify-content: space-between; align-items: baseline; gap: 2px 12px; }
  .top { flex-wrap: wrap; }
  .top h2 { font-size: 16px; font-weight: 600; }
  .sub, .old, .who { color: var(--secondary-text-color); }
  .pad > .fade { flex: 1 0 auto; display: flex; flex-direction: column; gap: 14px; }
  .stale .fade, .silent .fade { opacity: .7; filter: saturate(.35); }
  /* On top of the card's own border, so the line is 2 px whatever the theme. */
  .edge {
    display: none; position: absolute; inset: calc(-1 * var(--border)); border-radius: var(--radius);
    border: 2px solid; pointer-events: none;
  }
  .near > .edge { display: block; border-color: #f2b84b; }
  button { box-sizing: border-box; min-height: 44px; font: inherit; color: inherit; background: none; border: 1px solid var(--secondary-text-color); cursor: pointer; }
  .pill { align-self: flex-start; padding: 0 16px; border-radius: 22px; font-weight: 600; white-space: nowrap; }
  button[aria-disabled="true"] { opacity: .5; cursor: default; }
  button:focus-visible { outline: 3px solid var(--blue); outline-offset: 2px; }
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
  static meters = []; // Those that its numbers come from. Without a reading the card says so and fades.
  static hiddenWords = ""; // Said in the dashboard editor by a card that shows() hides.
  static tall = ["300px", "300px"]; // About its height when it is narrow and when it is wide.

  static get markup() {
    return `<div class="pad"><div class="row top"><h2>${this.title}</h2><span class="sub" data-t="side"></span></div>
      <p class="who" data-t="who" hidden></p><p class="old" data-t="old" hidden></p><p class="old" data-t="silent" hidden></p><div class="fade">${this.content}</div></div>`;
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
  #shown = null; // "card", "words" or "wait": the markup in place.
  #zone = {};
  #observer = null;
  #onTab = () => this.#look();

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
  }

  // ---- for each card to fill in ----

  /** Write the data. `ctx` is { entry, data, settings, entities, states, now, zone }, with `entry` the entry_id. */
  fill() {}

  /** The card's markup was just put in place, before fill(). The place to listen to its buttons. */
  built() {}

  /** The card's markup is about to go. The place to stop what works on it. */
  torn() {}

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
    if (!core && hass.connected !== false && this.#hass?.connected === false) FILES.again();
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

  get config() {
    return this.#config;
  }

  /** Motion is turned off for this card. */
  get motionless() {
    return [false, "off"].includes(this.#config?.motion);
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
    if (!core) WAITING.add(this);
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
    WAITING.delete(this);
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
    if (!this.#active() || !config) return;
    const now = new Date(), { entry, words } = choose(this.feed.entries, config);
    // Without data a hidden card stays hidden: it would only come up for a moment in a reload.
    const fits = entry ? this.shows(entry.data) : !this.hidden;
    if (!core || !hass) {
      this.#show(fits || this.#preview);
      if (!this.hidden) this.#wait(FILES.words, entry, FILES.words !== "");
      return;
    }
    // Only these can change the card. Most changes in Home Assistant are of something else.
    const uses = [
      this.feed.version, this.feed.failed, words, config, this.#preview, Boolean(hass.themes?.darkMode), hass.connected, hass.config.time_zone,
      Math.floor(now / MINUTE), ...(entry ? this.live(entry).map((id) => hass.states[id]) : []),
    ];
    if (uses.length === this.#used.length && uses.every((use, i) => use === this.#used[i])) return;
    this.#used = uses;

    this.#show(fits || this.#preview);
    if (this.hidden) return;
    if (!this.feed.entries) {
      this.#wait(words, entry, this.feed.failed);
      return;
    }
    if (words || !fits) {
      this.#build("words", '<div class="pad"><p class="sub" data-t="words"></p></div>');
      this.write("words", words ?? this.constructor.hiddenWords);
    } else {
      this.#build("card", this.constructor.markup);
      this.#write(entry, now, hass);
    }
    this.flag("dark", hass.themes?.darkMode);
    this.flag("still", this.motionless);
    this.flag("paused", !this.visible);
  }

  /** Before there is anything to show. `late`: it takes so long that a card which may hide has to say so too. */
  #wait(words, entry, late) {
    const { title, tall: [narrow, wide] } = this.constructor;
    this.#build("wait", `<div class="pad wait" style="--narrow: ${narrow}; --wide: ${wide}"><div class="row top"><h2>${title}</h2></div><p class="sub" data-t="words"></p></div>`);
    this.write("words", words);
    this.flag("dark", this.#hass?.themes?.darkMode);
    // Nobody knows yet whether this home has a use for it. It keeps its place, but does not come up to go away again.
    this.flag("blank", this.shows !== TnbCard.prototype.shows && !entry && !this.#preview && !late);
  }

  #build(kind, markup) {
    if (this.#shown === kind) return;
    if (this.#shown === "card") this.torn();
    this.#shown = kind;
    const { title } = this.constructor, css = kind === "card" ? this.constructor.css : "";
    this.shadowRoot.innerHTML = `<style>${CSS}${css}</style><ha-card role="group" aria-label="${title}">${markup}<div class="edge"></div></ha-card>`;
    if (kind === "card") this.built();
  }

  #write({ entry_id: entry, title, data, settings, entities }, now, hass) {
    if (this.#zone.name !== hass.config.time_zone) {
      this.#zone = { name: hass.config.time_zone, value: zoneOf(hass) };
    }
    const zone = this.#zone.value, old = core.isOld(data.updated, now), several = this.feed.entries.length > 1;
    this.flag("stale", old);
    this.write("old", old ? core.lastUpdated(data.updated, now, zone) : "");
    const gone = core.silentText(data, this.constructor.meters);
    this.flag("silent", gone !== "");
    this.write("silent", gone);
    this.write("who", several ? title : "");
    this.shadowRoot.querySelector("ha-card").setAttribute("aria-label", this.constructor.title + (several ? `, ${title}` : ""));
    this.fill({ entry, data, settings, entities, states: hass.states, now, zone });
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

const STAT = "<div><dt></dt><dd><span></span><small></small></dd></div>";

class HomeCard extends TnbCard {
  static title = "Home energy";
  static meters = ["import", "export"];
  static size = 12;
  static tall = ["calc(min(440px, 110cqw) + 280px)", "calc(clamp(440px, 47cqw, 600px) + 170px)"];
  static minColumns = 12; // The labels need the width.
  // Only read for a card that is drawn, when the other files are there.
  static get css() { return `
    ${scene.SCENE_CSS}${house.HOUSE_CSS}
    .all { display: flex; flex-direction: column; border-radius: inherit; }
    /* The same height for both drawings, and before there is one. */
    .house {
      flex: none; position: relative; overflow: hidden; height: calc(min(440px, 110cqw) + var(--more, 0px));
      border-radius: calc(var(--radius) - var(--border)) calc(var(--radius) - var(--border)) 0 0;
    }
    @container (min-width: 700px) { .house { height: clamp(440px, 47cqw, 600px); } }
    .flat .scene { height: 100%; }
    /* Not see-through: the words over it must stay readable. */
    .stale .box, .stale .flat { filter: saturate(.2); }
    .words { position: absolute; left: var(--side); right: var(--side); top: 10px; font-size: 13px; }
    .flat-drawing .words { text-shadow: 0 1px 3px rgba(8,24,46,.9), 0 0 14px rgba(8,24,46,.75); }
    .words h2 { font-size: 19px; font-weight: 700; line-height: 1.1; }
    .words p { margin-top: 3px; }
    /* A long headline goes on below itself, not below the button. */
    .head { display: flex; align-items: flex-start; justify-content: space-between; gap: 6px; }
    /* A finger needs 44 px. What shows is lower, and what is below the button does not move. */
    .check { flex: none; min-width: 44px; margin: -9px -4px -11px 0; padding: 0 4px; border: 0; background: none; color: inherit; text-shadow: none; }
    .check span {
      display: block; padding: 7px 8px; border: 1px solid #fff6; border-radius: 99px;
      background: #15191d; color: #fff; font-size: 12px; font-weight: 700; line-height: 1; white-space: nowrap;
    }
    @container (min-width: 450px) { .check span { padding: 7px 11px; font-size: 13px; } }
    dialog {
      width: min(560px, calc(100vw - 24px)); max-width: none; max-height: 94vh; max-height: 94dvh; margin: auto; padding: 0; box-sizing: border-box;
      overflow: auto; overscroll-behavior: contain; border: 0; background: none; color: var(--primary-text-color);
    }
    dialog::backdrop { background: #000a; }
    .shut { position: sticky; z-index: 1; top: 0; display: flex; justify-content: flex-end; padding-bottom: 8px; pointer-events: none; }
    .shut button { width: 44px; padding: 0; border: 1px solid #fff6; border-radius: 50%; background: #15191d; color: #fff; font-size: 18px; line-height: 1; pointer-events: auto; }
    @container (min-width: 360px) { .words { top: 14px; font-size: 14px; } }
    /* "Buying at the peak rate" stays on one line beside the button. */
    @container (min-width: 380px) { .words h2 { font-size: 22px; } }
    @container (min-width: 700px) {
      .words { top: clamp(14px, 1.7cqw, 20px); font-size: clamp(14px, 1.3cqw, 16px); }
      .words h2 { font-size: clamp(22px, 2.6cqw, 32px); }
    }
    /* The live power goes on without the meter. Only what it counted is old. */
    .stale .stats, .stale .used, .stale .credit, .silent .credit, .silent .stats .count, .uncounted .used, .uncounted .afa { opacity: .7; filter: saturate(.35); }
    .about p { padding: 10px var(--side) 0; }
    .stats { flex: 1 0 auto; display: grid; grid-template-columns: 1fr 1fr; gap: 12px; align-content: center; padding: 16px var(--side) 12px; }
    .stats div { display: flex; flex-direction: column-reverse; justify-content: flex-end; }
    .stats dt { color: var(--secondary-text-color); }
    .stats dd { font-size: 22px; font-weight: 700; line-height: 1.3; }
    .stats small { font-size: 14px; white-space: nowrap; }
    /* In pairs, and an odd last one closes them like the total under a sum. */
    @container (max-width: 599px) {
      .stats div:last-child:nth-child(odd) {
        grid-column: 1 / -1; flex-direction: row; justify-content: space-between; align-items: baseline;
        padding-top: 10px; border-top: 1px solid var(--track);
      }
    }
    @container (min-width: 600px) { .stats { grid-template-columns: none; grid-auto-flow: column; grid-auto-columns: 1fr; } }
    .gold { color: var(--gold); } .blue { color: var(--blue); } .orange { color: var(--orange); }
    .used { padding: 4px var(--side) var(--side); }
    /* The limit is at 80% of the width, so going over it still shows. */
    .usage { position: relative; display: flex; height: 8px; margin-bottom: 9px; border-radius: 4px; background: var(--track); }
    .usage i { width: var(--used, 0%); border-radius: 4px 0 0 4px; background: #5b8fe0; transition: width .5s; }
    .usage i + i { width: var(--past, 0%); border-radius: 0 4px 4px 0; background: #d99a2b; }
    .near .usage i { background: #d99a2b; }
    .usage u { position: absolute; left: 80%; top: -4px; width: 2px; height: 16px; background: var(--primary-text-color); }
    .used b { font-weight: 600; }
    .near .used b { color: var(--amber); }
  `; }

  static get markup() {
    return `<div class="all"><div class="house">${house.HOUSE_MARKUP}
      <div class="words"><div class="head"><h2 data-t="title"></h2><button type="button" class="check" data-t="check" aria-haspopup="dialog" hidden><span>TNB check</span></button></div><p data-t="line"></p></div></div>
      <div class="about"><p class="who" data-t="who" hidden></p><p class="old" data-t="old" hidden></p><p class="old" data-t="silent" hidden></p>${house.UNDER_MARKUP}</div><dl class="stats"></dl>
      <div class="used"><div class="usage" aria-hidden="true"><i></i><i></i><u></u></div>
      <div class="row top"><b data-t="limit"></b><span class="sub" data-t="usage"></span></div><p class="sub" data-t="after"></p></div></div>
      <dialog aria-label="Check with TNB"><div class="shut"><button type="button" data-t="close" aria-label="Close">✕</button></div></dialog>`;
  }

  #entry = null; // The home that is shown.
  #check = null; // The check card in the window, only while that is open.
  #pressed = false; // The last press began in the check, e.g. to select text there.
  #back = () => this.#shut(); // The page that was put on top for the window is gone.
  #house = null;
  #scene = null; // What the flat drawing shows, also while it is not needed.

  set hass(hass) {
    super.hass = hass;
    if (this.#check) this.#check.hass = hass;
  }

  get hass() {
    return super.hass;
  }

  disconnectedCallback() {
    this.#shut();
    super.disconnectedCallback();
  }

  torn() {
    this.#shut();
    this.#house.stop();
    this.#house = this.#scene = null;
  }

  built() {
    this.#house = new house.House(this.shadowRoot, HERE.href, (on) => this.#flat(on));
    const root = this.shadowRoot, dialog = root.querySelector("dialog");
    root.querySelector('[data-t="check"]').addEventListener("click", () => this.#open());
    root.querySelector('[data-t="close"]').addEventListener("click", () => this.#shut());
    dialog.addEventListener("pointerdown", ({ target }) => { this.#pressed = target !== dialog; });
    dialog.addEventListener("click", ({ target }) => { if (target === dialog && !this.#pressed) this.#shut(); });
    dialog.addEventListener("close", () => this.#shut()); // Also by the Esc key.
  }

  live({ settings }) {
    return [settings.grid_power, settings.solar_power, settings.weather, "sun.sun"];
  }

  fill({ entry, data, settings, states, now, zone }) {
    this.#entry = entry;
    const flow = core.flow({ data, settings, states }), { over } = data;
    const limit = core.limitText(data), { title, line } = core.headline(data, flow, now, zone), bar = core.limitBar(data);
    // Without Time of Use there is no peak and no off-peak, so no colour of either.
    const peak = data.tou ? core.isPeak(data, now, zone) : null, silent = data.meters?.import?.ok === false;
    this.write("title", title);
    this.write("line", line);
    this.write("limit", limit.title);
    this.write("usage", `${core.usageText(data)} of ${data.limit.value} kWh`);
    this.write("after", over ? limit.label : limit.line);
    const { style } = this.shadowRoot.querySelector(".usage");
    style.setProperty("--used", `${bar.used}%`);
    style.setProperty("--past", `${bar.past}%`);
    this.flag("over", over);
    this.flag("near", bar.near);
    this.flag("uncounted", silent); // The import meter's. The picture has nothing of the export meter.

    const place = {
      hour: core.sceneHour(now, states["sun.sun"], zone), weather: core.weatherKind(states[settings.weather]?.state), solar: data.solar,
      decoration: core.decoration(core.holidayNow(data, now, zone)),
    };
    this.#scene = scene.sceneView({ ...place, flow });
    this.#paint();
    this.#house.update({
      ...place, title: this.#scene.title, cables: core.cables(flow, { solar: data.solar, peak, over }),
      labels: this.#labels(data, settings, flow), credit: core.nemLabel(data), tag: core.limitTag(data), still: this.motionless, flat: this.config.drawing === "flat",
    });
    this.list(this.shadowRoot.querySelector(".stats"), STAT, this.#stats(data, settings, flow, peak, core.rateNow(data, now, zone)), (node, [name, value, colour, more = ""]) => {
      const [dt, dd] = node.children;
      dt.textContent = name;
      dd.children[0].textContent = value;
      dd.children[1].textContent = more;
      dd.setAttribute("class", colour);
    });
    const check = data.check === true && this.config.check_button !== false;
    this.shadowRoot.querySelector('[data-t="check"]').hidden = !check;
    if (!check) this.#shut();
    this.looked();
  }

  /** Show the check card in a window over the page. It gets a page of its own, for the back button of a phone. */
  #open() {
    if (this.#check) return;
    const { entry, motion } = this.config, dialog = this.shadowRoot.querySelector("dialog"), check = document.createElement("tnb-check-card");
    // This card may show the first home without naming it.
    check.setConfig({ type: "custom:tnb-check-card", entry: entry ?? this.#entry, ...(motion !== undefined && { motion }) });
    check.feed = this.feed;
    check.hass = this.hass;
    this.#check = check;
    this.#pressed = false;
    dialog.append(check);
    dialog.showModal();
    history.pushState({ tnbCheck: true }, "");
    addEventListener("popstate", this.#back);
  }

  #shut() {
    if (!this.#check) return;
    this.#check.remove();
    this.#check = null;
    removeEventListener("popstate", this.#back);
    this.shadowRoot.querySelector("dialog").close();
    this.shadowRoot.querySelector('[data-t="check"]').focus();
    // Not when the window closed because of the back button, or because another page was opened.
    if (history.state?.tnbCheck) history.back();
  }

  /** The words beside the house. Only what is measured or can be calculated, and a hint for the panels. */
  #labels(data, settings, flow) {
    const solar = !settings.solar_power ? "No sensor chosen" : flow.solar === null ? "No reading" : core.powerText(flow.solar);
    return [
      data.solar && { name: "solar", text: solar, note: "Solar" },
      flow.home !== null && { name: "home", text: core.powerText(flow.home), more: core.orMore(flow), note: "Home" },
      flow.grid !== null && { name: "grid", text: core.powerText(flow.grid), note: flow.dir === "out" ? "To TNB" : "From TNB" },
    ].filter(Boolean);
  }

  /** The key numbers: name, value, colour, and small words after the value. What this home does not measure is left out. */
  #stats(data, settings, flow, peak, rate) {
    const solar = data.solar && settings.solar_power, grid = settings.grid_power, out = flow.dir === "out";
    return [
      solar && ["Solar", core.powerText(flow.solar), "gold"],
      solar && grid && ["Home", core.powerText(flow.home), "", core.orMore(flow)],
      grid && [out ? "To TNB" : "From TNB", core.powerText(flow.grid), out ? "gold" : peak === null ? "" : peak ? "orange" : "blue"],
      ["Energy rate now", rate === null ? "—" : `RM${rate.toFixed(4)}`, peak ? "orange" : ""],
      ["Bill so far", core.totalText(data), "count"],
    ].filter(Boolean);
  }

  /** The flat drawing is only made when it is needed. */
  #flat(on) {
    const place = this.shadowRoot.querySelector(".flat");
    if (on && !place.children.length) place.innerHTML = scene.sceneMarkup();
    this.#paint();
  }

  #paint() {
    if (this.#scene && this.shadowRoot.querySelector(".scene")) scene.paint(this.shadowRoot, this.#scene);
  }

  looked() {
    this.#house?.run(this.visible);
  }
}

// ---- the AFA limit ----

class AfaCard extends TnbCard {
  static title = "AFA limit";
  static tall = ["410px", "390px"];
  static meters = ["import"];
  static size = 8;
  static content = `
    <div class="tank"><div class="past"></div><div class="water"><svg class="wave" viewBox="0 0 800 14" preserveAspectRatio="none" aria-hidden="true">
      <path d="M0 7 Q50 -5 100 7 T200 7 T300 7 T400 7 T500 7 T600 7 T700 7 T800 7 V14 H0Z"/></svg></div>
      <div class="mark" data-t="mark"></div><div class="usage"><b data-t="usage"></b><span data-t="since"></span></div></div>
    <div><p class="state" data-t="state"></p><p class="sub" data-t="line"></p></div>`;
  static css = `
    /* It takes the height that the text leaves. With few rows it gets lower, down to what its words need. */
    .pad > .fade { flex: 1 1 auto; min-height: 220px; }
    .fade > * { flex: none; }
    .fade > .tank { flex: 1 1 250px; min-height: 130px; }
    .tank { position: relative; border-radius: 14px; background: var(--tank); color: #fff; overflow: hidden; --fill: #2f6fd0; }
    .near .tank { --fill: #8f5a08; }
    .water { position: absolute; inset: auto 0 0; height: var(--level, 0%); background: var(--fill); transition: height .5s ease, background .4s; }
    /* Above the limit, which cannot be undone, only the part past the mark has another colour. */
    .past { position: absolute; z-index: 1; inset: auto 0 80%; height: var(--past, 0%); background: #8f5a08; transition: height .5s ease; }
    .over .wave { fill: #8f5a08; }
    .wave { position: absolute; left: 0; top: -13px; width: 200%; height: 14px; fill: var(--fill); animation: slide 5s linear infinite; }
    /* The limit is at 80% of the height, so going over it still shows. */
    .mark { position: absolute; z-index: 2; inset: auto 0 80%; padding: 0 12px 3px; border-bottom: 2px dashed #fff; font-size: 13px; font-weight: 600; }
    .usage { position: absolute; z-index: 2; inset: auto 0 16px; text-align: center; }
    .usage b { display: block; font-size: 40px; font-weight: 700; line-height: 1.05; }
    .usage span { font-size: 15px; font-weight: 600; }
    .state { font-size: 20px; font-weight: 700; line-height: 1.3; }
    .near .state { color: var(--amber); }
    @keyframes slide { to { transform: translateX(-50%); } }
  `;

  fill({ data }) {
    const { limit } = data, { title, line, flag } = core.limitText(data);
    this.write("side", core.limitSpan(data));
    this.write("mark", `Limit ${limit.value}`);
    this.write("usage", core.usageText(data));
    this.write("since", `kWh since ${core.dateText(data.cycle.start)}`);
    this.write("state", title);
    this.write("line", line);
    const bar = core.limitBar(data);
    this.shadowRoot.querySelector(".water").style.setProperty("--level", `${round(bar.used + bar.past)}%`);
    this.shadowRoot.querySelector(".tank").style.setProperty("--past", `${bar.past}%`);
    this.flag("over", data.over);
    this.flag("near", flag === "near");
  }
}

const round = (value) => Math.round(value * 10) / 10;

// ---- the bill ----

const LINE = `<div class="line"><div class="row"><dt></dt><dd></dd></div><div class="track"><div class="bar"></div></div></div>`;

class BillCard extends TnbCard {
  static title = "Bill so far";
  static tall = ["480px", "480px"];
  static meters = ["import", "export"];
  static size = 10;
  static content = `<p class="total" data-t="total"></p><dl class="lines"></dl><p class="sub" data-t="note"></p>`;
  static css = `
    .total { font-size: 34px; font-size: min(44px, 16cqw); font-weight: 700; line-height: 1; }
    .lines { flex: 1 1 auto; display: flex; flex-direction: column; gap: 9px; font-size: 15px; }
    /* Beside a longer card the lines share the room, up to a point. */
    .line { flex: 1 1 auto; max-height: 52px; }
    .lines dd { font-weight: 600; white-space: nowrap; }
    .line { --bar: #5b8fe0; }
    .rebate { --bar: #8b96a3; }
    .credit { --bar: #f2b84b; }
    .extra { --bar: #d99a2b; color: var(--amber); }
    .track { height: 6px; margin-top: 3px; border-radius: 3px; background: var(--track); }
    .bar { height: 6px; border-radius: 3px; width: var(--size, 0%); background: var(--bar); transition: width .4s; }
  `;

  fill({ data }) {
    const rows = core.billRows(data), most = Math.max(...rows.map((row) => Math.abs(row.value)));
    this.write("side", core.cycleText(data.cycle));
    this.write("total", core.totalText(data));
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
  static tall = ["140px", "146px"];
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

// ---- the AFA rate ----

const PATIENCE = 10000; // How long an accepted action may take to show up in the data.
const missing = (name, what) => `${what} the entity "${name}", which is turned off or removed.`;

const FORM = `
    .act { display: flex; flex-wrap: wrap; gap: 8px; }
    /* At 16 px an iPhone does not zoom in on it. */
    input {
      box-sizing: border-box; min-height: 44px; flex: 1 1 110px; min-width: 0; max-width: 220px; padding: 0 12px; border-radius: 10px;
      font: inherit; font-size: 16px; color: inherit; background: none; border: 1px solid var(--secondary-text-color);
    }
    input::placeholder { color: var(--secondary-text-color); opacity: .7; }
    input[aria-invalid="true"] { border-color: var(--red); }
    input:focus-visible { outline: 3px solid var(--blue); outline-offset: 2px; }
    .told { font-weight: 600; overflow-wrap: anywhere; outline: none; }
    .told:empty { position: absolute; }
    .told.bad { color: var(--red); }`;
/** Why Home Assistant did not run an action. A refusal of our own comes with a word before it. */
const reasonOf = (error) => error?.message ?? error?.error?.message ?? "no reason given";

class AfaRateCard extends TnbCard {
  static title = "AFA rate";
  static tall = ["260px", "180px"];
  static size = 6;
  // No inputmode: the number keyboard of an iPhone has no minus, which a rebate needs.
  static content = `
    <div><p class="rate"><b data-t="rate"></b> <span class="sub" data-t="unit"></span></p><p class="sub" data-t="line"></p></div>
    <form novalidate data-t="form"><label for="rate">Your own rate, in RM per kWh</label>
      <div class="act"><input id="rate" type="text" autocomplete="off" autocapitalize="off" spellcheck="false" enterkeyhint="done"
        placeholder="0.0379" aria-describedby="told hint"/><button type="submit" class="pill">Use this rate</button></div>
      <p class="sub" id="hint">It applies to the whole of this cycle, and stays until you remove it.</p></form>
    <button type="button" class="pill" data-t="back" hidden>Remove my own rate</button>
    <p class="sub" data-t="then" hidden></p>
    <p id="told" class="told" role="status" tabindex="-1" data-t="told"></p>
    <p class="sub" data-t="missing" hidden></p>`;
  static css = `
    .rate { display: flex; flex-wrap: wrap; align-items: baseline; gap: 0 8px; }
    .rate b { font-size: 34px; font-weight: 700; line-height: 1.1; }
    form { display: flex; flex-direction: column; gap: 6px; }${FORM}
    /* The rate and what to do about it on the left, the form and its answer on the right. */
    @container (min-width: 700px) {
      .pad > .fade { display: grid; grid-template-columns: 1fr 1fr; gap: 14px 32px; align-content: start; }
      .fade > div { grid-area: 1 / 1; }
      form { grid-area: 1 / 2 / span 2; }
      [data-t="back"] { grid-area: 2 / 1; justify-self: start; }
      [data-t="then"] { grid-area: 3 / 1; }
      .told { grid-area: 3 / 2; }
      [data-t="missing"] { grid-column: 1 / -1; }
    }
  `;

  #typed = "";
  #told = { words: "", wrong: "" }; // `wrong`: "typed" or "refused".
  #entry = null; // The home that all of this belongs to.
  #entities = {};
  #afa = null;
  // The last action: `arrived` tells whether the data shows it. "sending", then "sent", "late" or "done".
  #job = null;

  built() {
    const root = this.shadowRoot, input = root.querySelector("input");
    // Only a reload of the integration puts new markup in place. An ordinary update never touches the field.
    input.value = this.#typed;
    input.addEventListener("input", () => {
      this.#typed = input.value;
      if (this.#busy) return;
      this.#job = null; // What the last action did is no longer the subject.
      this.#tell("");
    });
    // Also the Enter key.
    root.querySelector("form").addEventListener("submit", (event) => {
      event.preventDefault();
      this.#use();
    });
    root.querySelector('[data-t="back"]').addEventListener("click", () => this.#back());
  }

  fill({ entry, data, entities }) {
    const { value, line, own } = core.afaText(data);
    if (this.#entry !== null && entry !== this.#entry) {
      this.#job = null;
      this.#told = { words: "", wrong: "" };
      this.#typed = this.shadowRoot.querySelector("input").value = "";
    }
    this.#entry = entry;
    this.#entities = entities;
    this.#afa = data.afa;
    this.write("rate", value);
    this.write("unit", `RM per kWh${data.afa.rate < 0 ? ", a rebate" : ""}`);
    this.write("line", line);
    this.shadowRoot.querySelector("form").hidden = !entities.afa_rate;
    this.write("missing", [
      !entities.afa_rate && missing("AFA Rate", "To set your own rate here, the card needs"),
      own && !entities.use_tnb_afa_rate && missing("Use TNB's AFA Rate", "To remove your own rate here, the card needs"),
    ].filter(Boolean).join(" "));
    this.write("then", own ? "Without your own rate, the one of your webhook or link applies if you have one, otherwise TNB's." : "");
    this.#follow();
    const back = this.shadowRoot.querySelector('[data-t="back"]'), gone = !own || !entities.use_tnb_afa_rate;
    // The focus must not get lost with the button.
    if (gone && this.shadowRoot.activeElement === back) this.shadowRoot.querySelector('[data-t="told"]').focus();
    back.hidden = gone;
  }

  #use() {
    const rate = core.parseRate(this.#typed);
    if (rate === null) return this.#tell(core.rateProblem(this.#typed), "typed");
    return this.#run("number", "set_value", { value: rate }, this.#entities.afa_rate, "AFA Rate", {
      arrived: (afa) => afa.source === "manual" && Math.abs(afa.rate - rate) < 0.00005,
      saving: `Saving ${rate.toFixed(4)} RM per kWh…`, done: `Saved ${rate.toFixed(4)}.`,
    });
  }

  #back() {
    this.#run("button", "press", {}, this.#entities.use_tnb_afa_rate, "Use TNB's AFA Rate", {
      arrived: (afa) => afa.source !== "manual", saving: "Removing your own rate…", done: "Your own rate is removed.",
    });
  }

  get #busy() {
    return this.#job?.at === "sending" || this.#job?.at === "sent";
  }

  async #run(domain, service, data, entity, name, job) {
    if (this.#busy || !entity) return;
    const state = this.hass.states[entity]?.state;
    // Home Assistant leaves such an entity out without an error.
    if (state === undefined || state === "unavailable") {
      this.#tell(`The entity "${name}" is not available right now. Try again later.`, "refused");
      return;
    }
    this.#job = job;
    job.at = "sending";
    this.#tell(job.saving);
    try {
      // Without Home Assistant's own message at the bottom of the page: the card says it.
      await this.hass.callService(domain, service, data, { entity_id: entity }, false);
    } catch (error) {
      if (this.#job !== job) return; // The card shows another home by now.
      this.#job = null;
      this.#tell(`Home Assistant did not confirm this: ${reasonOf(error)}`, "refused");
      return;
    }
    if (this.#job !== job) return;
    job.at = "sent";
    this.#follow();
    if (job.at !== "sent") return;
    setTimeout(() => {
      if (job.at !== "sent") return;
      job.at = "late";
      if (this.#job === job) this.#tell("Home Assistant accepted this, but the change is not here yet.");
    }, PATIENCE);
  }

  /** See whether the last action has arrived in the data, or was undone since. */
  #follow() {
    const job = this.#job;
    if (job && job.at !== "sending") {
      const arrived = job.arrived(this.#afa);
      if (arrived && job.at !== "done") {
        job.at = "done";
        this.#told = { words: job.done, wrong: "" };
      } else if (!arrived && job.at === "done") {
        this.#job = null;
        this.#told = { words: "", wrong: "" };
      }
    }
    this.#tell(this.#told.words, this.#told.wrong);
  }

  #tell(words, wrong = "") {
    this.#told = { words, wrong };
    const root = this.shadowRoot, node = root.querySelector('[data-t="told"]');
    if (!node) return; // In a reload. fill() says it later.
    // Never hidden: screen readers only read out changes in what was there before.
    if (node.textContent !== words) node.textContent = words;
    node.classList.toggle("bad", wrong !== "");
    root.querySelector("input").setAttribute("aria-invalid", wrong === "typed");
    // Not `disabled`, which would take the focus away.
    for (const button of root.querySelectorAll(".pill")) button.setAttribute("aria-disabled", this.#busy);
  }
}

// ---- history ----

const HOUR = 60 * MINUTE;
const LONGEST = 366; // Days in one request.
const WRITTEN = 10 * MINUTE; // After this the statistics have the last hour of a day.
const LOOKED = 10000; // Between two tries when the card is looked at again and again.

/** Energy from Home Assistant's statistics, asked for once for all cards together. */
export class DailyEnergy {
  #kept = new Map();
  #stamps = new Map(); // What the days of these entities were last asked with.

  /**
   * A promise of the days `from` to `to`: { day, import, export }, or null when it did not work. `day` and later ones
   * were not finished when it was asked. Days that were over by then do not change, and are not asked for again.
   * `pause` is the longest time to leave a failure alone. With an older answer, that one stays, with `failed`.
   * Another `stamp` than before says that the past was corrected, after a sync with TNB: then all days are asked for again.
   */
  days(hass, { imports, exports, stamp = "" }, { from, to }, zone, pause) {
    const of = JSON.stringify(["day", imports, exports]).slice(0, -1), known = this.#stamps.get(of) ?? stamp;
    this.#stamps.set(of, stamp);
    if (known !== stamp) for (const [key, kept] of this.#kept) if (key.startsWith(of)) kept.past = true;
    const over = (at) => core.dayOf(new Date(at - HOUR), zone) > to; // Kept for good, so with time to spare.
    return this.#get(["day", imports, exports, from, to], over, pause, async () => {
      const day = core.dayOf(new Date(Date.now() - WRITTEN), zone), parts = [];
      for (let start = from; start <= to; start = core.addDays(start, LONGEST)) {
        const end = core.addDays(start, LONGEST - 1);
        parts.push(this.#ask(hass, [imports, exports], "day", start, end < to ? end : to));
      }
      const rows = await Promise.all(parts), of = (id) => Object.assign({}, ...rows.map((part) => core.dailyKwh(part[id], zone)));
      return { day, import: of(imports), export: exports ? of(exports) : null };
    });
  }

  /** A promise of { month }, the 1st of the first month with statistics or null, or of null when it did not work. */
  first(hass, { imports, exports }, zone, pause) {
    return this.#get(["month", imports, exports], (at, { month }) => month !== null, pause, async () => {
      const rows = await this.#ask(hass, [imports, exports], "month", "2000-01-01");
      const months = [imports, exports].flatMap((id) => Object.keys(core.dailyKwh(rows[id], zone)));
      return { month: months.sort()[0] ?? null };
    });
  }

  /**
   * What is kept, unless it is over an hour old. `lasts` tells of an answer whether it stays right for good.
   * A failure is tried again after 1 minute, 2, 4 and so on up to an hour, or after `pause` if that is sooner.
   */
  #get(parts, lasts, pause = HOUR, ask) {
    const key = JSON.stringify(parts), old = this.#kept.get(key), now = Date.now();
    if (old && !old.past) {
      const wait = old.failed ? Math.min(pause, MINUTE * 2 ** (old.tries - 1), HOUR) : HOUR;
      if (now - old.asked < wait || (old.answer && lasts(old.at, old.answer))) return old.promise;
    }
    // `at` is when the answer was asked for, `asked` when anything was, and `tries` counts the failures in a row.
    const mine = { asked: now, at: old?.past ? 0 : old?.at, answer: old?.answer ?? null, tries: old?.tries ?? 0, failed: false };
    mine.promise = ask().then((answer) => {
      Object.assign(mine, { at: now, answer, tries: 0 });
      return answer;
    }, () => {
      mine.failed = true;
      mine.tries++;
      return mine.answer && { ...mine.answer, failed: true };
    });
    this.#kept.set(key, mine);
    return mine.promise;
  }

  #ask(hass, ids, period, start, end) {
    return hass.callWS({
      // Times without a zone are Home Assistant's own. The day of the end is included.
      type: "recorder/statistics_during_period", start_time: `${start}T00:00:00`, ...(end && { end_time: `${end}T00:00:00` }),
      statistic_ids: ids.filter(Boolean), period, types: ["change"], units: { energy: "kWh" },
    });
  }
}

const DAILY = new DailyEnergy();
const BAR_COLOURS = `
    ha-card { --in: #257de0; --out: #c98500; --theirs: #00937c; }
    ha-card.dark { --in: #338ced; --out: #d28e05; --theirs: #00a888; }`;
const BILL = `<div class="bill"><div class="row"><dt></dt><dd class="used sub"></dd><dd class="cost"></dd></div>
  <svg class="line own" aria-hidden="true"><rect class="ours" height="8" rx="3"/></svg>
  <div class="row theirs"><dt class="sub">TNB's bill</dt><dd class="cost"></dd></div>
  <svg class="line theirs" aria-hidden="true"><rect class="tnb" height="8" rx="3"/></svg></div>`;
const FEW = 4, SOME = 6; // Bills shown at first, on a narrow and on a wide card.

class HistoryCard extends TnbCard {
  static title = "History";
  static tall = ["760px", "440px"];
  static meters = ["import", "export"];
  static size = 14;
  static content = `<div class="parts">
    <section><p class="head" data-t="head" hidden></p><p class="sub" data-t="none" hidden></p><dl class="bills"></dl>
      <button type="button" class="pill more" data-t="more" hidden></button></section>
    <section class="daily"><div class="pick">
        <div class="views" role="group" aria-label="Show the energy of"><button type="button" data-t="by-day">Day</button><button type="button" data-t="by-month">Month</button></div>
        <div class="nav"><button type="button" data-t="back">‹</button><p role="status" data-t="shown"></p><button type="button" data-t="on">›</button></div></div>
      <p class="sub why" data-t="why" hidden></p>
      <div class="chart" hidden>
        <div class="row top"><p class="day" data-t="day"></p><span class="sub" data-t="source"></span></div>
        <p class="keys"><span><i class="in" data-t="colour"></i>From TNB <b data-t="in"></b></span> <span data-t="sent"><i class="out"></i>To TNB <b data-t="out"></b></span></p>
        <p class="keys" data-t="money"><span data-t="bill"></span> <span data-t="theirs"></span></p>
        <p class="tick sub" data-t="top"></p>
        <div class="plot" role="slider" tabindex="0" aria-valuemin="1">
          <svg aria-hidden="true"><rect class="picked" y="0" height="100%"/><g class="days"></g>
            <line class="zero" x1="0" x2="100%"/></svg></div>
        <p class="tick sub exports" data-t="bottom"></p>
        <div class="row sub"><span data-t="first"></span><span data-t="last"></span></div>
        <button type="button" class="pill open-days" data-t="open">Show days</button>
        <p class="sub" data-t="gap" hidden></p>
        <details><summary data-t="all"></summary><ul></ul></details>
      </div></section></div>`;
  /* Bar colours checked with the dataviz palette checker on both surfaces, also for colour blindness. */
  static css = `${BAR_COLOURS}
    /* Past bills and months do not change when a meter gives no reading. */
    .silent:not(.stale) .fade { opacity: 1; filter: none; }
    .silent:not(.stale) .chart:not(.past) { opacity: .7; filter: saturate(.35); }
    .parts { flex: 1 0 auto; display: grid; gap: 24px; }
    section { min-width: 0; }
    /* Beside a longer card the bars take some of the room. */
    .daily, .chart { display: flex; flex-direction: column; }
    .chart, .plot { flex: 1 0 auto; }
    .plot { max-height: 260px; }
    .daily > *, .chart > * { min-width: 0; }
    @container (min-width: 600px) { .parts { grid-template-columns: 1fr 1fr; gap: 32px; } }
    .head { font-weight: 600; margin-bottom: 8px; }
    .bills { display: flex; flex-direction: column; gap: 14px; }
    .bill .row { flex-wrap: wrap; gap: 0 8px; }
    .bill dt:not(.sub), .cost { font-weight: 600; }
    .used { flex: 1; }
    .cost { margin-left: auto; }
    .more { margin-top: 14px; }
    /* The newest few. How many fit beside the chart depends on the width. */
    @container (max-width: 599px) { .bills:not(.all-of-them) .past-few { display: none; } }
    @container (min-width: 600px) { .bills:not(.all-of-them) .past-some, .more.few { display: none; } }
    /* No room for the energy beside the name and the bill: dates are longer than the name of a month. */
    @container (max-width: 340px) { .used { flex: 1 0 100%; order: 1; } }
    @container (min-width: 600px) and (max-width: 750px) { .used { flex: 1 0 100%; order: 1; } }
    @container (max-width: 450px) { .dates .used { flex: 1 0 100%; order: 1; } }
    @container (min-width: 600px) and (max-width: 930px) { .dates .used { flex: 1 0 100%; order: 1; } }
    @container (max-width: 250px) { .bills { font-size: 13px; } }
    .line { display: block; width: 100%; height: 8px; margin-top: 3px; border-radius: 3px; background: var(--track); }
    .theirs { margin-top: 3px; }
    .ours, .in { fill: var(--in); background: var(--in); }
    .tnb { fill: var(--theirs); background: var(--theirs); }
    .both { background: linear-gradient(to top, var(--theirs) 50%, var(--in) 50%); }
    .out { fill: var(--out); background: var(--out); }
    .pick { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px; margin-bottom: 10px; }
    .views { display: flex; }
    .views button { padding: 0 12px; border-radius: 22px 0 0 22px; }
    .views button + button { border-radius: 0 22px 22px 0; border-left: none; }
    .views [aria-pressed="true"] { background: var(--track); font-weight: 600; }
    .nav { flex: 1 1 190px; display: flex; align-items: center; justify-content: space-between; gap: 4px; }
    .nav button { flex: none; width: 44px; padding: 0 0 3px; border-radius: 22px; font-size: 22px; line-height: 1; }
    .nav p { text-align: center; font-weight: 600; }
    @container (min-width: 750px) { .nav { max-width: 270px; } }
    .why { margin-bottom: 8px; }
    .waiting { min-height: 260px; }
    .day { font-size: 16px; font-weight: 600; }
    .keys { display: flex; flex-wrap: wrap; gap: 0 16px; }
    .keys i { display: inline-block; width: 10px; height: 10px; margin-right: 6px; border-radius: 2px; }
    .tick { font-size: 12px; }
    .plot { position: relative; min-height: 131px; cursor: pointer; touch-action: pan-y; border-radius: 4px; }
    .plot:focus-visible, summary:focus-visible { outline: 3px solid var(--blue); outline-offset: 2px; }
    .plot svg { position: absolute; inset: 0; width: 100%; height: 100%; box-sizing: border-box; border-top: 1px solid var(--track); }
    .picked { fill: var(--track); }
    .zero { stroke: var(--secondary-text-color); stroke-width: 1; }
    /* Not finished, or not all of it: an outline with a light filling. */
    .open { fill-opacity: .35; stroke-width: 1.5; }
    .in.open { stroke: var(--in); }
    .out.open { stroke: var(--out); }
    .tnb.open { stroke: var(--theirs); }
    .open-days { align-self: flex-start; margin: 10px 0 4px; }
    details { margin-bottom: -10px; }
    summary { padding: 10px 0; cursor: pointer; }
    ul { margin: 0; padding-left: 18px; }
  `;

  daily = DAILY;
  #ctx = null;
  // What is chosen: days or months, the cycle by its start (null is the present one, also when a new one begins),
  // and the day to read (null is the last one). In Month the year is that of the cycle.
  #view = "day";
  #cycle = null;
  #day = null;
  #all = false; // Every bill is shown, not only the newest.
  // Two questions to the statistics, each { asked, answer }: the promise, and undefined until it is there.
  #key = "";
  #since = {};
  #range = "";
  #energy = {};
  #first = null; // The first day with statistics, once the days around it have been seen.
  #entry = null; // The home that the choice belongs to.
  #lost = false; // The connection was, since the statistics were last asked for,
  #away = true; // or nobody could see the card.
  #cycles = []; // The oldest first.
  #shown = []; // Those in the chart: the chosen one, or all of its year.
  #bars = []; // What can be picked: { day, … } or cycleNumbers().
  #days = null; // dayBars() of what is asked for, which starts before what is shown. Null without an answer.
  #before = false; // There are statistics from before that.
  #lead = 0; // Empty places before them, and all places.
  #places = 1;

  built() {
    const plot = this.shadowRoot.querySelector(".plot");
    const point = ({ clientX }) => {
      const { left, width } = plot.getBoundingClientRect();
      if (!width) return;
      const place = Math.floor((clientX - left) / width * this.#places);
      const at = Math.min(this.#places - 1, Math.max(0, place)) - this.#lead;
      if (at in this.#bars) this.#pick(at); // Days that have not come yet are not there to pick.
    };
    // By touch too: a tap anywhere picks the bar at that place, however thin it is.
    plot.addEventListener("pointerdown", point);
    // Not a month that the mouse only passes on its way to the button below.
    plot.addEventListener("pointermove", (event) => { if (this.#view === "day" || event.buttons) point(event); });
    plot.addEventListener("keydown", (event) => {
      if (event.altKey || event.ctrlKey || event.metaKey) return; // The browser's, e.g. to go back.
      const at = this.#index(), far = this.#view === "day" ? 7 : 3;
      const to = {
        ArrowLeft: at - 1, ArrowDown: at - 1, ArrowRight: at + 1, ArrowUp: at + 1, PageDown: at - far, PageUp: at + far, Home: 0, End: Infinity,
      }[event.key];
      if (to === undefined) return;
      event.preventDefault();
      this.#pick(to);
    });
    const click = (name, act) => this.shadowRoot.querySelector(`[data-t="${name}"]`).addEventListener("click", act);
    click("by-day", () => this.#choose({ view: "day" }));
    click("by-month", () => this.#choose({ view: "month" }));
    click("back", () => this.#step(-1));
    click("on", () => this.#step(1));
    click("open", () => {
      // This button goes away, and the chart too until its days are there. The one for days stays, so it takes the focus.
      this.shadowRoot.querySelector('[data-t="by-day"]').focus({ preventScroll: true });
      this.#choose({ view: "day" });
    });
    click("more", () => {
      this.#all = !this.#all;
      this.#bills(this.#ctx.data);
    });
  }

  fill(ctx) {
    this.#ctx = ctx;
    this.#bills(ctx.data);
    this.looked();
    this.#draw();
  }

  // ---- the choice ----

  /** The chosen cycle, or the present one when it is no longer there. */
  get #chosen() {
    const all = this.#cycles, start = this.#cycle;
    return (start === null ? all : all.filter((cycle) => cycle.start <= start)).at(-1) ?? all[0];
  }

  #choose({ view = this.#view, cycle = this.#chosen }) {
    this.#view = view;
    this.#cycle = cycle.now ? null : cycle.start;
    this.#day = null;
    this.looked(true);
    this.#draw();
  }

  /** The cycle or year that is `by` further, or undefined at the end. Of a year its last cycle. */
  #beside(by) {
    const chosen = this.#chosen;
    if (this.#view === "day") return this.#cycles[this.#cycles.indexOf(chosen) + by];
    const year = (cycle) => cycle.start.slice(0, 4), years = [...new Set(this.#cycles.map(year))];
    const wanted = years[years.indexOf(year(chosen)) + by];
    return wanted && this.#cycles.filter((cycle) => year(cycle) === wanted).at(-1);
  }

  #step(by) {
    const cycle = this.#beside(by);
    if (cycle) this.#choose({ cycle });
  }

  // ---- the statistics ----

  /** The cycles, and the days that are needed for what is chosen: { from, to }, or null. */
  #plan() {
    const { data } = this.#ctx;
    this.#cycles = core.billingCycles(data, this.#first ?? this.#since.answer?.month ?? null);
    const chosen = this.#chosen, year = chosen.start.slice(0, 4);
    this.#shown = this.#view === "day" ? [chosen] : this.#cycles.filter((cycle) => cycle.start.startsWith(year));
    const wanted = this.#view === "day" ? this.#shown : this.#shown.filter(core.needsDays);
    return wanted.length ? { from: core.leadOf(wanted[0].start), to: wanted.at(-1).end } : null;
  }

  /** Ask for the numbers, but only for someone who can see them. `again`: at once if they failed before. */
  looked(again = false) {
    if (this.hass.connected === false) this.#lost = true;
    if (!this.visible) this.#away = true;
    if (!this.#ctx) return;
    const { entry, data, entities, zone } = this.#ctx;
    if (this.#entry !== null && entry !== this.#entry) this.#cycle = this.#day = null;
    this.#entry = entry;
    const ids = { imports: entities.import_energy, exports: data.export ? entities.export_energy : undefined }, key = JSON.stringify([entry, ids]);
    if (key !== this.#key) { // Those were the numbers of other entities, maybe of another home.
      this.#since = {};
      this.#energy = {};
      this.#first = null;
    }
    this.#key = key;
    const days = this.#plan(), range = JSON.stringify(days), stamp = data.tnb_days || data.correcting ? JSON.stringify([data.tnb_days, data.correcting]) : "";
    if (range !== this.#range) this.#energy = {}; // An answer that is still to come belongs to what was chosen before.
    this.#range = range;
    if (!this.visible || !ids.imports || this.hass.connected === false) return;
    const pause = again || this.#lost ? 0 : this.#away ? LOOKED : undefined;
    this.#ask(this.#since, this.daily.first(this.hass, ids, zone, pause));
    if (days) this.#ask(this.#energy, this.daily.days(this.hass, { ...ids, stamp }, days, zone, pause));
    this.#lost = this.#away = false;
  }

  #ask(question, asked) {
    if (question.asked === asked) return;
    question.asked = asked;
    asked.then((answer) => {
      if (question.asked !== asked || (question !== this.#since && question !== this.#energy)) return;
      question.answer = answer;
      this.#learn();
      this.looked();
      this.#draw();
    });
  }

  /** The monthly statistics give the first month only. The days that are read around it tell the first day. */
  #learn() {
    const month = this.#since.answer?.month, { answer } = this.#energy;
    if (!answer || !month || this.#first || JSON.parse(this.#range).from > month) return;
    const [day] = [answer.import, answer.export].flatMap((days) => Object.keys(days ?? {})).sort();
    if (day) this.#first = day;
  }

  // ---- the bills ----

  #bills({ history, cycle, updated, export: exports }) {
    const count = history.length, root = this.shadowRoot, bills = root.querySelector(".bills");
    this.write("head", count ? `Last ${count > 1 ? `${count} bills` : "bill"}, as calculated here` : "");
    this.write("none", count ? "" : `Your first bill appears after ${core.dateText(cycle.end)}.`);
    const most = Math.max(0, ...history.flatMap((bill) => [bill.cost, bill.actual_cost]));
    const draw = (rect, value) => rect.setAttribute("width", `${most && value ? round(value / most * 100) : 0}%`);
    this.list(bills, BILL, history, (node, bill) => {
      const [ours, theirs] = node.querySelectorAll(".cost"), known = bill.actual_cost !== null, place = history.indexOf(bill);
      node.classList.toggle("past-few", place >= FEW);
      node.classList.toggle("past-some", place >= SOME);
      node.querySelector("dt").textContent = core.billPeriod(bill, updated);
      node.querySelector(".used").textContent = core.billEnergy(bill, exports);
      // No line at all for an unknown bill, and an empty one for RM0.00.
      node.querySelector(".own").toggleAttribute("hidden", bill.cost === null);
      ours.textContent = core.money(bill.cost);
      draw(node.querySelector(".ours"), bill.cost);
      theirs.textContent = known ? core.money(bill.actual_cost) : "";
      draw(node.querySelector(".tnb"), bill.actual_cost);
      for (const part of node.querySelectorAll(".theirs")) part.toggleAttribute("hidden", !known);
    });
    bills.classList.toggle("all-of-them", this.#all);
    bills.classList.toggle("dates", history.some((bill) => core.billPeriod(bill, updated).includes(" to ")));
    const more = root.querySelector('[data-t="more"]');
    this.write("more", count > FEW ? (this.#all ? "Show fewer bills" : `Show all ${count} bills`) : "");
    more.classList.toggle("few", count <= SOME);
    more.setAttribute("aria-expanded", this.#all);
  }

  // ---- the chart ----

  #index() {
    const { start } = this.#chosen;
    const at = this.#bars.findIndex((bar) => (bar.cycle ? bar.cycle.start === start : bar.day === this.#day));
    return at < 0 ? this.#bars.length - 1 : at;
  }

  #pick(index) {
    const bar = this.#bars[Math.min(this.#bars.length - 1, Math.max(0, index))];
    if (!bar || bar === this.#bars[this.#index()]) return;
    if (bar.cycle) this.#cycle = bar.now ? null : bar.cycle.start;
    else this.#day = bar.day;
    this.#read();
  }

  /** The buttons over the chart. They work whatever the statistics say. */
  #buttons() {
    const root = this.shadowRoot, month = this.#view === "month", chosen = this.#chosen;
    const button = (name) => root.querySelector(`[data-t="${name}"]`);
    button("by-day").setAttribute("aria-pressed", !month);
    button("by-month").setAttribute("aria-pressed", month);
    button("back").setAttribute("aria-label", month ? "Previous year" : "Previous billing cycle");
    button("on").setAttribute("aria-label", month ? "Next year" : "Next billing cycle");
    // Not `disabled`, which would take the focus away.
    button("back").setAttribute("aria-disabled", !this.#beside(-1));
    button("on").setAttribute("aria-disabled", !this.#beside(1));
    this.write("shown", month ? chosen.start.slice(0, 4) : core.cycleName(chosen));
  }

  /** What there is to say instead of bars, or besides them. */
  #why(some, needed) {
    const { data, entities } = this.#ctx, month = this.#view === "month", { answer } = this.#energy;
    const lost = data.export && !entities.export_energy;
    if (needed && !entities.import_energy) return missing("Import Energy", month ? "The energy of months without a bill needs" : "The energy of each day needs");
    if (needed && answer === undefined) return "Loading the energy…";
    if (needed && answer === null) return month ? "The energy of months without a bill is not available right now." : "Daily energy is not available right now.";
    if (!some) return month ? "No energy is recorded in this year." : "No daily energy is recorded for these days.";
    if (needed && lost) return missing("Export Energy", `The energy to TNB of ${month ? "months without a bill" : "each day"} needs`);
    if (needed && answer.failed) return "Newer energy is not available right now.";
    return this.#since.answer === null ? "Whether there is older energy is not known right now." : "";
  }

  #draw() {
    const root = this.shadowRoot, chart = root.querySelector(".chart");
    if (!chart) return; // In a reload. fill() draws it later.
    const { data, entities, now, zone } = this.#ctx, month = this.#view === "month", needed = this.#plan();
    this.#buttons();
    const answer = entities.import_energy ? this.#energy.answer : undefined, today = core.dayOf(now, zone);
    const loading = Boolean(needed && entities.import_energy && answer === undefined);
    // The days before the first one that is shown tell whether there was a gap.
    const last = needed && needed.to < today ? needed.to : today;
    this.#before = needed ? this.#since.answer?.month < needed.from : false;
    this.#days = answer && needed ? core.dayBars(answer, needed.from, last, data.tnb_days) : null;
    if (month) {
      const sent = Boolean(entities.export_energy);
      this.#bars = loading ? [] : this.#shown.map((cycle) => core.cycleNumbers(cycle, data, { bars: this.#days, before: this.#before, sent }));
      const monthOf = (cycle) => Number(cycle.start.slice(5, 7));
      this.#lead = monthOf(this.#shown[0]) - 1; // So that a year with a few months only has the same places.
      this.#places = this.#lead + this.#shown.length + 12 - monthOf(this.#shown.at(-1));
    } else {
      this.#bars = (this.#days ?? []).filter((bar) => bar.day >= this.#chosen.start);
      this.#lead = 0;
      this.#places = Math.round((Date.parse(this.#chosen.end) - Date.parse(this.#chosen.start)) / (24 * HOUR)) + 1;
    }
    const some = this.#bars.some((bar) => [bar.import, bar.export, bar.cost ?? null].some((value) => value !== null));
    this.write("why", this.#why(some, needed));
    root.querySelector(".why").classList.toggle("waiting", loading);
    chart.hidden = !some;
    chart.classList.toggle("past", !month && !this.#chosen.now);
    if (!some) return;

    const out = data.export && (month || Boolean(entities.export_energy)), slot = 100 / this.#places;
    const most = (side) => core.niceTop(Math.max(0, ...this.#bars.map((bar) => bar[side] || 0)));
    const top = most("import"), bottom = out ? most("export") : 0, scale = 100 / (top + bottom), zero = top * scale; // In % of the plot's height.
    // Even a little is drawn. What the words do not give as an amount is not.
    const little = 1.6, size = (kwh) => (kwh > 0 ? Math.max(little, kwh * scale) : 0);
    const sent = (bar) => (bar.export === 0 && bar.import > 0 ? little : size(bar.export));
    const part = (value) => (value ? `${round2(value)}%` : "0");
    this.list(root.querySelector(".days"), '<g><rect class="in" rx="1.5"/><rect class="out" rx="1.5"/><rect class="tnb" rx="1.5"/></g>', this.#bars, (node, bar) => {
      const [up, down, synced] = node.children, high = size(bar.import), theirs = bar.theirs > 0 ? (core.sourceWords(bar) === "from TNB" ? high : high * bar.theirs / bar.import) : 0, open = (side) => (month ? core.isPart(bar, side) : bar.day >= answer.day);
      const place = { x: `${round2((this.#lead + this.#bars.indexOf(bar) + 0.15) * slot)}%`, width: `${round2(0.7 * slot)}%` };
      const set = (rect, side, more) => {
        for (const [key, value] of Object.entries({ ...place, ...more })) rect.setAttribute(key, value);
        rect.classList.toggle("open", open(side));
      };
      // One bar in two parts, with TNB's below.
      set(up, "import", { y: part(zero - high), height: part(high - theirs) });
      set(synced, "import", { y: part(zero - theirs), height: part(theirs) });
      set(down, "export", { y: part(zero), height: part(out && sent(bar)) });
    });
    const line = root.querySelector(".zero");
    for (const key of ["y1", "y2"]) line.setAttribute(key, part(Math.min(99.6, zero)));
    for (const node of root.querySelectorAll(".exports")) node.hidden = !out;
    this.write("top", `${top} kWh`);
    if (out) this.write("bottom", `${bottom} kWh`);
    this.write("first", month ? "January" : core.dateText(this.#chosen.start));
    this.write("last", month ? "December" : core.dateText(this.#chosen.end));
    const plot = root.querySelector(".plot");
    plot.setAttribute("aria-label", `Energy of each ${this.#view}`);
    plot.setAttribute("aria-valuemax", this.#bars.length);
    root.querySelector(".picked").setAttribute("width", `${round2(slot)}%`);
    root.querySelector('[data-t="open"]').hidden = !month;
    this.write("all", `All ${this.#view}s in words`);
    // The newest first, as the bills.
    this.list(root.querySelector("ul"), "<li></li>", this.#bars.map((_, i) => this.#words(i)).reverse(), (node, words) => {
      node.textContent = words;
    });
    this.#read();
  }

  /** What dayText() needs to know about a day besides its numbers. */
  #about(index) {
    const { data, entities, now, zone } = this.#ctx;
    return {
      today: core.dayOf(now, zone), open: this.#bars[index].day >= this.#energy.answer.day, exports: data.export && Boolean(entities.export_energy),
      after: core.afterGap(this.#days, this.#days.indexOf(this.#bars[index]), this.#before),
    };
  }

  /** The bar in one line. */
  #words(index) {
    const bar = this.#bars[index];
    return this.#view === "month" ? core.cycleLine(bar, this.#ctx.data.export, bar.cycle.start) : core.dayText(bar, this.#about(index));
  }

  /** The picked bar in numbers over the chart, and for screen readers. */
  #read() {
    const root = this.shadowRoot, index = this.#index(), bar = this.#bars[index], month = this.#view === "month";
    const about = month ? null : this.#about(index);
    const words = month ? core.cycleWords(bar, this.#ctx.data.export, bar.cycle.start) : core.dayWords(bar, about);
    this.write("day", month ? words.title : core.dayTitle(bar, about));
    this.write("in", words.import);
    this.write("out", words.export);
    const source = month ? "" : core.sourceText(bar);
    this.write("source", source);
    root.querySelector('[data-t="colour"]').setAttribute("class", !source ? "in" : source.includes("partly") ? "both" : "tnb");
    root.querySelector('[data-t="sent"]').hidden = words.export === "";
    root.querySelector('[data-t="money"]').hidden = !month;
    this.write("bill", words.bill ?? "");
    this.write("theirs", words.theirs ?? "");
    this.write("gap", month ? words.note : about.after ? core.AFTER_GAP : "");
    root.querySelector(".picked").setAttribute("x", `${round2((this.#lead + index) * 100 / this.#places)}%`);
    const plot = root.querySelector(".plot");
    plot.setAttribute("aria-valuenow", index + 1);
    plot.setAttribute("aria-valuetext", this.#words(index));
  }
}

const round2 = (value) => Math.round(value * 100) / 100;

// ---- check with TNB ----

const TYPING = 600; // This long after the last key the card asks what typed figures would do.
const LOOK = 500; // No Yes or Undo for so long after the buttons changed: it can be the second click of a double click.

class CheckCard extends TnbCard {
  static title = "Check with TNB";
  static tall = ["590px", "520px"];
  static meters = ["import"]; // The export only tells whether a meter looks swapped, and has no number here.
  static size = 11;
  static hiddenWords = "This card needs the MyTNB integration. Without it, the card is hidden on the dashboard.";
  static content = `<p class="sub why" data-t="why" hidden></p>
    <div class="views" role="group" aria-label="Billing cycle to check" data-t="which" hidden><button type="button" data-t="current">Running</button><button type="button" data-t="last">Last closed</button></div>
    <div class="result" role="status"><p class="big" data-t="title" hidden></p><p data-t="line" hidden></p><p data-t="using" hidden></p></div>
    <div class="days" data-t="days" hidden><p class="day" data-t="day"></p>
      <p class="keys"><span><i class="ours"></i>Your meter <b data-t="meter"></b></span> <span><i class="tnb"></i>TNB <b data-t="tnb"></b></span></p>
      <p class="sub" data-t="note" hidden></p>
      <div class="plot" role="slider" tabindex="0" aria-label="Your meter and TNB, each day" aria-valuemin="1"></div>
      <div class="row sub"><span data-t="first"></span><span data-t="until"></span></div></div>
    <div data-t="bill" hidden><table><thead><tr><th scope="col">From the bill, kWh</th><th scope="col">Yours</th><th scope="col">TNB</th></tr></thead><tbody></tbody></table>
      <p class="sub" data-t="unused" hidden></p></div>
    <div class="box" data-t="sync" hidden>
      <div><div class="row"><span data-t="what"></span><b data-t="import"></b></div>
        <div class="strip" aria-hidden="true"><i class="tnb"></i><i class="ours"></i></div><p class="sub" data-t="sources"></p></div>
      <form novalidate data-t="confirm" hidden><p data-t="changes" role="status" tabindex="-1"></p>
        <div data-t="fields" hidden><p class="sub" data-t="hint"></p><div class="act">
          <label>Import, kWh<input data-t="billed_import" type="text" inputmode="decimal" autocomplete="off" enterkeyhint="done"/></label>
          <label data-t="export-field">Export, kWh<input data-t="billed_export" type="text" inputmode="decimal" autocomplete="off" enterkeyhint="done"/></label></div></div>
        <p class="new" role="status" data-t="newer"></p>
        <div class="act"><button type="submit" class="pill go" data-t="yes">Yes, sync</button><button type="button" class="pill" data-t="no">Cancel</button>
          <button type="button" class="pill" data-t="other">Type other figures</button></div></form>
      <div class="act" data-t="acts"><button type="button" class="pill" data-t="ask"></button><button type="button" class="pill" data-t="undo">Undo</button></div>
      <p class="sub state" role="status" tabindex="-1" data-t="state"></p>
      <p class="told" role="status" tabindex="-1" data-t="told"></p></div>`;
  static css = `${BAR_COLOURS}
    /* A closed cycle does not change when the meter gives no reading. */
    .silent.past:not(.stale) .fade { opacity: 1; filter: none; }
    .views { display: flex; }
    .views button { padding: 0 14px; border-radius: 22px 0 0 22px; }
    .views button + button { border-radius: 0 22px 22px 0; border-left: none; }
    .views [aria-pressed="true"] { background: var(--track); font-weight: 600; }
    .loading { min-height: 260px; }
    table { width: 100%; border-collapse: collapse; }
    th, td { padding: 6px 0; text-align: right; font-weight: 400; border-top: 1px solid var(--track); }
    thead th { border: 0; color: var(--secondary-text-color); }
    th:first-child { text-align: left; }
    td:last-child { font-weight: 600; }
    .box { border: 1px solid var(--track); border-radius: 10px; padding: 12px; display: grid; gap: 10px; }
    .box b { white-space: nowrap; }
    .strip { display: flex; height: 14px; margin: 6px 0; border-radius: 4px; overflow: hidden; background: var(--track); }
    .strip i { width: var(--part, 0%); }
    form { display: grid; gap: 10px; }
    label { flex: 1 1 110px; max-width: 220px; display: grid; gap: 4px; }
    label input { max-width: none; width: 100%; }
    .go { color: var(--ha-card-background, var(--card-background-color, #fff)); background: var(--primary-text-color); }
    .new { font-weight: 600; color: var(--amber); }
    .new:empty, .state:empty { position: absolute; }
    .state, [data-t="changes"] { outline: none; }${FORM}
    .big { font-size: 34px; font-size: min(34px, 9cqw); font-weight: 700; line-height: 1.1; margin-bottom: 4px; }
    .warn { color: var(--amber); }
    .day { font-size: 16px; font-weight: 600; }
    .keys { display: flex; flex-wrap: wrap; gap: 0 16px; }
    .keys i { display: inline-block; width: 10px; height: 10px; margin-right: 6px; border-radius: 2px; }
    .ours { background: var(--in); }
    .tnb { background: var(--theirs); }
    .unsent { background: repeating-linear-gradient(135deg, var(--track) 0 3px, transparent 3px 6px); opacity: .8; }
    .plot { display: flex; height: 130px; margin-top: 8px; border-bottom: 1px solid var(--secondary-text-color); cursor: pointer; touch-action: pan-y; }
    .plot:focus-visible { outline: 3px solid var(--blue); outline-offset: 2px; }
    .pair {
      flex: 1 1 0; min-width: 0; display: flex; align-items: flex-end; justify-content: center; gap: 1px;
      padding: 0 min(3px, .3cqw); border-radius: 3px 3px 0 0;
    }
    .chosen:not(:only-child) { background: var(--track); }
    .pair i { flex: 1 1 0; min-width: 0; max-width: 40px; height: var(--high, 0%); border-radius: 2px 2px 0 0; }
    .left-out .ours, .left-out .tnb { opacity: .35; }
    /* The stripes have the colour of the picked day's background. */
    .chosen:not(:only-child) .unsent { background: repeating-linear-gradient(135deg, var(--ha-card-background, var(--card-background-color, #fff)) 0 3px, transparent 3px 6px); }
  `;

  #ctx = null;
  #asked = ""; // The home and the update that the last question was for.
  #check; // The answer: undefined until it is there, null when there is none.
  #failed = false;
  #entry = null; // The home that all of this belongs to.
  // What is chosen: "current" or "last", and a day. Null is what checkFirst() says, and the last day that TNB has.
  #which = null;
  #day = null;
  #ticket = 0; // Of the last question.
  // The open confirmation: { which, cycle, answer, fields, newer }. `cycle` and `answer` are what it shows, as they were
  // when they were last looked at. `fields`: the bill can be typed. `newer`: TNB has other figures by now.
  #asking = null;
  #typed = { import: "", export: "" };
  #answer = null; // What typed figures would do: { key, preview }.
  #pause = null;
  #job = null; // The action: { name, done }. Until its result is on the card no other one starts.
  #told = { words: "", bad: false };
  #changed = 0; // When the buttons did, by a click or by the end of an action.

  shows(data) {
    return data.check === true;
  }

  built() {
    for (const side of ["import", "export"]) {
      const input = this.#node(`billed_${side}`);
      // Only a reload of the integration puts new markup in place. An ordinary update never touches the fields.
      input.value = this.#typed[side];
      input.addEventListener("input", () => {
        this.#typed[side] = input.value;
        this.#told = { words: "", bad: false };
        this.#sync();
        clearTimeout(this.#pause);
        this.#pause = setTimeout(() => this.looked(), TYPING);
      });
    }
    this.#node("ask").addEventListener("click", () => this.#open());
    this.#node("undo").addEventListener("click", (event) => { if (!(event.detail > 1)) this.#undo(); });
    // The first click may have been on what was in this place before. The keyboard has no `detail`.
    this.#node("yes").addEventListener("click", (event) => { if (event.detail > 1) event.preventDefault(); });
    this.#node("no").addEventListener("click", () => this.#cancel());
    this.#node("other").addEventListener("click", () => {
      if (this.#job) return;
      this.#asking.fields = true;
      this.#changed = Date.now();
      this.#sync();
      this.#node("billed_import").focus();
    });
    // Also the Enter key.
    this.#node("confirm").addEventListener("submit", (event) => {
      event.preventDefault();
      this.#confirm();
    });
    const plot = this.shadowRoot.querySelector(".plot");
    const point = ({ clientX }) => {
      const { left, width } = plot.getBoundingClientRect();
      if (width) this.#pick(Math.floor((clientX - left) / width * this.#cycle.days.length));
    };
    // A tap anywhere picks the day at that place, however thin its bars are.
    plot.addEventListener("pointerdown", point);
    plot.addEventListener("pointermove", point);
    plot.addEventListener("keydown", (event) => {
      if (event.altKey || event.ctrlKey || event.metaKey) return; // The browser's, e.g. to go back.
      const at = this.#index();
      const to = {
        ArrowLeft: at - 1, ArrowDown: at - 1, ArrowRight: at + 1, ArrowUp: at + 1, PageDown: at - 7, PageUp: at + 7, Home: 0, End: Infinity,
      }[event.key];
      if (to === undefined) return;
      event.preventDefault();
      this.#pick(to);
    });
    for (const which of ["current", "last"]) {
      this.shadowRoot.querySelector(`[data-t="${which}"]`).addEventListener("click", () => {
        if (this.#job) return;
        if (which !== this.#shown) this.#close();
        this.#which = which;
        this.#day = null;
        this.#draw();
      });
    }
  }

  fill(ctx) {
    if (this.#entry !== null && ctx.entry !== this.#entry) {
      this.#check = undefined;
      this.#failed = false;
      this.#ticket++; // An answer that is still to come is about the other home.
      this.#which = this.#day = this.#job = null;
      this.#close();
    }
    this.#entry = ctx.entry;
    this.#ctx = ctx;
    this.looked();
    this.#draw();
  }

  /** Ask once for each update, and only for someone who can see it. After a lost connection, once more. */
  looked() {
    if (this.hass.connected === false) this.#asked = "";
    if (!this.#ctx || !this.visible || this.hass.connected === false) return;
    const { entry, data } = this.#ctx, asked = JSON.stringify([entry, data.updated, this.#bill]);
    if (asked === this.#asked) return;
    this.#asked = asked;
    this.#ask();
  }

  #ask() {
    const ticket = ++this.#ticket, bill = this.#bill;
    this.hass.callWS({ type: "tnb_calculator/check", entry_id: this.#entry, ...bill }).catch(() => null).then((check) => {
      if (ticket !== this.#ticket) return; // A newer question is under way.
      this.#failed = check === null;
      if (check || !this.#check) this.#check = check;
      if (bill) this.#answer = { key: JSON.stringify(bill), preview: check?.typed ?? null };
      this.#follow();
      this.#draw();
    });
  }

  get #shown() {
    const { cycles } = this.#check;
    return cycles[this.#which] ? this.#which : core.checkFirst(this.#check);
  }

  get #cycle() {
    return this.#check.cycles[this.#shown];
  }

  #index() {
    const { days } = this.#cycle, at = days.findIndex((day) => day.day === this.#day);
    if (at >= 0) return at;
    const last = days.map((day) => day.tnb !== null).lastIndexOf(true);
    return last < 0 ? days.length - 1 : last;
  }

  #pick(index) {
    const { days } = this.#cycle, day = days[Math.min(days.length - 1, Math.max(0, index))];
    if (day.day === days[this.#index()].day) return;
    this.#day = day.day;
    this.#read();
  }

  #draw() {
    const root = this.shadowRoot, chart = root.querySelector(".days");
    if (!chart) return; // In a reload. fill() draws it later.
    const check = this.#check, loading = check === undefined;
    this.write("why", loading ? "Loading the comparison…" : !this.#failed ? "" : `${check ? "A newer" : "The"} comparison is not available right now.`);
    root.querySelector(".why").classList.toggle("loading", loading);
    const cycle = check ? this.#cycle : null, days = cycle && !check.choose ? cycle.days : [];
    root.querySelector(".views").hidden = !check || check.choose !== null || !check.cycles.last;
    chart.hidden = !days.length;
    this.flag("past", check && this.#shown === "last");
    const { title, line, warn } = cycle ? core.checkHeadline(cycle, check) : { title: "", line: "", warn: false };
    this.write("side", cycle && !check.choose ? core.checkSpan(cycle) : "");
    this.write("title", title);
    this.write("line", line);
    this.write("using", cycle && !check.choose ? core.usesText(cycle) : "");
    root.querySelector(".big").classList.toggle("warn", warn);
    this.#sync();
    if (!days.length) return;

    for (const which of ["current", "last"]) root.querySelector(`[data-t="${which}"]`).setAttribute("aria-pressed", which === this.#shown);
    // A little air above the highest bar. Without any usage all bars are 0.
    const top = Math.max(...days.flatMap((day) => [day.meter, day.tnb])) * 1.08 || 1;
    // Even a little is drawn.
    const high = (kwh) => `${kwh > 0 ? Math.max(1, round(kwh / top * 100)) : 0}%`;
    this.list(root.querySelector(".plot"), '<div class="pair"><i class="ours"></i><i></i></div>', days, (node, day) => {
      const [ours, theirs] = node.children;
      ours.style.setProperty("--high", high(day.meter));
      theirs.style.setProperty("--high", day.tnb === null ? "100%" : high(day.tnb));
      theirs.setAttribute("class", day.tnb === null ? "unsent" : "tnb");
      node.classList.toggle("left-out", cycle.unknown.includes(day.day));
    });
    this.write("first", core.dateText(days[0].day));
    this.write("until", days.length > 1 ? core.dateText(days.at(-1).day) : "");
    root.querySelector(".plot").setAttribute("aria-valuemax", days.length);
    this.#read();
  }

  /** The picked day in numbers over the bars, and for screen readers. */
  #read() {
    const root = this.shadowRoot, cycle = this.#cycle, index = this.#index(), day = cycle.days[index], { now, zone } = this.#ctx;
    const words = core.checkDay(day, { cycle, until: this.#check.until, today: core.dayOf(now, zone) });
    this.write("day", words.title);
    this.write("meter", words.meter);
    this.write("tnb", words.tnb);
    this.write("note", words.note);
    root.querySelector(".keys").children[1].children[0].setAttribute("class", day.tnb === null ? "unsent" : "tnb");
    root.querySelectorAll(".pair").forEach((node, i) => node.classList.toggle("chosen", i === index));
    const plot = root.querySelector(".plot");
    plot.setAttribute("aria-valuenow", index + 1);
    plot.setAttribute("aria-valuetext", words.text);
  }

  // ---- the sync ----

  #node(name) {
    return this.shadowRoot.querySelector(`[data-t="${name}"]`);
  }

  /** What is typed of the bill, as the action takes it. Null when there is nothing that can be sent. */
  get #bill() {
    if (!this.#asking?.fields) return null;
    const read = core.readBill(this.#typed, this.#ctx.data.export);
    return read.import === undefined ? null : { billed_import: read.import, ...(read.export !== undefined && { billed_export: read.export }) };
  }

  #open() {
    if (this.#job) return;
    const which = this.#shown, cycle = this.#cycle;
    this.#which = which; // It must not go to the other cycle by itself now.
    // Without anything new only the figures of the bill can change something.
    this.#asking = { which, cycle, answer: null, fields: which === "last" && (cycle.ask_bill || !cycle.is_new), newer: false };
    this.#told = { words: "", bad: false };
    this.#changed = Date.now();
    this.#sync();
    this.#node("changes").focus();
  }

  /** Forget the confirmation and all that belongs to it. */
  #close(words = "") {
    clearTimeout(this.#pause);
    this.#asking = this.#answer = null;
    this.#asked = ""; // The same figures can be typed again.
    this.#changed = Date.now();
    this.#typed = { import: "", export: "" };
    this.#told = { words, bad: false };
    for (const side of ["import", "export"]) {
      const input = this.#node(`billed_${side}`);
      if (input) input.value = "";
    }
  }

  #cancel() {
    if (this.#job) return;
    this.#close();
    this.#sync();
    this.#node("ask").focus();
  }

  /** After each answer: the end of an action, and what a refresh does to an open confirmation. */
  #follow() {
    if (this.#job?.done) {
      const { name, refused } = this.#job;
      this.#job = null;
      if (!refused) this.#close(name === "undo_sync" ? "Undone. Your meter's figures are back." : "");
    }
    if (!this.#asking || !this.#check || this.#job) return;
    const { which, cycle: seen } = this.#asking, cycle = this.#check.cycles[which];
    if (this.#check.choose || cycle?.start !== seen.start) {
      this.#close("A new month has begun, so nothing was synced.");
      return;
    }
    // What the meter counts on is shown at once. TNB's own figures have to be looked at before they can be confirmed.
    // With typed figures those are the hours, and the NEM balance that MyTNB has with them.
    const was = this.#asking.answer, is = this.#answer, typed = was?.preview && is?.preview && was.key === is.key;
    if (cycle.mark === seen.mark && !(typed && was.preview.mark !== is.preview.mark)) this.#look();
    else this.#asking.newer = true;
  }

  /** Show the newest figures in the confirmation. */
  #look() {
    Object.assign(this.#asking, { cycle: this.#check.cycles[this.#asking.which], answer: this.#answer, newer: false });
  }

  #confirm() {
    const { which, cycle, newer } = this.#asking ?? {}, { problem } = core.readBill(this.#typed, this.#ctx.data.export), bill = this.#bill;
    if (!which || this.#job || this.#early) return;
    if (newer) {
      this.#look();
      this.#told = { words: "", bad: false };
      this.#changed = Date.now();
      this.#sync();
    } else if (this.#asking.fields && (problem || (!bill && !cycle.is_new))) {
      this.#told = { words: problem ?? "Type the import and the export of the bill first.", bad: true };
      this.#sync();
    } else if (this.#ready) this.#run("sync_with_tnb", { cycle: which, entry_id: this.#entry, ...bill, mark: (bill ? this.#preview.preview : cycle).mark });
  }

  /** Whether the buttons are too new for a click that was meant for them. Also right when the clock is set back. */
  get #early() {
    return Math.abs(Date.now() - this.#changed) < LOOK;
  }

  #undo() {
    if (!this.#job && !this.#early && this.#cycle.can_undo) this.#run("undo_sync", { cycle: this.#shown, entry_id: this.#entry });
  }

  /** What the typed figures would do, once that is known for just these. */
  get #preview() {
    const answer = this.#asking?.answer;
    return answer && answer.key === JSON.stringify(this.#bill) ? answer : null;
  }

  /** Whether the confirmation shows what Yes would do. */
  get #ready() {
    const { cycle, newer } = this.#asking;
    return !newer && (this.#bill ? this.#preview?.preview?.can_sync === true : cycle.can_sync && cycle.is_new);
  }

  async #run(name, data) {
    const job = this.#job = { name, done: false, refused: false };
    this.#told = { words: "", bad: false };
    this.#sync();
    try {
      // Without Home Assistant's own message at the bottom of the page: the card says it.
      await this.hass.callService("tnb_calculator", name, data, undefined, false);
    } catch (error) {
      if (this.#job !== job) return; // The card shows another home by now.
      const reason = reasonOf(error), own = /^Validation error: (.*?)\.?$/s.exec(reason); // Home Assistant cuts the full stop.
      job.refused = true;
      this.#told = { words: own ? `${own[1]}.` : `Home Assistant did not confirm this: ${reason}`, bad: true };
    }
    if (this.#job !== job) return;
    job.done = true;
    // The result, or what has changed when it was refused. The last answer can be from before it.
    this.#ask();
  }

  /** Everything from the bill down. */
  #sync() {
    const root = this.shadowRoot, box = this.#node("sync");
    if (!box) return; // In a reload. fill() draws it later.
    const { data } = this.#ctx, check = this.#check, cycle = check && !check.choose ? this.#cycle : null, focused = root.activeElement;
    const table = cycle ? core.billTable(cycle, Boolean(data.nem)) : { rows: [], note: "" };
    this.#node("bill").hidden = !table.rows.length;
    this.list(root.querySelector("tbody"), '<tr><th scope="row"></th><td></td><td></td></tr>', table.rows, (row, words) => {
      [...row.children].forEach((node, i) => { node.textContent = words[i]; });
    });
    this.write("unused", table.note);
    // While TNB has sent nothing, the words above say all there is.
    box.hidden = !cycle || !(cycle.days.some((day) => day.tnb !== null) || cycle.synced_at || cycle.correcting || cycle.totals.until);
    if (box.hidden) return;

    const { updated } = data, which = this.#shown, { totals } = cycle, asking = this.#asking, busy = this.#job !== null, name = core.checkName(cycle);
    this.write("what", `Import, ${name}${which === "current" ? " so far" : ""}`);
    this.write("import", core.kwhExactly(totals.import));
    this.write("sources", core.sourcesText(totals));
    const part = totals.tnb && totals.import ? Math.min(100, round(totals.tnb / totals.import * 100)) : 0, [theirs, ours] = root.querySelector(".strip").children;
    theirs.style.setProperty("--part", `${part}%`);
    ours.style.setProperty("--part", `${totals.import && totals.tnb !== null ? round(100 - part) : 0}%`);

    this.#node("confirm").hidden = !asking;
    if (asking) this.#consequences(asking, name);
    const say = (key, words) => { if (this.#node(key).textContent !== words) this.#node(key).textContent = words; };
    say("newer", asking?.newer && !this.#told.words ? "TNB's figures have changed since you opened this." : "");
    say("yes", asking?.newer ? "Show the new figures" : "Yes, sync");
    say("ask", cycle.is_new ? `Sync ${which === "current" ? "with TNB" : name}` : totals.bill ? "Type other figures" : "Add the bill's figures");
    // Of the last month the figures of the bill can still be added or put right.
    this.#node("ask").hidden = !cycle.can_sync || !(cycle.is_new || which === "last");
    this.#node("undo").hidden = !cycle.synced_at || !(cycle.can_undo || cycle.correcting);
    this.#node("acts").hidden = Boolean(asking) || (this.#node("ask").hidden && this.#node("undo").hidden);
    // Not `disabled`, which would take the focus away.
    for (const button of root.querySelectorAll(".pill")) button.setAttribute("aria-disabled", busy);
    if (asking && !asking.newer && !(this.#ready || this.#incomplete)) this.#node("yes").setAttribute("aria-disabled", true);
    if (!cycle.can_undo) this.#node("undo").setAttribute("aria-disabled", true);
    say("state", busy ? (this.#job.name === "undo_sync" ? "Undoing…" : "Syncing…") : asking ? "" : core.syncState(cycle, which, updated));
    // Never hidden: screen readers only read out changes in what was there before.
    say("told", this.#told.words);
    this.#node("told").classList.toggle("bad", this.#told.bad);
    // The focus must not get lost with a button that has gone.
    const lost = focused && ["ask", "undo"].some((key) => this.#node(key) === focused && (asking || focused.hidden));
    const closed = focused && !asking && ["yes", "no", "other", "changes", "billed_import", "billed_export"].some((key) => this.#node(key) === focused);
    if (lost || closed) this.#node(this.#told.words ? "told" : asking ? "changes" : "state").focus();
  }

  /** Whether Yes only says what is still to be typed. */
  get #incomplete() {
    const { fields, cycle } = this.#asking;
    return fields && !this.#bill && (!cycle.is_new || Boolean(core.readBill(this.#typed, this.#ctx.data.export).problem));
  }

  /** What Yes would do, in words, and the fields for the bill. */
  #consequences({ which, cycle, fields }, name) {
    const { export: exports } = this.#ctx.data, bill = this.#bill, answer = this.#preview;
    const text = (typed) => core.syncText(cycle, which, { exports, typed });
    const both = exports ? "both the import and the export" : "the import";
    this.write("changes", this.#incomplete ? `Type ${both} of the bill to see what changes.`
      : !bill ? (cycle.can_sync ? text(null) : cycle.why)
      : !answer ? "Working out what changes…"
      : !answer.preview ? "What changes is not known right now. It is asked for again with the next update."
      : !answer.preview.can_sync ? answer.preview.why
      : text({ import: bill.billed_import, export: bill.billed_export, answer: answer.preview }));
    const why = cycle.bill && !cycle.bill.fits ? cycle.bill.why : cycle.bill ? "" : "MyTNB does not have the import and export of the bill.";
    this.#node("fields").hidden = !fields;
    const without = cycle.bill?.fits ? "Leave them empty to use the figures that are known." : "Leave them empty to sync by the hour.";
    this.write("hint", [why, `You can type them from the bill of ${name}, peak and off-peak together.`, cycle.is_new && without].filter(Boolean).join(" "));
    this.#node("export-field").hidden = !exports;
    this.#node("other").hidden = which !== "last" || fields;
    for (const side of ["import", "export"]) this.#node(`billed_${side}`).setAttribute("aria-invalid", this.#told.bad && fields && this.#incomplete);
  }
}

// ---- solar ----

class SolarCard extends TnbCard {
  static title = "Solar";
  static tall = ["250px", "170px"];
  static meters = ["import", "export"]; // The credit is never more than the charges of the usage.
  static size = 5;
  static hiddenWords = "This card needs an export sensor. Without it, the card is hidden on the dashboard.";
  static content = `<p class="sent"><b data-t="sent"></b> <span data-t="since"></span></p>
    <dl class="facts"><div class="row"><dt>Credit on this bill</dt><dd data-t="credit"></dd></div>
      <div class="row"><dt>NEM balance</dt><dd data-t="balance"></dd></div></dl>
    <p class="none" data-t="none"></p>
    <p class="sub explains">The NEM balance is the credit left over after your past bills and this one. <span data-t="expires"></span></p>`;
  static css = `
    .sent b { display: block; font-size: 34px; font-weight: 700; line-height: 1.1; color: var(--gold); }
    .facts { display: flex; flex-direction: column; gap: 6px; font-size: 15px; }
    .none { font-size: 15px; }
    .facts dd { font-weight: 600; white-space: nowrap; }
    /* Three numbers beside each other. */
    @container (min-width: 700px) {
      .pad > .fade { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px 32px; align-content: start; }
      .facts { display: contents; }
      .facts .row { flex-direction: column-reverse; align-items: flex-start; justify-content: flex-end; gap: 0; }
      .facts dt { font-size: 14px; }
      .facts dd { font-size: 34px; font-weight: 700; line-height: 1.1; }
      .fade > .sub { grid-column: 1 / -1; }
    }
  `;

  shows(data) {
    return data.export;
  }

  fill({ data }) {
    const { sent, credit, balance } = core.solarTexts(data);
    this.write("side", core.cycleText(data.cycle));
    this.write("sent", sent);
    this.write("since", `sent to TNB since ${core.dateText(data.cycle.start)}`);
    this.write("credit", credit);
    this.write("balance", balance);
    this.write("expires", core.expiryText(data));
    const off = core.withoutNem(data);
    this.write("none", off ? "No NEM credit" : "");
    for (const part of [".facts", ".explains"]) this.shadowRoot.querySelector(part).hidden = off;
  }
}

// ---- the editor ----

const LABELS = { entry: "Home to show", drawing: "Drawing", check_button: "Button for the check with TNB", motion: "Motion" };
const DRAWINGS = [{ value: "3d", label: "3D" }, { value: "flat", label: "Flat, for slow screens" }];

/** The settings of every card. The entry is only asked for when there is a choice, or when the chosen one is gone. */
export function editorSchema(entries, chosen, isHouse = false) {
  const gone = entries.length && chosen && !entries.some((entry) => entry.entry_id === chosen);
  const options = entries.map((entry) => ({ value: entry.entry_id, label: entry.title }));
  return [
    ...(entries.length > 1 || gone ? [{ name: "entry", selector: { select: { mode: "dropdown", options } } }] : []),
    ...(isHouse ? [{ name: "drawing", selector: { select: { mode: "dropdown", options: DRAWINGS } } }, { name: "check_button", selector: { boolean: {} } }] : []),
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
    const entries = this.feed.entries ?? [], { entry, motion, type, drawing, check_button: button } = this.#config;
    // New objects make the form draw again, also while someone picks from its list.
    const filled = JSON.stringify([entries.map((e) => [e.entry_id, e.title]), entry, motion, drawing, button]);
    if (filled === this.#filled) return;
    this.#filled = filled;
    this.#form.schema = editorSchema(entries, entry, type === "custom:tnb-home-card");
    this.#form.data = {
      entry: entry ?? entries[0]?.entry_id, motion: motion !== false && motion !== "off", drawing: drawing === "flat" ? "flat" : "3d", check_button: button !== false,
    };
  }

  #make() {
    const form = document.createElement("ha-form");
    form.computeLabel = (field) => LABELS[field.name];
    form.addEventListener("value-changed", (event) => {
      event.stopPropagation?.();
      const { entry, motion, drawing, check_button: button } = event.detail.value, config = { ...this.#config };
      delete config.entry;
      delete config.motion;
      delete config.drawing;
      delete config.check_button;
      // What is the same as without a setting is not written down.
      if (entry && entry !== this.feed.entries?.[0]?.entry_id) config.entry = entry;
      if (motion === false) config.motion = false;
      if (drawing === "flat") config.drawing = drawing;
      if (button === false) config.check_button = false;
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
define("tnb-home-card", HomeCard, "house", "Your home with its power flow, the AFA limit and key numbers.");
define("tnb-afa-card", AfaCard, "AFA limit", "Usage against the AFA limit, and what happens above it.");
define("tnb-bill-card", BillCard, "bill so far", "The bill of this cycle, line by line.");
define("tnb-rates-card", RatesCard, "today's rates", "Today's peak and off-peak hours, and now. For the Time of Use tariff.");
define("tnb-afa-rate-card", AfaRateCard, "AFA rate", "The AFA rate and where it comes from, with a field for your own.");
define("tnb-history-card", HistoryCard, "history", "Your last 12 bills, and the energy of each day or month.");
define("tnb-check-card", CheckCard, "check with TNB", "Your meter beside TNB's own figures, day by day. For homes with the MyTNB integration.");
define("tnb-solar-card", SolarCard, "solar", "Energy sent to TNB, the credit on this bill and the NEM balance. For homes with an export sensor.");

/** When the other files are there. Not for a second copy of this file, whose cards are not the ones in use. */
export const ready = customElements.get("tnb-home-card") !== HomeCard ? null : FILES.start().then((files) => {
  [core, scene, house] = files;
  for (const card of WAITING) draw(card);
  WAITING.clear();
});

console.info("TNB Calculator cards");
