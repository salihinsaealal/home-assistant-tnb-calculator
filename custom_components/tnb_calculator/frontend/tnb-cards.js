// TNB Calculator cards. Served and loaded by the integration; no build step, no libraries.
// tnb-core.js holds the words and sums, tnb-scene.js the drawing. This file is the cards.

// The other files get the same ?v= as this one, so a change never meets an old copy.
const HERE = new URL(import.meta.url);
const load = (name) => import(new URL(name + HERE.search, HERE).href);
await Promise.all([load("./tnb-core.js"), load("./tnb-scene.js")]);

console.info("TNB Calculator cards");
