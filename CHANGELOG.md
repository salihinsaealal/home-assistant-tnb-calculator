# Changelog

All notable changes to TNB Calculator will be documented in this file.

## [5.2.1] - 2026-12-31

### Added
- **The check with TNB from the house.** With the MyTNB integration, the home card has a button **TNB check**
  at its top right. It opens the whole check in a window, with **Sync** and **Undo**. So a small dashboard
  does not need the card **Check with TNB** any more. The card itself stays as it is. To hide the button,
  edit the home card and turn off **Button for the check with TNB**.
- **New Year on the house.** On 1 January, confetti falls by day, and there are fireworks in the sky from
  dusk. With reduced motion there is one still picture.
- **Christmas beside the house.** On 25 December, the tree at the road has lights, baubles and a star, with
  a few gifts below it. The house itself stays as it is.
- New Year and Christmas show in every home, also without a Calendarific API key.

### Changed
- **"Close to TNB".** When your meter and TNB are at most 5% apart, or 3 kWh if that is at most a third of
  TNB's figure, the check says so without a warning colour. Before, it said "Differs from TNB". The difference, and hours that your meter missed, are
  still in the line below.
- **Deepavali is beside the house too.** Oil lamps stand along the road, and the tree has warm lights. The
  kolam and the garlands on the house are gone. Hari Raya, Chinese New Year, Merdeka and Malaysia Day look
  as before.

## [5.2.0] - 2026-12-31

**New: check your meter against TNB's own figures, and use those instead when your meter is wrong.**
The solar credit is corrected too.

### Before you update
- **Solar homes: your running bill and your NEM balance can change.** The balance is worked out again
  from this year's bills, unless you have set it yourself since the last one. It can become lower, but
  never higher. Compare it with your last TNB bill, and correct it with `calibrate_nem_balance` if
  needed. Bills of closed months stay as they are, unless you sync the last one with TNB. Its bill then
  uses the solar credit that the month before left.
- **Solar without NEM?** Turn off **My solar export is under NEM** in Configure after the update.
- **Did you paste the dashboard before?** Paste `dashboards/tnb_calculator_cards.yaml` again to get the
  new card, or add only that card: **TNB: check with TNB**.

### Added
- **Check with TNB,** a new card. It shows your meter beside TNB's figures, day by day, and says if
  they tally, differ, or if your meter looks swapped. It needs the separate
  [MyTNB](https://github.com/feiming/homeassistant-MyTNB) integration, which is made by
  someone else and is optional. Without it, the card is hidden. TNB's data is about two days late.
- **Sync.** It replaces your meter's import by TNB's in every hour that TNB has. Other hours and the
  export stay from your meter. You see the import and the bill before and after, and nothing changes
  until you confirm. There is no automatic sync.
  - It works for the running month and for the last closed one.
  - The past hours of TNB Calculator's own energy sensors are corrected in Home Assistant's history.
    Your meter's own history does not change, so an Energy dashboard that reads your meter directly
    keeps its figures.
- **TNB's bill for the last closed month.** With its import and export, the month gets exactly those
  figures. On Time of Use, MyTNB cannot read them from the bill, so you type them in. They are optional.
- **Undo** brings back your meter's figures, the bill and the NEM balance, and keeps what was counted
  since. It is possible until the next month closes.
- **TNB's data in its own colour.** In the **Day** view of the History card, import from TNB is green.
  The bill card says up to which day the usage is from TNB.
- **Actions** `tnb_calculator.sync_with_tnb` and `tnb_calculator.undo_sync`, for automations.
- **A setting for NEM,** in setup and in Configure. It is on unless you turn it off. When it is off,
  your export is shown but gives no credit.
- **The NEM credit on the house,** beside the TNB pole. In December it says when the credit expires.

### Changed
- **The NEM balance is used on the next bill.** Before, it was only shown and only grew. It expires on
  31 December, as with TNB.

### Fixed
- **Home power without a solar reading.** When the solar sensor is offline, the house shows what the home
  buys from TNB: as the home's power at night, and as "1,650 W or more" by day. Before, it showed nothing.
- **Solar credit:** export is credited only up to the kWh you imported, and the rest goes on to the
  next month in kWh. Before, all of the export was credited, and the rest was worked out from money.
  Each line of the credit is now rounded, as on TNB's bill. Checked against two real Time of Use bills.

## [5.1.0] - 2026-12-29

**New: a 3D house on the home card.** Bills are calculated as before.

### Added
- **A 3D house** with the light of the day: morning, day, evening and night. It has the decorations
  for Hari Raya, Chinese New Year, Deepavali, Merdeka and Malaysia Day too.
- **Light runs through every cable that carries power:** from the panels, through the home and the
  meter, to or from TNB. More power means more and faster light. The colour says whose power it is:
  gold is your solar power, orange is TNB at the peak rate, blue is TNB at the off-peak rate, and
  grey is TNB when there is no peak rate.
- **Watts beside the panels, the home and the TNB pole.** Below 340 px they are only under the picture.
  For all of them, choose your grid and solar power sensors in Configure > **Dashboard cards**.
- **Storms, haze and half-cloudy skies,** next to clouds and rain. In Configure > **Dashboard cards**,
  **Weather source** takes any weather integration in your Home Assistant, such as Met.no,
  OpenWeatherMap or Pirate Weather, which has the data of MerrySky.
- **A bar with your usage** against the AFA limit, on the home card.
- **A flat drawing for slow screens.** Edit the home card and set **Drawing** to **Flat**, or use
  `drawing: flat` in YAML. The card also uses it by itself when the pictures do not load.

### Changed
- **The AFA limit is calmer.** The flag, the red light and the red border are gone, because usage in a
  cycle never goes down again, so the alarm stayed on until the next bill. Now you are warned before
  the limit, while you can still do something. After it, the card says **AFA applies** with the extra
  cost, the power you buy glows brighter, and what is over the limit is amber.
- The flat house has a modern look.
- **Dashboard cards** in Configure is already open while you have not chosen anything there.

### Fixed
- **Solar power was hard to follow:** it moved only on a short piece of cable, always at one speed. Now
  it runs from the panels to your home and to TNB, faster with more power. It also moves while you
  sell power without a solar sensor.

## [5.0.2] - 2026-12-26

Bills are calculated as before.

### Added
- **Day and Month in the History card.** It replaces "Last 30 days".
  - **Day** shows each day of a billing cycle. Tap a bar to see its energy from and to TNB.
  - **Month** shows each billing cycle of a year. Tap a bar to see its energy and its bill, then
    **Show days** to open it.
  - The arrows go back as far as Home Assistant has the energy of your meter, or a bill is kept.
    Older months without a bill show their energy only.

### Changed
- **The dashboard uses wide screens better:** three columns instead of two, and cards beside each
  other are equally high. **AFA rate** and **Solar** are lower on a wide screen. Did you paste the
  dashboard before? The cards get better by themselves, but for the new arrangement you have to
  paste `dashboards/tnb_calculator_cards.yaml` again.
- **On a phone** all cards have the same margins, and the History card shows the 4 newest bills. The
  button below them shows the others.

### Fixed
- **"Configuration error" on phones:** the cards no longer wait for all their files before Home
  Assistant can show them. If a file does not load, they try again by themselves.
- **A meter without a reading:** its card says "since" only if the time of the last reading is known.
  The first 15 minutes after a start no longer end early when Home Assistant starts again.
- **Solar card:** without a reading from the import meter and nothing counted in this cycle, the NEM
  balance shows "—" and not a number that is not known yet.

## [5.0.1] - 2026-12-26

### Changed
- **New icon:** a meter ring in the off-peak and peak colours of the cards, with a bolt in the middle.
  It comes with the integration, so Home Assistant 2026.3 or newer shows it. Older versions keep the
  old icon. If you still see the old one after the update, reload the page in your browser.

## [5.0.0] - 2026-12-26

**New: an animated dashboard, your own AFA rate, and entities sorted into devices.** Bills are
calculated as in 4.5.1. All entity IDs, their history and your totals stay.

### Before you update
- **Make a backup** of Home Assistant first.
- **Coming from 4.5.0 or older?** Read the 4.5.1 notes below too. Your costs will change.
- **Automations that target the whole TNB Calculator device** now reach only the entities that are
  still on that device, because the others moved to new devices. Choose the new device in the
  automation, or choose the entity itself. Automations that use entities are not affected.
- **Did you ever use your own server for the AFA rate?** The link in the **AFA API URL** field now
  works, so its rate can replace TNB's after the update. A URL that you once gave to
  `fetch_afa_rate` can be in that field too. To see it, open the device **TNB Calculator Rates & AFA**.
  To use TNB's rate, clear the field.
- **Did you set the rate with `set_afa_rate`?** If that rate is in use when you update, it becomes
  your own rate. It now stays until you remove it.
- **Going back to 4.5.x later:** your totals stay. But if **Auto Fetch Tariffs** is on, 4.5.x loses
  your own AFA rate and your link at its next fetch. The link is also lost if the rate of another
  URL, given to `fetch_afa_rate`, is in use at that time. The new cards do not work in 4.5.x. Their
  dashboard resource stays and points to a missing file. To remove it, go to Settings > Dashboards,
  open **Resources** in the three dots menu, and delete the line with `tnb-cards.js`. If you do not
  see **Resources**, turn on **Advanced mode** in your user profile.

### Added
- **Dashboard cards.** Seven cards come with the integration. You need nothing else from HACS:
  - **House:** your home with day and night, the power flow, the meter and the bill so far. A flag
    shows when you are close to the AFA limit or above it.
  - **AFA limit**, **Bill so far**, **Today's rates**, **AFA rate**, **History** (last 12 bills and
    last 30 days) and **Solar**.
  - The rates card is only shown with Time of Use, and the solar card only with an export sensor.
  - When you pass the AFA limit, the red light around the house runs for about 3 seconds and then
    stops. The flag and a thin red border stay. You can turn off motion for each card.
  - If a meter gives no reading for 15 minutes, the cards that use it turn pale and say since when.
- **A ready dashboard:** `dashboards/tnb_calculator_cards.yaml`. Paste it once. The steps are in
  [dashboards/README.md](dashboards/README.md). You may need to reload the page in your browser once
  after the update.
- **Settings for the cards:** in Configure, open **Dashboard cards** and choose your grid power
  sensor, solar power sensor and weather. All are optional, and none of them changes your bill.
  - For grid power, a positive number means buying from TNB. If your meter shows the opposite, turn
    on **Grid power is negative when buying**.
  - Peak colours and festive decorations need Time of Use, so a Calendarific API key.
- **AFA Rate** (`number.tnb_calculator_afa_rate`): shows the rate in use. Type another one to use your
  own. It applies to the whole of the present billing cycle and to later ones, also in a new month,
  until you remove it. Closed cycles keep the rate they had.
- **Use TNB's AFA Rate** (`button.tnb_calculator_use_tnb_afa_rate`): removes your own rate.
  On the AFA rate card, the button is called **Remove my own rate**.

### Changed
- **Entities are sorted into devices:** TNB Calculator, Bill, Energy, Today, Solar, and Rates & AFA.
  The new devices start in the same area as the old one.
- **Your own AFA rate no longer needs Auto Fetch to be off.** The switch does not touch it.
- **The first of these that exists is used as the AFA rate:**
  1. your own rate
  2. a rate from the webhook, or from a URL given to `fetch_afa_rate` or `fetch_all_rates`
  3. the rate from your saved link (**AFA API URL**)
  4. TNB's published rate
  5. the rates built into this version
- **`reset_tariff_rates`** now also clears your own AFA rate and your link. As before, it clears your
  AFA threshold and needs `RESET` in its confirm field.
- **`fetch_afa_rate` without a URL** now fetches from your saved link.
- **`effective_url`** of the AFA API URL field is empty without a link. It named the default server
  before, although TNB's own rate is used.
- **No solar entities without solar:** new installs without an export sensor do not get them.
  Existing installs keep the ones they have.

### Fixed
- **The AFA API URL field works.** The link is fetched when you save it and then once a week, also
  with Auto Fetch on. If a fetch fails, the last rate stays, and the `problem` attribute says why.
- **`compare_with_bill`** shows the actual cost in the history at once, not at the next update.
- **The log no longer shows the URL** that you give to `fetch_all_rates`. It can hold a password.

## [4.5.1] - 2026-12-26

**Your costs will change after this update, because the old ones were wrong.** Example for
800 kWh in December 2026 (ToU: 240 kWh peak, 560 kWh off-peak):

| Tariff | 4.5.0 | 4.5.1 |
|---|---|---|
| General (non-ToU) | RM345.88 | RM328.62 |
| ToU, if 4.5.0 had the current AFA rate | RM386.64 | RM317.46 |
| ToU, if 4.5.0 still used its built-in January AFA rate | RM309.66 | RM317.46 |

So some bills go down and some go up. The current billing cycle is worked out
again with the new rules. Months that are already closed are not.

### Before you update
- **Home Assistant 2024.12 or newer is required.**
- **Meters in Wh or MWh:** counting starts again from the present reading, because 4.5.0 did not
  convert these units. Totals recorded so far are not corrected. You can correct the current cycle
  with `set_import_energy_values` (and `set_export_energy_values` for solar).
- **Set the AFA rate yourself, or fetch it from your own server?** That rate wins over TNB's only
  while the **Auto Fetch Tariffs** switch is off. With the switch on, TNB's rate takes over again at
  the next restart, reload or weekly refresh.
  - To keep your own rate: turn the switch off **first** (turning it off clears the rate), then set
    or fetch your rate, and leave the switch off.
  - To follow TNB automatically: run `reset_tariff_rates` once, and stop any automation that sets
    the rate.

### Fixed
- **AFA, the RM10 retail charge and service tax start at the right usage.** TNB's limit is 800 kWh
  from 1 September to 31 December 2026, and 600 kWh before and after that. Exactly 800 kWh is still
  free of all three. **The limit for 2027 is not confirmed.** Until TNB announces it, 600 kWh is used.
- **AFA follows each month's rate**, instead of January's rate all year.
- **General tariff:** now includes AFA, and the higher energy rate above 1,500 kWh.
- **ToU:** service tax is charged only on usage above the limit, and KWTBB no longer includes AFA
  or the RM10.
- **Billing cycles over a month end** use the rate and limit of each month.
- **Solar credit** uses the same energy rate as your import, so the higher one above 1,500 kWh.
  This rule has not been checked against a real solar bill. If yours differs, please open an issue.
- **Totals no longer freeze after a restart** (#8). Outages, restarts and meter glitches do not stop
  recording, and an impossible jump is not added unless you choose to count it. If your totals were
  frozen, the update usually counts the missed usage itself, or asks you in Settings > Repairs.
  Compare your total with your meter before you add anything by hand.
- **Monthly peak and off-peak** now follow when the energy was used, not when the reading arrived.
- **Today's figures** leave out yesterday's part of a gap that ran past midnight.
- **Configure opens again** on current Home Assistant (#7). The export meter and the Calendarific key
  can now be cleared there.
- **Changing the billing day never resets your totals at once.** The present cycle ends the day before
  the new day next comes, or at its normal end if that is earlier.
- **Predictions, daily averages and Days Until Reset** follow your real billing cycle.
- **1 January is off-peak even if the holiday list could not be fetched.**

### Added
- **AFA Threshold** (`number.tnb_calculator_afa_threshold`): shows the limit in use. It changes by
  itself, but you can also set it, for example when TNB announces 2027. Your value applies from the
  first day of the present month until you change it. `reset_tariff_rates` clears it.
- **Notice for January:** Home Assistant shows one in Settings > Repairs while the 2027 limit is not
  confirmed.
- **Daily rate check:** AFA rates up to December 2026 are built in. The integration also reads TNB's
  public rate file once a day, whether Auto Fetch is on or off. No user data is sent. For AFA and
  the limit, the tariff server is now only a backup, used when TNB's file cannot be read.
- **Replace your meter without losing data:** go to Configure and choose the new meter. Do not delete
  the entry. Totals, history, NEM balance and settings are kept. If a jump notice is open, answer it
  **before** you replace the meter, or that amount is dropped (it is written to the log). A meter
  replaced before 4.5.1 is not recovered.

### Changed
- **Impossible jumps** now appear in Settings > Repairs, with **Count it** and **Ignore it**, instead
  of as a notification. Later usage keeps counting while you decide. The "Accept Spike Reading"
  button does the same as Ignore it.
- **High Usage Alert** turns on 50 kWh below the limit (750 kWh until
  31 December 2026). Usage Tier and the savings
  advice also follow the limit.
- **Billing Start Day** is changed in Configure. The entity only shows it, and is now under Diagnostics.
- **Units:** only meters in kWh, Wh or MWh can be chosen. Others, such as GWh and MJ, are refused.
- **Net Energy's long-term statistics** now follow the sensor, including below zero. They show a step
  after the update and go back towards zero at each new billing cycle. Import and export statistics
  are not affected.
- **Tariff server 3.1.1** (`tnb-afa-scraper`, a separate service): keeps its saved rates when a fetch
  fails, `/refresh` contacts TNB at most once in 10 minutes, and `/debug` is off by default.

## [4.5.0] - 2026-07-14

### Added
- **Spike indicator sensor** (`sensor.tnb_calculator_spike_detected`): New diagnostic sensor
  that shows `on` when a spike is currently blocking data, `off` when all clear. Visible on
  the integration page under Diagnostics.
- **Persistent notification**: HA now fires an alert banner when a spike is first detected,
  with details on which sensor is blocked and steps to resolve. Notification auto-dismisses
  when the spike is resolved.
- **Smart button availability**: The "Accept Spike Reading" button is now greyed out
  (unavailable) when no spike is active. It becomes pressable only when a spike is actually
  blocking data.

### Fixed
- **Button now takes effect immediately**: Previously, pressing "Accept Spike Reading"
  required waiting up to 5 minutes for the sensors to reflect the change (due to
  dual-coordinator architecture). Now triggers an integration reload so sensor values
  update instantly.

## [4.4.9] - 2026-07-14

### Fixed
- **Spike detection infinite rejection loop**: Sensor going offline then reconnecting
  (router reboot, WiFi dropout, HA restart) caused delta to exceed the 10 kWh threshold,
  resulting in permanent rejection of all subsequent readings. The system now uses a
  **time-aware threshold** — allowed delta scales with elapsed offline time. If the sensor
  was offline for 2 hours, it correctly accepts the catch-up energy. No data lost.
- **Auto-recovery safety net**: After 3 consecutive rejections, the baseline silently resets
  to the current sensor value to break infinite loops even when timestamps are stale or
  missing.

### Added
- **"Accept Spike Reading" button**: New diagnostic button entity on the integration page
  under Diagnostics. Shows spike status in attributes. Press to manually force-accept a
  blocked reading as the new baseline.
- **Spike status attributes** on `import_energy` sensor: `spike_blocked`, `spike_blocked_value`,
  `consecutive_rejections` — visible on the sensor card for transparency.

## [4.4.8] - 2026-05-17

### Fixed
- **Critical: Baseline corruption during router/integration reconnects**
  - Integration now preserves last known sensor baseline when sensors temporarily unavailable
  - Prevents spike detection errors after network interruptions or integration reloads
  - Adds diagnostic warning logs when baseline preservation occurs
  - Protects against data loss during: router resets, HA restarts, integration reloads, network issues, device reboots
  - See `ROUTER_RESET_FIX.md` for detailed explanation and prevention strategies

## [4.4.7] - 2026-04-10

### Fixed
- Added missing `ideal_import_kwh_tou` and `ideal_import_kwh_non_tou` values to the early-return fallback path in the optimization calculation, preventing these sensors from showing as unavailable when the fallback is triggered (PR #4, contributor @zubir2k)

## [4.4.6] - 2026-02-28

### Fixed
- KWTBB and Service Tax are now correctly added outside the NEM floor, ensuring they are always payable even when NEM credits fully offset the base import charge
- Today cost sensors no longer show zero for solar/NEM users with small daily import

## [4.4.5] - 2026-02-28

### Fixed
- NEM export credits are capped at import base charges (prevents negative bills; matches TNB billing behavior)
- Holiday cache no longer grows across years; stale year entries are pruned on load

### Added
- `sensor.tnb_calculator_nem_excess_kwh`: NEM excess credit carried forward (kWh)
- Persistent NEM credit balance across billing months + `tnb_calculator.calibrate_nem_balance` service
- `sensor.tnb_calculator_monthly_bill`: current month bill with last-12-month history in attributes
- `tnb_calculator.calibrate_monthly_cost` service to store actual bill cost for current or historical months

### Changed
- AFA manual override now accepts negative values (rebates)

## [4.4.4] - 2025-12-18

### Fixed
- **Accurate Daily Peak/Off-Peak Tracking**
 - `sensor.tnb_calculator_today_import_peak_kwh` and `sensor.tnb_calculator_today_import_offpeak_kwh` now show **actual usage timing**, not estimates.
 - **Always true:** `today_import_peak_kwh + today_import_offpeak_kwh == today_import_kwh` (within rounding).

### Added
- **Delta-Based Daily Accumulation**
 - Daily totals now accumulate from deltas (like monthly), ensuring accuracy across restarts.
 - New `_split_delta_by_period()` helper for boundary-aware peak/off-peak allocation.

- **Boundary-Aware Splitting**
 - Correctly handles 2PM and 10PM boundary crossings within update intervals.
 - Properly splits energy when an update spans peak/off-peak transition.
 - Weekends and holidays are fully off-peak (uses same logic as `peak_period` sensor).

### Changed
- **`today_cost_tou`** now uses the corrected daily peak/off-peak split for more accurate cost calculation.
- Daily bucket no longer stores `import_start`/`export_start`; uses `last_update_ts` for boundary tracking.

### Unchanged
- Monthly calculations (`import_peak_energy`, `import_offpeak_energy`, `total_cost_tou`, `total_cost_non_tou`) remain unchanged.
- AFA optimization logic remains unchanged.

## [4.4.3] - 2025-12-18

### Added
- **Separate ToU and Non-ToU Recommendation Entities**
 - `sensor.tnb_calculator_ideal_import_kwh_tou` ToU-specific recommendation
 - `sensor.tnb_calculator_ideal_import_kwh_non_tou` Non-ToU recommendation
 - Each model computes its own target independently (no forced agreement).

- **Option B Gating: Only Recommend When It's Value**
 - Only recommends increasing usage if label is `saves_money`, `super_value`, or `value`.
 - If extra kWh isn't worth it (`normal`/`expensive`), sensor stays at current usage.

- **New `stay_put` Zone and Label (Z2-B)**
 - When you're near 550-600 kWh band but extra kWh isn't good value, zone becomes `stay_put`.
 - Clear messaging: "No value in adding kWh."

- **Normalized Attribute Keys**
 - Unit-suffixed keys: `*_myr`, `*_kwh`, `*_myr_per_kwh`
 - New `_round_rate()` helper: rates now use 3 decimal places.
 - Backward-compatible aliases retained for existing templates/automations.

### Changed
- **Per-Model Zones**: Each model (ToU/non-ToU) now has its own `zone` attribute.
- **Rate-Based Labels** now include `stay_put` for near-threshold cases.
- **Explanation Messaging** updated for `stay_put` and clearer guidance.

### Backward Compatible
- Existing sensors and automations continue to work unchanged.
- Primary sensor (`ideal_import_kwh`) still follows ToU-first when enabled.

## [4.4.2] - 2025-12-17

### Changed
- **AFA Optimization: Marginal Rate Approach**
 - `ideal_import_kwh` now recommends a **practical target** (550-600 kWh range) based on lowest marginal cost.
 - Target is always **>= current import** no more impractical "0 kWh ideal" suggestions.
 - Search uses 5 kWh steps for efficiency (11 candidates max).

### Added
- **Rate-Based Labels** for intuitive decision making:
 - `saves_money` Using more reduces your bill (AFA weird zone).
 - `super_value` Extra kWh costs 25% of your average rate.
 - `value` Extra kWh costs 60% of your average rate.
 - `normal` Extra kWh costs around your average rate.
 - `expensive` Extra kWh costs more than your average rate.

- **Rich Attributes on Optimization Sensors**
 - Both **ToU** and **non-ToU** metrics exposed via attributes.
 - New attributes: `avg_rate_now`, `avg_rate_target`, `marginal_rate_to_target`, `primary_label`, `primary_model`.
 - `afa_explanation` shows rate-based messaging with clear RM/kWh figures.

### Improved
- **Proportional ToU Distribution**: When simulating future kWh, delta is distributed proportionally to current peak/offpeak ratio.
- **Edge Case Handling**: Robust handling for import >= 600, import <= 0, and negative average rates (solar users).
- **Debug Logging**: Added debug-level logging for AFA optimization validation.

### Backward Compatible
- Existing sensors and automations continue to work unchanged.
- Binary sensors (`afa_weird_zone`, `afa_value_zone`) still function based on the new labels.

## [4.4.1] - 2025-12-13

### Added
- **AFA Optimization & Sweet-Spot Sensors**
 - `sensor.tnb_calculator_ideal_import_kwh` ideal monthly import (gross kWh) that minimises total bill.
 - `sensor.tnb_calculator_savings_if_ideal_kwh` potential MYR savings if usage moves towards ideal import.
 - `sensor.tnb_calculator_afa_optimization_savings` compares current bill vs hypothetical 600 kWh bill.
 - `binary_sensor.tnb_calculator_afa_weird_zone` ON when more usage towards 600 kWh actually lowers the bill.
 - `binary_sensor.tnb_calculator_afa_value_zone` ON when extra kWh up to 600 are very cheap per kWh (good value).
 - `sensor.tnb_calculator_afa_explanation` short zone state with full explanation in attributes.

### Improved
- Updated the prebuilt dashboard with an **AFA Optimization** section.
- README updated with automation examples and cleaner release notes formatting.

## [4.4.0b2] - 2025-12-11 (Beta)

### Improved
- **AFA Explanation Sensor UX**
 - Sensor state now shows a short zone label (`normal`, `weird`, `value`, `above_threshold`).
 - Full human-readable explanation moved into an `explanation` attribute.
 - Keeps the device sensor list clean while retaining detailed guidance for dashboards.

- **Dashboard: AFA Optimization Section**
 - Added a dedicated card in `dashboards/tnb_calculator_dashboard.yaml` for:
 - `sensor.tnb_calculator_ideal_import_kwh`
 - `sensor.tnb_calculator_savings_if_ideal_kwh`
 - `sensor.tnb_calculator_afa_optimization_savings`
 - `sensor.tnb_calculator_afa_explanation`
 - `binary_sensor.tnb_calculator_afa_weird_zone`
 - `binary_sensor.tnb_calculator_afa_value_zone`

- **Documentation & Automations**
 - README now documents the AFA optimization sensors and adds example automations for:
 - High bill alert
 - AFA weird zone alert
 - AFA value zone alert
 - Monthly summary including AFA zone.

## [4.4.0b1] - 2025-12-11 (Beta)

### Added
- **AFA Optimization & Sweet-Spot Sensors**
 - `sensor.tnb_calculator_ideal_import_kwh` ideal monthly import (gross kWh) that minimises total bill.
 - `sensor.tnb_calculator_savings_if_ideal_kwh` potential MYR savings if usage moves towards ideal import.
 - `sensor.tnb_calculator_afa_optimization_savings` compares current bill vs hypothetical 600 kWh bill.
 - `binary_sensor.tnb_calculator_afa_weird_zone` ON when more usage towards 600 kWh actually lowers the bill.
 - `binary_sensor.tnb_calculator_afa_value_zone` ON when extra kWh up to 600 are very cheap per kWh (good value).
 - `sensor.tnb_calculator_afa_explanation` human-readable explanation of the current AFA situation (normal/weird/value/above 600 kWh).

### Notes
- All new sensors are **read-only optimizations** based on existing monthly import/export and tariff data.
- They do not alter calculations for existing sensors; they only provide guidance for optimising usage around the 600 kWh AFA threshold.

## [4.0.1] - 2025-10-09

### Fixed
- **Service UI Default**: `adjust_import_energy_values` distribution now correctly defaults to "Auto" instead of "Proportional"

---

## [4.0.0] - 2025-10-09

### Major Release - Configuration & Calibration Overhaul

This major version brings significant improvements to configuration management, calibration workflows, and billing cycle customization.

### Added
- ** Dynamic Configuration Updates**: API key and billing start day changes now apply immediately without requiring integration deletion/re-add
 - Options flow properly merges with config entry data
 - Coordinator refreshes configuration on every update cycle
 - ToU mode activates instantly when API key is added via reconfigure
- ** Billing Start Day Status Sensor**: New `sensor.tnb_calculator_billing_start_day_status` displays active billing day with pending changes
 - Shows format: `"1 (-> 4 next cycle)"` when a change is staged
 - Exposes `billing_start_day_active`, `billing_start_day_configured`, and `billing_start_day_pending` attributes
 - Pending changes activate at the next billing cycle boundary
- ** Improved Calibration Services**: Enhanced user experience for energy value adjustments
 - Distribution options reordered: Auto Peak Only Off-Peak Only Proportional Manual
 - Default distribution changed to "Auto" (detects based on current time)
 - Simplified service descriptions with clear delay information
 - All services now use `async_refresh()` for consistency

### Improved
- ** Service Registration**: Fixed `async_request_refresh()` `async_refresh()` in reset_storage service
- ** Calibration Workflow**: 
 - Values save to storage immediately
 - Sensor display updates on next coordinator refresh (~5 minutes)
 - Users informed: "Values update immediately in storage but sensor display has a delay. For instant sensor refresh, reload the integration."
- ** Configuration Persistence**: Billing start day and API key changes persist across integration reloads
- ** Service UI Polish**: 
 - Cleaner field descriptions
 - "Proportional" now labeled as "split by current peak/off-peak ratio"
 - Removed verbose examples from descriptions

### Fixed
- ** Service UI Not Showing**: Corrected method call preventing service registration from completing
- ** ToU Mode Not Updating**: Fixed coordinator not detecting API key additions after initial setup
- ** Billing Day Visibility**: Pending billing start day changes now surface in both number entity attributes and dedicated status sensor

### Technical Changes
- Merged `entry.data` and `entry.options` in `async_setup_entry()` for unified configuration
- Added `async_reload_entry()` update listener for automatic reload on options changes
- Coordinator now updates `_import_entity`, `_export_entity`, `_api_key`, and `_billing_start_day` on every refresh
- Billing number entity displays active day while exposing configured/pending values in attributes
- New `TNBBillingStartDayStatusSensor` class for formatted billing day status display

### Breaking Changes
- None - All changes are backward compatible

---

## [3.7.3b1] - 2025-10-07 (Beta)

### Added
- **Prediction Method Sensor**: New diagnostic sensor showing which prediction algorithm is active (Cost Trend or Hybrid).
- **Configuration Scenario Sensor**: New diagnostic sensor displaying setup type (Import Only, Import+Export, ToU, Non-ToU).

### Improved
- **Prediction Accuracy**: Switched from kWh projection to direct cost averaging for more realistic monthly forecasts.
 - Formula: `(current_cost / days_elapsed) days_in_month 5%`
 - Example: RM 3.00 over 4 days = RM 0.75/day 30 = RM 22.50 RM 1.13
 - Eliminates inflated predictions on early days of the month.
- **Prediction Attributes**: Added `prediction_tolerance`, `prediction_range_min`, and `prediction_range_max` to show confidence bounds.

### Fixed
- **Optional Config Inputs**: Config flow now properly accepts blank export sensors and Calendarific API keys without validation errors.

## [3.7.2] - 2025-10-04

### Fixed
- Updated `hacs.json` metadata and version strings to align with HACS default-store requirements.

## [3.7.1] - 2025-10-03

### Fixed
- Restored `CONF_YEAR` constant to prevent setup failures on recent Home Assistant versions.

## [3.7.0] - 2025-10-03

### Added
- **Bubble Dashboard Template**: New `dashboards/tnb_calculator_dashboard.yaml` featuring Bubble Card quick metrics and ApexCharts graphs.

### Improved
- **Documentation**: README and info cards now explain how to import the dashboard as a dedicated view or merge it into existing dashboards.

## [3.6.2] - 2025-10-03

### Added
- **Reset Service**: `tnb_calculator.reset_storage` clears cached totals, historical months, and holidays after typing `RESET` for confirmation.

## [3.6.1] - 2025-10-03

### Added
- **Holiday Diagnostics**: `sensor.tnb_cached_holidays_count` now exposes `cached_holidays` and `cached_holidays_last_fetch` attributes listing every cached date for quick cross-checking.

## [3.6.0] - 2025-10-03

### Added
- **Validation Status Sensor**: New diagnostic sensor reporting configuration issues detected at runtime.

### Improved
- **Config Flow Guardrails**: Import/export entities now validated for device class, state class, units, and numeric state inputs before setup.
- **Calendarific API Checks**: Setup and options flows provide specific errors for invalid keys, rate limits, timeouts, or connectivity issues.
- **Runtime Diagnostics**: Coordinator logs validation warnings and exposes them via the `validation_status` sensor.

### Fixed
- **Graceful Sensor Handling**: Coordinator no longer silently zeroes bad readings issues are flagged for visibility.

## [3.5.1] - 2025-10-03

### Fixed
- **Diagnostic Sensors**: Resolved Home Assistant entity registry error caused by using string `entity_category` values. Diagnostic sensors are now registered using `EntityCategory.DIAGNOSTIC` and appear correctly after reload.
- **Version Metadata**: Bumped integration and device `sw_version` to 3.5.1 for accurate reporting.

## [3.4.2] - 2025-10-03

### Fixed
- **Critical Bug**: Fixed "cannot access local variable 'monthly_import'" error
 - Moved monthly variable definitions BEFORE daily calculations that use them
 - Daily tracking now works correctly without crashes
 - Error occurred when daily data tried to use monthly_import before it was defined

## [3.4.1] - 2025-10-03

### Fixed
- **Manifest Validation**: Removed invalid `homeassistant`, `ssdp`, and `zeroconf` keys from manifest.json
 - These keys are not allowed in HACS custom integrations
 - Fixes Hassfest validation errors

## [3.4.0] - 2025-10-03

### Added
- ** Daily Usage Tracking**: Track today's consumption and costs
 - `sensor.tnb_today_import_kwh` - Today's total import
 - `sensor.tnb_today_export_kwh` - Today's total export 
 - `sensor.tnb_today_net_kwh` - Today's net usage
 - `sensor.tnb_today_cost_tou` - Today's cost (ToU)
 - `sensor.tnb_today_cost_non_tou` - Today's cost (Non-ToU)
 - `sensor.tnb_today_import_peak_kwh` - Today's peak import (diagnostic)
 - `sensor.tnb_today_import_offpeak_kwh` - Today's off-peak import (diagnostic)
 
- ** Automation Helpers**: Binary sensors for smart automations
 - `sensor.tnb_peak_period` - Currently in peak hours (on/off)
 - `sensor.tnb_high_usage_alert` - Approaching 600 kWh tier (on/off)
 - `sensor.tnb_holiday_today` - Today is a public holiday (on/off)
 
- ** Status Sensors**:
 - `sensor.tnb_tier_status` - Current usage tier ("Below 600 kWh", "600-1500 kWh", "Above 1500 kWh")

### Improved
- **Automatic Daily Reset**: Daily counters reset at midnight automatically
- **Smart Peak/Off-Peak Estimation**: Daily peak/off-peak split estimated from monthly patterns
- **Persistent Daily Data**: Today's usage survives restarts

### Technical
- Added `_daily_data` storage structure
- Added `_day_changed()` and `_create_day_bucket()` methods
- Daily data stored alongside monthly data in same storage file
- Backward compatible with v3.3.0 storage format

## [3.3.0] - 2025-10-01 **STABLE RELEASE**

### Added
- ** Hybrid Cost Prediction System**: Smart end-of-month bill prediction (from v3.2.0)
 - Method 2 (Current Trend) + Method 3 (Historical Average)
 - 8 new prediction sensors with automatic learning
 - Tier-aware calculations (600 kWh, 1500 kWh thresholds)
 - Confidence indicators (High/Medium/Low)

### Fixed
- **Holiday Compliance**: Fixed holiday detection to match TNB's official 15-holiday list exactly
 - Added New Year's Day (Jan 1) - TNB official holiday that Calendarific was missing
 - Removed Hari Raya Haji Day 2 - TNB only recognizes 1 day (not 2)
 - Result: Exactly 15 holidays matching TNB's tariff schedule
 - Dynamic Islamic dates still fetched from Calendarific API annually

### Technical
- Historical data storage (last 12 months)
- Enhanced month-end processing
- Automatic data migration from v3.1.x

## [3.2.0] - 2025-10-01

### Added
- ** Hybrid Cost Prediction System**: Smart end-of-month bill prediction
 - **Method 2 (Current Trend)**: Projects based on this month's usage pattern with tier-aware calculations
 - **Method 3 (Historical Average)**: Learns from past 3 months of actual usage
 - **Hybrid Intelligence**: Automatically weights predictions based on data availability
 - Early month (days 1-7): 70% history, 30% trend
 - Mid month (days 8-20): 60% trend, 40% history 
 - Late month (days 21+): 80% trend, 20% history
 - **Prediction Confidence**: "High" (3+ months data), "Medium" (1-2 months), "Low" (no history)
- **New Prediction Sensors** (8 total):
 - `sensor.tnb_predicted_monthly_cost` - Smart hybrid prediction (main)
 - `sensor.tnb_predicted_monthly_kwh` - Projected total consumption
 - `sensor.tnb_predicted_from_trend` - Prediction from current month pattern
 - `sensor.tnb_predicted_from_history` - Prediction from historical average
 - `sensor.tnb_prediction_confidence` - Confidence level indicator
 - `sensor.tnb_daily_average_cost` - Average daily cost
 - `sensor.tnb_daily_average_kwh` - Average daily consumption
 - `sensor.tnb_days_remaining` - Days until monthly reset
- **Historical Data Storage**: Automatically saves last 12 months of usage data
 - Stores: total kWh, cost, peak/offpeak split, export
 - Saved at end of each month before reset
 - Used for trend analysis and improved predictions

### Improved
- **Smarter Predictions**: Accounts for TNB tariff tier changes (600 kWh, 1500 kWh thresholds)
- **Automatic Learning**: Gets more accurate each month as historical data builds up
- **Peak/Off-Peak Aware**: Maintains your actual usage patterns in projections

### Technical
- Added `calendar` module import for month calculations
- Added `_historical_months` storage dictionary
- Added `_last_calculated_cost` tracking for historical data
- Enhanced `_month_changed()` to save historical data before reset
- New `_calculate_predictions()` method with hybrid algorithm
- Storage format v3: includes `historical_months` field

## [3.1.4] - 2025-10-01

### Summary
This release finalizes all critical fixes and improvements from v3.1.0-3.1.3.
All ToU calculation bugs fixed, data persistence improved, and migration logic enhanced.

### Verified
- ToU calculation matches reference Excel template exactly
- Non-ToU calculation matches reference template exactly
- Storage migration works correctly from v3.0.x to v3.1.x
- Data persists across restarts, updates, and delete/re-add
- Holiday caching with daily refresh working properly
- No ConfigEntryNotReady warnings

## [3.1.3] - 2025-10-01

### Fixed
- **Storage Migration**: Fixed migration from v3.0.x to v3.1.x storage format
 - Old format stored monthly data directly, new format wraps it with holiday cache
 - Migration now detects and converts old format automatically
 - Preserves all existing monthly data during upgrade
- **KeyError on 'month'**: Fixed crash when loading invalid or empty storage data
 - Validates monthly_data has required 'month' and 'year' keys before loading
 - Creates new bucket if storage data is invalid

### Technical
- Enhanced `_load_monthly_data()` to handle both old and new storage formats
- Added validation checks before setting `_monthly_data`

## [3.1.2] - 2025-10-01

### Fixed
- **ConfigEntryNotReady Exception**: Moved entity validation to `__init__.py` before platform forwarding
 - Prevents warning: "raises exception ConfigEntryNotReady in forwarded platform sensor"
 - Proper retry mechanism when entities are not yet available
 - Cleaner error handling and logging

### Technical
- Entity validation now happens in `async_setup_entry` in `__init__.py`
- Removed redundant exception handling from `sensor.py`

## [3.1.0] - 2025-10-01

### Fixed
- **ToU Cost Calculation**: Fixed bug where ToU cost was incorrectly lower than non-ToU during peak hours
 - Export energy allocation now properly capped at actual export total
 - Prevents phantom export rebates when export_total is zero
- **Meter Reset Handling**: Enhanced delta calculation to properly handle daily/monthly meter resets

### Improved
- **Holiday Caching**: Implemented robust daily API refresh with persistent storage
 - Fetches entire year of holidays once per day (uses only ~3% of free API quota)
 - Holiday cache now persists across Home Assistant restarts
 - Graceful fallback to cached data if API is unavailable
- **Data Persistence**: Changed storage identifier to use import entity instead of entry_id
 - Data now survives integration delete/re-add operations
 - Automatic migration from old storage format for existing users
 - More reliable data preservation across configuration changes

### Technical
- Storage format updated to include holiday cache and fetch timestamp
- Added automatic migration logic for seamless upgrades
- Improved logging for holiday fetch operations and data migration

## [2.0.0] - 2024-09-30

### Major Changes
- **Simplified Configuration**: Now only requires import/export entities and optional Calendarific API key
- **Automatic ToU Detection**: ToU mode is automatically enabled when API key is provided
- **InternalPeak/Off-Peak Splitting**: Integration now handles peak/off-peak splitting internally based on TNB schedule and holidays
- **Enhanced Sensor Coverage**: Added 20+ detailed cost breakdown sensors for ToU mode

### Added
- Automatic peak/off-peak energy splitting based on TNB ToU schedule (2PM-10PM weekdays)
- Holiday-aware off-peak detection using Calendarific API
- Detailed cost breakdown sensors: generation charges, AFA, capacity, network, retailing, ICT, service tax, KWTBB
- NEM rebate sensors: peak, off-peak, capacity, network rebates
- Rate sensors showing current tariff rates for all components
- Insentif leveling rebate calculations
- HACS compliance badges and improved documentation

### Changed
- **BREAKING**: Removed separate ToU entity configuration requirements
- **BREAKING**: Removed manual ToU enable/disable option
- Simplified setup process to just import/export + optional API key
- Updated UI strings and configuration flow
- Enhanced error handling and validation

### Technical Improvements
- Refactored sensor architecture to support dynamic sensor creation
- Improved monthly reset logic with better delta calculations
- Enhanced holiday caching for better API efficiency
- Better handling of meter resets and edge cases
- Comprehensive cost calculation following TNB tariff template

### Migration Notes
- Existing installations will need reconfiguration due to breaking changes
- Remove old ToU-specific entity configurations
- Simply provide Calendarific API key to enable ToU mode

## [1.0.0] - 2024-09-25

### Added
- Initial release of TNB Calculator integration
- Support for both ToU and non-ToU tariff calculations
- Monthly billing cycle with automatic reset on 1st of each month
- Calendarific API integration for Malaysian holiday detection
- Comprehensive cost breakdown with multiple sensor entities
- Export energy credit calculations for solar users
- Configurable through Home Assistant UI
- HACS compatibility for easy installation

## [Unreleased]

### Planned
- Additional tariff support
- Cost prediction features
- Advanced reporting
