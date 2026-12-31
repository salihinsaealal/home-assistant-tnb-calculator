<div align="center">

<img src="icon.png" alt="TNB Calculator" width="200"/>

# TNB Calculator for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)
[![GitHub Release](https://img.shields.io/github/release/salihinsaealal/home-assistant-tnb-calculator.svg)](https://github.com/salihinsaealal/home-assistant-tnb-calculator/releases)
[![License](https://img.shields.io/github/license/salihinsaealal/home-assistant-tnb-calculator.svg)](LICENSE)
[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-donate-ff813f.svg)](https://buymeacoffee.com/salihin)
[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=salihinsaealal&repository=home-assistant-tnb-calculator&category=integration)

**Calculate your TNB (Tenaga Nasional Berhad) electricity costs in Malaysia**

Supports both Time of Use (ToU) and non-ToU tariffs with accurate monthly billing calculations

<img src="https://raw.githubusercontent.com/salihinsaealal/home-assistant-tnb-calculator/master/images/dashboard.webp" alt="The TNB Calculator dashboard: a house with solar panels selling to TNB, the AFA limit, the bill so far, the history by day, today's rates, the AFA rate and solar" width="100%"/>

<sub>The dashboard that comes with the integration, with example data</sub>

</div>

---

## What's New in v5.2.1

### Check your meter against TNB's own figures

- **Check with TNB** — A new card shows your meter beside TNB's figures, day by day, and says if they tally. It needs the separate [MyTNB](https://github.com/feiming/homeassistant-MyTNB) integration, which is made by someone else and is optional. Without it, the card stays hidden and you miss nothing else. [How it works](#check-with-tnb)
- **The check opens from the house** — With MyTNB, the home card has a button **TNB check**. It opens the whole check in a window, so a small dashboard does not need a card for it.
- **New Year and Christmas** — Fireworks and confetti on 1 January, and a lit tree at the road on 25 December, in every home. Deepavali has moved from the house to the road and the tree too.
- **Sync, and Undo** — Did your meter miss some days, or was it connected the wrong way round? Press **Sync** to use TNB's import instead, at the hours in which it was used. Nothing changes until you press it, and **Undo** brings your meter's figures back.
- **Last month too, with its bill** — The last closed month can be synced until the next one closes. Add the import and export of TNB's bill, and the month gets exactly those figures.
- **TNB's data has its own colour** — In the **Day** view of the History card, import from TNB is green and import from your meter stays blue.

**For solar homes:**

- **Correct solar credit** — TNB credits your export only up to the kWh you imported. The rest goes on to the next month in kWh. Before, all of the export was credited.
- **The NEM balance is now used** — What is left of one month lowers the next bill. It expires on 31 December, as with TNB. The house shows how much you have.
- **Solar without NEM?** — Turn off **My solar export is under NEM** in setup or Configure. Your export is still shown, but gives no credit.

**Your running bill and your NEM balance can change after this update.** The balance is worked out again from this year's bills, unless you have set it yourself since the last one. It can become lower, but never higher. Compare it with your last TNB bill, and correct it with [`calibrate_nem_balance`](#calibrate-nem-balance) if needed. Bills of closed months stay as they are, unless you sync the last one with TNB.

**Did you paste the dashboard before?** Paste it again to get the new card, or add the card yourself. Search for "TNB" in **Add card**.

**Coming from v4.x?** Read the v5.0 release notes below before you update.

All changes are in the [changelog](CHANGELOG.md).

<details>
 <summary><strong>v5.1.0 release notes</strong></summary>

### A 3D house that shows where your power goes

Bills are calculated as before.

- **A 3D house** — It follows the time of day and your weather, with decorations on festive days. [Add the dashboard](#dashboard)
- **Light runs through the cables** — Gold is your solar power, orange is TNB at the peak rate, blue is TNB off-peak. More power means more and faster light. Choose your power sensors in Configure > **Dashboard cards**.
- **Any weather integration works** — Choose it as **Weather source** in the same place. Clouds, rain, storms and haze are shown.
- **A calmer AFA limit** — The red alarm and the flag are gone. You are warned before the limit, while you can still do something. After it, the card only says that AFA applies and what it costs.
- **Slow screen?** — Edit the home card and set **Drawing** to **Flat**.

</details>

<details>
 <summary><strong>v5.0 release notes</strong></summary>

### An animated dashboard, your own AFA rate, and tidy devices

Bills are calculated as in v4.5.1. Your entity IDs, their history and your totals stay.

- **New dashboard** — An animated house shows your power flow, your meter and how close you are to the AFA limit. More cards show the bill, today's rates, the AFA rate, your history and solar. The cards come with the integration. [Add the dashboard](#dashboard)
- **Your own AFA rate** — Type it in the new **AFA Rate** field. It stays until you press **Use TNB's AFA Rate**. [How it works](#afa-rate-and-threshold)
- **Your AFA link works** — Save the address of your own rate server in **AFA API URL**. It is fetched at once and then every week.
- **Devices** — Entities are sorted into TNB Calculator, Bill, Energy, Today, Solar, and Rates & AFA.
- **Day and Month in the History card** (v5.0.2) — See each day of a billing cycle, or each month of a year with its bill. Tap a bar for its numbers.
- **Better on phones and wide screens** (v5.0.2) — The cards no longer show "Configuration error" when a phone loads them slowly. For the new arrangement on wide screens, paste the dashboard again.
- **New icon** (v5.0.1) — Shown by Home Assistant 2026.3 and newer.

**Before you update:**

- Make a backup of Home Assistant.
- **Coming from v4.5.0 or older?** Read the v4.5.1 release notes below too. Your costs will change, because the old ones were wrong.
- **Automations that target the whole TNB Calculator device** now reach only the entities still on that device. Choose the new device, or the entity itself. Automations that use entities are not affected.
- **If you ever used your own rate server:** its link can still be saved in **AFA API URL**, on the device **TNB Calculator Rates & AFA**. It now works, so its rate can replace TNB's. To use TNB's rate, clear the field.
- **If you set the rate with `set_afa_rate`** and it is in use when you update, it becomes your own rate and stays until you remove it.
- **If you go back to v4.5.x** with **Auto Fetch Tariffs** on, your own AFA rate and your link are lost at its next fetch.

</details>


<details>
 <summary><strong>v4.5.1 release notes</strong></summary>

### Correct bills, and recording that does not stop

**Your costs will change after this update, because the old ones were wrong.** Example for 800 kWh in December 2026 (ToU: 240 kWh peak, 560 kWh off-peak):

| Tariff | v4.5.0 | v4.5.1 |
|---|---|---|
| General (non-ToU) | RM345.88 | RM328.62 |
| ToU, with the current AFA rate in v4.5.0 | RM386.64 | RM317.46 |
| ToU, with v4.5.0's built-in January AFA rate | RM309.66 | RM317.46 |

So some bills go down and some go up. Closed months are not recalculated.

- **Right usage limit** — AFA, the RM10 retail charge and service tax apply only above 800 kWh until 31 December 2026. After that 600 kWh is used, but **the limit for 2027 is not confirmed**. See it or change it with the new `number.tnb_calculator_afa_threshold`.
- **Right AFA rate every month** — Rates are built in, and TNB's public rate file is read once a day. No user data is sent.
- **Outages and restarts** — They no longer freeze your totals. Impossible jumps are not added by themselves: they appear in Settings > Repairs, where you choose **Count it** or **Ignore it**. If your totals were frozen, the update usually counts the missed usage itself, or asks you in Settings > Repairs. Compare your total with your meter before you add anything by hand.
- **New meter?** — Choose it in Configure and keep all your data. Do not delete the entry. Answer any open jump notice first.
- **Configure works again** — You can also clear the export meter or the Calendarific key, and a new billing day no longer resets your totals.

**Before you update:**

- Home Assistant 2024.12 or newer is required.
- Meters in Wh or MWh start counting again from the present reading. Correct old totals with `set_import_energy_values`.
- An AFA rate that you set yourself, or fetch from your own server, wins over TNB's only while the **Auto Fetch Tariffs** switch is off. To keep your own rate, turn the switch off first (turning it off clears the rate), then set or fetch it. Since v5.0.0 this is no longer needed for a rate you set, or for the link in **AFA API URL**. To follow TNB automatically, run `reset_tariff_rates`.
- Solar credit had not been checked against a real solar bill. Since v5.2.0 it is checked, and corrected.

All changes are in the [changelog](CHANGELOG.md).

</details>

<details>
 <summary><strong>v4.5.0 release notes</strong></summary>

### Better spike visibility, instant fix button

**What's new this release:**

- **Spike indicator sensor** — New `sensor.tnb_calculator_spike_detected` under Diagnostics. Shows `on` when data is being blocked, `off` when all clear. Check it at a glance.
- **HA notification alert** — When a spike is first detected, a persistent notification banner appears in your Home Assistant with details on which sensor is blocked and what to do. Auto-dismisses when resolved.
- **Button now works instantly** — Previously, pressing "Accept Spike Reading" took up to 5 minutes to take effect. Now the integration reloads immediately — sensors update right away.
- **Smarter button** — The "Accept Spike Reading" button is greyed out when nothing is wrong, and only becomes active when a spike is actually blocking data. No more wondering if you should press it.

</details>

<details>
 <summary><strong>v4.4.9 release notes</strong></summary>

### Smarter spike detection — no more stuck readings

This release fixes a frustrating bug where sensors that went offline (router reboot, WiFi dropout, HA restart) would permanently get stuck rejecting all new data. Here's what we fixed and what's new:

**The problem:** If your energy sensor was unavailable for a while, when it came back the jump in value looked like a "spike" to the system. It would reject the reading, then reject it again on every 5-minute check, forever. Your dashboard would freeze and never update. 

**The fix — three layers of protection:**

1. **Time-aware recovery** — The system now accounts for *how long* the sensor was offline. If it was gone for 2 hours, it expects a bigger jump and correctly accepts the catch-up energy. No data lost.
2. **Auto-reset safety net** — If for some reason the timestamps are also missing (e.g. corrupt data), the system auto-recovers after 3 attempts instead of staying stuck forever.
3. **"Accept Spike Reading" button** — New button on the integration page under Diagnostics. When you see a spike is blocking data, just press it to accept the current sensor reading. Useful if you want to manually override.

**New sensor attributes** on `import_energy`: `spike_blocked`, `spike_blocked_value`, `consecutive_rejections` — so you can see what's happening.

**No action needed** for most users — the fix works automatically. Only use the button if you see the sensor stuck and want to force it. 


### Baseline protection during router/integration reconnects

Fixed a critical issue where sensor baselines could be corrupted during network interruptions:

- **Problem:** Router reset or integration reload → sensors temporarily unavailable → baseline set to 0 → spike detection errors
- **Solution:** Integration now preserves last known sensor baseline when sensors return 0 but previous baseline was valid
- **Impact:** Prevents data loss after router resets, HA restarts, integration reloads, and network issues
- **User action:** If currently experiencing spike detection errors, run `reset_storage` service after upgrade

See `ROUTER_RESET_FIX.md` for detailed explanation and prevention strategies.

</details>

<details>
 <summary><strong>v4.4.7 release notes</strong></summary>

### AFA optimization sensor fix

- Fixed `ideal_import_kwh_tou` and `ideal_import_kwh_non_tou` sensors showing as unavailable when the optimization calculation takes the early-return fallback path.
- Both ToU and non-ToU ideal import values are now always returned, keeping all optimization entities available regardless of the code path taken.
- Community contribution from @zubir2k (PR #4).

</details>

<details>
 <summary><strong>v4.4.5 release notes</strong></summary>

### Solar / NEM billing accuracy

- NEM export credits are capped at import base charges, which prevents negative bills. (Since v5.2.0 the export is credited only up to the imported kWh, as on TNB's bill.)
- New sensor: `sensor.tnb_calculator_nem_excess_kwh` (excess NEM credit carried forward in kWh).
- NEM excess balance is persisted across months and can be calibrated via service.

### Monthly bill history and calibration

- New sensor: `sensor.tnb_calculator_monthly_bill` (state is current month cost).
- Last 12 months are available in the `monthly_history` attribute.
- New service: `tnb_calculator.calibrate_monthly_cost` stores the actual bill for current or historical months.

### Accurate daily peak/off-peak tracking

The daily ToU sensors now show **actual usage timing**, not estimates:

- True delta-based daily split
  - `sensor.tnb_calculator_today_import_peak_kwh` - Today's import during peak hours
  - `sensor.tnb_calculator_today_import_offpeak_kwh` - Today's import during off-peak hours
  - **Always true:** `today_import_peak_kwh + today_import_offpeak_kwh == today_import_kwh` (within rounding)

- Boundary-aware splitting
  - Correctly handles 2PM and 10PM boundary crossings within update intervals
  - Properly splits energy when an update spans peak/off-peak transition
  - Weekends and holidays are fully off-peak

- More accurate `Today Cost (ToU)`
  - Now uses the corrected daily peak/off-peak split for cost calculation

### What Changed
- Daily sensors now accumulate from deltas (like monthly), not from ratio estimates
- `_split_delta_by_period()` helper ensures accurate time-based allocation
- Monthly calculations remain unchanged

</details>

<details>
 <summary><strong>v4.4.3 release notes</strong></summary>

### Separate ToU and non-ToU recommendations + smart stay put

Major improvements to the AFA optimization sensors:

- **Separate Entities for ToU and Non-ToU**
  - `sensor.tnb_calculator_ideal_import_kwh_tou` - ToU-specific recommendation
  - `sensor.tnb_calculator_ideal_import_kwh_non_tou` - Non-ToU recommendation
  - Each model computes its own target independently; no forced agreement.

- **Option B Gating: Only Recommend When It's Value**
  - Only recommends increasing usage if label is `saves_money`, `super_value`, or `value`.
  - If extra kWh isn't worth it (`normal`/`expensive`), the sensor stays at your current usage.

- **New `stay_put` Zone**
  - When you're near the 550-600 kWh band (since v4.5.1: the last 50 kWh below the AFA threshold) but extra kWh isn't good value, zone becomes `stay_put`.
  - Clear messaging: "No value in adding kWh."

- **Normalized Attribute Keys**
  - Unit-suffixed keys: `*_myr`, `*_kwh`, `*_myr_per_kwh`
  - Rates now use 3 decimal places for precision.
  - Backward-compatible aliases retained.

</details>

<details>
 <summary><strong>v4.4.2 release notes</strong></summary>

### Smarter AFA optimization with marginal rate analysis

The AFA optimization sensors now use a **practical, rate-based approach** to help you make informed decisions:

- **Recommended Target Import** (not theoretical minimum)
  - `sensor.tnb_calculator_ideal_import_kwh`
  - Now shows a practical target in the 550-600 kWh range (since v4.5.1: near the AFA threshold) based on lowest marginal cost.
  - Target is always **>= your current import** (no impractical "use 0 kWh" suggestions).
  - Attributes include: `avg_rate_now`, `avg_rate_target`, `marginal_rate_to_target`, and both ToU/non-ToU metrics.

- **Rich Attributes on All Optimization Sensors**
  - Both **ToU** and **non-ToU** metrics exposed for comparison.
  - `afa_explanation` now shows rate-based messaging with clear RM/kWh figures.

</details>

<details>
 <summary><strong>Older release notes</strong></summary>

## What's New in v4.3.5

### Weekly auto-fetch and AFA API URL

- **Weekly AFA-only auto-refresh**:
  - When AFA source is `api` and the full-tariff auto-fetch switch is **OFF**, the integration re-fetches the AFA rate at most **once per week**.
  - URL priority:
 1. Integration option `tariff_api_url` (configured in the UI).
 2. Last-used URL stored in `_tariff_overrides["api_url"]`.
 3. Default fallback: `https://tnb.cikgusaleh.work/afa/simple`.
  - Failures are logged but the previous AFA rate is kept.
- **Weekly full-tariff auto-refresh** (recap):
  - When `switch.tnb_calculator_auto_fetch_tariffs` is ON, tariffs from `/complete` are refreshed at most once per week.
  - When OFF, integration uses hardcoded tariffs.
- **New AFA API URL entity**:
  - Entity: `text.tnb_calculator_afa_api_url`.
  - Lets you view/edit the AFA API URL directly in Home Assistant.
  - Attributes show `current_url`, `default_url`, and `effective_url`.

### State-only energy entity support

- Import/export energy entities **no longer need an entity registry entry**.
- If an energy sensor only exists in `hass.states` (no `unique_id`), the config flow uses a **relaxed validation path** based on state attributes (domain, unit, numeric value).
- Existing users with registry-based entities are unaffected; this change only enables additional setups that previously failed validation.

## What's New in v4.3.2

### Dynamic tariffs from scraper (complete API)

- **Full tariff table from API**: Integration can now consume the `/complete` endpoint from the external scraper (`https://tnb.cikgusaleh.work/complete`) and store:
  - AFA (current + periods)
  - ToU generation (peak/off-peak, tiers)
  - Non-ToU generation
  - Capacity & Network charges
  - Retailing charge
  - ICT tiers (16 levels)
- **Stored tariffs wired into calculations**:
  - `_calculate_tou_costs` and `_calculate_non_tou_costs` now use stored tariffs when available.
  - If no API data is present, integration safely falls back to the original hardcoded tariffs.

### Auto fetch tariffs switch (experimental)

- New switch entity: `switch.tnb_calculator_auto_fetch_tariffs`.
- **OFF (default)**: Uses hardcoded tariff values (exactly like older versions).
- **ON**:
  - Fetches all tariffs from the scraper `/complete` endpoint.
  - Stores them in persistent storage.
  - All cost calculations use live TNB tariffs from the API.
- Turning **OFF** again:
  - Resets **all** tariff overrides (including AFA) back to hardcoded defaults.
  - Ensures a clean, known-good baseline if anything looks wrong.

### Proper currency handling (MYR)

- All cost sensors now use:
  - `unit_of_measurement: "MYR"`
  - `device_class: "monetary"`
- All rate sensors use `MYR/kWh` instead of `RM/kWh`.
- This matches ISO-4217 and allows Home Assistant to correctly detect monetary sensors.

### Refined AFA services

- `set_tariff_rates` / `fetch_tariff_rates` have been split and clarified into:
  - `set_afa_rate`: manual AFA override (can be negative for rebates).
  - `fetch_afa_rate`: fetch AFA only from `/afa/simple`.
  - `fetch_all_rates`: fetch full tariff table from `/complete`.
- Reset service updated to `reset_tariff_rates` to reset **all** tariffs (not just AFA).

## What's New in v4.1.1

### Dynamic AFA rate management (API and scraper)

- **Configurable AFA Rate**: AFA (Additional Fuel Adjustment) rate is configurable via services and stored in persistent storage.
- **Multiple Sources**: AFA rate can come from:
  - **Default** hard-coded tariff
  - **Manual override** via `set_tariff_rates` service (superseded by `set_afa_rate` in v4.3.x)
  - **Remote API** via `fetch_tariff_rates` service (superseded by `fetch_afa_rate` / `fetch_all_rates`)
  - **Webhook** updates (future integrations)
- **Diagnostic Sensors**: Sensors expose the current AFA rate, source, and last updated time for easier monitoring.
- **External Scraper Support**: Optional `tnb-afa-scraper` (FastAPI + Playwright) service to automatically scrape TNB's AFA table and return a ready-to-use `afa_rate`.
- **Automation Blueprint**: Bundle includes an automation blueprint to call the AFA fetch service monthly using the scraper URL.
- **AFA Sign Handling**: Scraper returns the AFA rate with the original sign (negative = rebate, positive = surcharge), and the integration applies it directly.

## What's New in v4.0.0

### Major release - configuration and calibration overhaul

- Dynamic configuration updates: API key and billing start day changes apply instantly without deleting/re-adding the integration.
  - Add Calendarific API key via Configure -> ToU mode activates immediately.
  - Change billing start day -> updates at next cycle with a clear pending indicator.
- Billing start day status: sensor shows `"1 (-> 4 next cycle)"` when changes are pending.
- Improved calibration services:
  - Distribution options reordered: Auto (default), Peak, Off-Peak, Proportional, Manual.
  - Clear delay information: "Values update immediately in storage but sensor display has a delay"
  - Simplified UI with cleaner descriptions
- ** Service Fixes**: All calibration services now work correctly with proper refresh handling
- ** Better UX**: Pending configuration changes visible in sensor attributes and status displays

</details>

## Features

- **Automatic ToU Detection**: Simply provide your Calendarific API key to enable Time of Use calculations
- **Peak/Off-Peak Splitting**: Integration automatically splits your import energy into peak (2PM-10PM weekdays) and off-peak (10PM-2PM + weekends + holidays) based on TNB schedule
- **Monthly Reset**: Automatically resets on your billing start day (the 1st, unless you change it) to match your TNB billing cycle
- **Holiday Detection**: Uses Calendarific API to identify Malaysian public holidays for accurate off-peak rates
- **Persistent Storage**: Monthly data survives Home Assistant restarts, integration updates, and delete/re-add operations
- **Automatic AFA Rates**: Uses TNB's AFA rate for each month and checks for new ones every day. You can also set your own
- **Dashboard Included**: Animated cards for your home, bill, rates, history and solar, with nothing else to install
- **Check with TNB**: Compares your meter with TNB's own figures, and can use those instead. Optional, and needs the MyTNB integration
- **Smart Meter Reset Handling**: Automatically detects and handles daily/monthly meter resets
- **Follows TNB's Calculator**: Bills are worked out the way TNB's own online calculator does it, for both ToU and non-ToU. Solar credit was checked against two real Time of Use bills

## Services

### Bill Comparison

Compare the calculated bill with your actual TNB invoice and receive a persistent notification summarizing the difference.

```yaml
service: tnb_calculator.compare_with_bill
data:
  actual_bill: 156.50  # MYR amount from your bill
  month: 10            # Optional: billing month (1-12)
  year: 2025           # Optional: billing year
```
- The integration logs the comparison and posts a notification showing the calculated cost, actual bill, absolute difference, and percentage variance.
- If the difference exceeds 5%, the notification highlights it so you can investigate.

### NEM & Bill Calibration

#### Calibrate NEM Balance
Set the NEM credit (kWh) that your last TNB bill carried on to the next month:

```yaml
service: tnb_calculator.calibrate_nem_balance
data:
  nem_balance_kwh: 150.0
```
This is the balance before the running bill, which then uses it. It expires on 31 December.

#### Calibrate Monthly Cost
Store the actual bill amount for the current month (or a specific historical month):

```yaml
service: tnb_calculator.calibrate_monthly_cost
data:
  actual_cost: 156.50
  month: 1    # Optional
  year: 2026  # Optional
```

### Energy Calibration Services

Fine-tune your energy readings to match your actual TNB meter or bill.

#### Set Import Energy Values
Set exact import energy values for calibration:

```yaml
service: tnb_calculator.set_import_energy_values
data:
  import_total: 1500.5  # Target total import in kWh
  distribution: "auto"  # How to split between peak/off-peak
```

**Distribution Options:**
- **Auto** (default): Detects based on current time
- **Peak Only**: Change affects peak period only
- **Off-Peak Only**: Change affects off-peak period only
- **Proportional**: Split by current peak/off-peak ratio
- **Manual**: Specify exact peak/off-peak values

#### Adjust Import Energy Values
Apply offset adjustments (add/subtract) to current values:

```yaml
service: tnb_calculator.adjust_import_energy_values
data:
  import_adjustment: 20.5  # Amount to add (+) or subtract (-)
  distribution: "auto"
```

#### Set/Adjust Export Energy Values
Similar services available for export energy (solar users):
- `tnb_calculator.set_export_energy_values`
- `tnb_calculator.adjust_export_energy_values`

The sensors show the new values at once.

### Sync with TNB

The card [Check with TNB](#check-with-tnb) has buttons for this. An automation can do the same:

```yaml
service: tnb_calculator.sync_with_tnb
data:
  cycle: current  # or last, for the last closed month
```

- For `last`, you can add `billed_import` and `billed_export` in kWh, from TNB's bill
- `tnb_calculator.undo_sync` takes the same `cycle` and goes back to your meter's figures
- If it is not possible, the action fails and says why

### AFA Rate and Threshold

You normally do not need to do anything here. TNB's monthly AFA rates and usage limit are used automatically.

**To use your own AFA rate:**

1. Go to Settings > Devices & services > TNB Calculator and open the device **TNB Calculator Rates & AFA**
2. Type the rate in **AFA Rate**, in RM per kWh. For example, 3.79 sen is `0.0379`. A rebate is a negative number, such as `-0.0499`

The **AFA rate** card on the dashboard has the same field. The service `tnb_calculator.set_afa_rate` does the same from an automation.

Your rate is used for the whole of the present billing cycle and for later ones. It stays until you remove it, also in a new month. The **Auto Fetch Tariffs** switch does not change it. Closed cycles keep the rate they had.

**To remove your own rate:** press **Use TNB's AFA Rate**. On the dashboard card, this button is called **Remove my own rate**. The next rate in this list is then used:

1. Your own rate
2. A rate from the webhook, or from a URL given to `fetch_afa_rate` or `fetch_all_rates`. **Auto Fetch Tariffs** replaces it
3. The rate from your saved link, in **AFA API URL**. It is fetched when you save it and then every week
4. TNB's published rate, checked every day
5. The rates built into this version

The `source` attribute of `number.tnb_calculator_afa_rate` says which one is in use.

**To go back to TNB for everything,** run this. It clears your own AFA rate, your link, fetched rates and an AFA threshold that you set:

```yaml
service: tnb_calculator.reset_tariff_rates
data:
  confirm: "RESET"  # Type exactly "RESET" to confirm
```

### Reset Storage

Clear all cached data (energy totals, historical months, holidays):

```yaml
service: tnb_calculator.reset_storage
data:
  confirm: "RESET"  # Type exactly "RESET" to confirm
```

## Installation

### Method 1: HACS (Recommended)

1. Make sure HACS is installed in your Home Assistant
3. Click the 3 dots menu and select "Custom repositories"
4. Add this repository URL and select "Integration" as category
5. Search for "TNB Calculator" and install it
6. Restart Home Assistant

### Method 2: Manual Installation

1. Download the `custom_components/tnb_calculator/` folder from this repository
2. Copy it to your Home Assistant `custom_components` directory
3. Restart Home Assistant

## Configuration

1. Go to Settings > Devices & Services
2. Click "Add Integration"
3. Search for "TNB Calculator"
4. Follow the setup steps:

### Setup Process:
1. Select your **import energy sensor** (required)
2. Select your **export energy sensor** (optional, for solar users)
  - Is your solar not under NEM? Turn off **My solar export is under NEM**
3. **Optional**: Enter your Calendarific API key to enable ToU calculations
  - Get a free API key from [Calendarific.com](https://calendarific.com)
  - Without API key: Uses standard non-ToU tariff
  - With API key: Automatically enables ToU with peak/off-peak splitting
4. Finish setup

### Changing Settings Later

Go to Settings > Devices & Services > TNB Calculator > Configure.

- **Replaced your meter?** Choose the new one there. Do not delete the entry. Totals, history, NEM balance and settings are kept, and counting goes on from the new meter's present reading. If Settings > Repairs shows a jump on the old meter, answer it first, or that amount is dropped.
- **Solar without NEM?** Turn off **My solar export is under NEM**. The export is still shown, but gives no credit.
- **No more solar or ToU?** Clear the export sensor or the Calendarific API key.
- **Billing start day:** see [Custom Billing Cycles](#monthly-calculation--custom-billing-cycles).
- **Dashboard cards:** choose your power sensors and weather for the [dashboard](#dashboard). They do not change your bill.

## Requirements

### Required:
- Home Assistant 2024.12 or newer
- Import energy sensor (kWh, Wh or MWh) - tracks your total electricity consumption
- Export energy sensor (kWh, Wh or MWh) - optional, for solar users

### Optional (for ToU):
- Calendarific API key (free from calendarific.com)
- Internet connection for holiday detection

### Optional (for Check with TNB):
- The [MyTNB](https://github.com/feiming/homeassistant-MyTNB) integration, made by someone else

**Note**: The integration automatically handles peak/off-peak splitting internally when ToU is enabled. You don't need separate peak/off-peak sensors.

## Sensor Entities

After setup, the entities are sorted into these devices:

| Device | What is on it |
|---|---|
| **TNB Calculator** | Day and period status, holiday, High Usage Alert, billing start day, and the health of the integration |
| **TNB Calculator Bill** | Bill, costs, charges and predictions |
| **TNB Calculator Energy** | Import, peak and off-peak, net energy, daily average, usage tier |
| **TNB Calculator Today** | Today's energy and cost |
| **TNB Calculator Solar** | Export, NEM credit and rebates |
| **TNB Calculator Rates & AFA** | Rates, AFA rate, AFA threshold, AFA link and AFA advice |

Without an export sensor, a new install has no Solar device. Installs from before v5.0.0 keep theirs.

### Main Sensors
- **Total Cost (ToU)**: Your monthly TNB bill with Time of Use rates
- **Total Cost (Non-ToU)**: Your monthly bill with flat tariff
- **Import Energy**: Monthly electricity imported in kWh
- **Export Energy**: Monthly electricity exported in kWh
- **Net Energy**: Net consumption (Import - Export) in kWh
- **NEM Excess Credit**: NEM credit left after the running bill (kWh). It goes on to the next month and expires on 31 December
- **Monthly Bill**: Current billing period cost with last-12-month history in attributes
- **Predicted Monthly Cost**: Smart forecast of end-of-month bill
- **Predicted Monthly Import**: Projected total kWh consumption

### Time of Use Sensors (when API key provided)
- **Import Peak Energy**: Monthly peak-period import (2PM-10PM weekdays)
- **Import Off Peak Energy**: Monthly off-peak import (nights, weekends, holidays)
- **Peak Cost**: Peak period charges
- **Off Peak Cost**: Off-peak period charges

### Daily Tracking
- **Today Import/Export**: Real-time daily consumption
- **Today Cost (ToU/Non-ToU)**: Today's accumulated charges

### Status & Automation Helpers
- **Period Status**: Current time period (Peak/Off-Peak)
- **Day Status**: Weekday/Weekend/Holiday
- **Usage Tier**: Current billing tier, based on the AFA threshold (for example Below 800 kWh, 800-1500 kWh, Above 1500 kWh)
- **Peak Period**: Binary sensor for automations (on during peak hours)
- **High Usage Alert**: Binary sensor (on from 50 kWh below the AFA threshold)
- **Holiday Today**: Binary sensor (on during public holidays)

### Settings on the Rates & AFA Device
- **AFA Rate**: The rate in use. Type another one to use your own
- **Use TNB's AFA Rate**: Removes your own rate. You can only press it while you use one
- **AFA API URL**: The link to your own rate server. Leave it empty to use TNB's rate
- **Auto Fetch Tariffs (Experimental)**: Gets the other rates from the tariff server. The AFA rate and limit follow TNB with or without it
- **AFA Threshold**: The monthly usage up to which AFA, the RM10 retail charge and service tax do not apply. It follows TNB by itself, but you can set your own value

### Diagnostic Sensors
- **Prediction Method**: Shows active prediction algorithm (Cost Trend or Hybrid)
- **Configuration Scenario**: Your setup type (e.g., "Import + Export (ToU)")
- **Storage Health**: Data persistence status
- **Validation Status**: Configuration health check
- **Cached Holidays**: Number of holidays stored
- **Integration Uptime**: Hours since integration started

### Detailed Cost Sensors (ToU only):
- **Generation Charge Peak/Off Peak**: Energy generation costs
- **AFA Charge**: Automatic Fuel Adjustment, a surcharge or a rebate
- **Capacity Charge**: Grid capacity costs
- **Network Charge**: Transmission and distribution costs
- **Retailing Charge**: Retail service charge
- **ICT Adjustment**: Insentif Cekap Tenaga, a rebate for lower usage
- **Service Tax**: Government service tax (8%)
- **KWTBB Charge**: Kumpulan Wang Tenaga Boleh Baharu charge
- **NEM Rebates**: Net energy metering rebates for solar export
- **Insentif Rebate**: Incentive leveling rebate
- **Rate Sensors**: Current tariff rates for all components

## How It Works

### Monthly Calculation & Custom Billing Cycles
- **Custom Billing Start Day**: Set your TNB billing cycle start date (1-31) in Configure
  - Nothing is reset at once. The present cycle ends the day before the new day next comes, or at its normal end if that is earlier, so that one cycle can be shorter
  - Pending changes shown in `sensor.tnb_calculator_billing_start_day_status` (e.g., `"1 (→ 4 next cycle)"`)
  - Attributes expose `billing_start_day_active`, `billing_start_day_configured`, and `billing_start_day_pending`
- Calculations reset automatically based on your configured billing start day
- Peak/off-peak splitting is handled automatically by the integration based on time and holidays

### Cost Calculation
- Uses official TNB tariff rates for Malaysia
- Includes all charges: generation, AFA, capacity, network, retail, ICT, service tax and KWTBB
- **AFA threshold**: AFA, the RM10 retail charge and service tax apply only when a cycle's usage is above it. It is 800 kWh from 1 September to 31 December 2026, and 600 kWh otherwise. The value for 2027 is not confirmed, and a notice in Settings > Repairs says so from January until it is known
- **AFA rate**: TNB's rate for each month, unless you set your own. The integration reads TNB's public rate file once a day and sends no user data. Until TNB confirms a new month, the last confirmed rate is used
- A billing cycle over a month end uses the rate and threshold of each month
- The energy rate is higher when a cycle's usage is above 1,500 kWh
- **Solar credit (NEM)**: Your export is credited up to the kWh you imported, at the same rates as the import. Each line of the credit is rounded, as on TNB's bill. This was checked against two real Time of Use bills, both below the AFA threshold
- **NEM balance**: Export above your import goes on to the next month in kWh and lowers that bill. What is left expires on 31 December
- ToU mode automatically splits import energy and applies appropriate rates and NEM rebates
- NEM credit never pays KWTBB or service tax, so the total cost never goes negative

### Smart Predictions
- **Cost Trend Method**: Assumes your usage so far continues to the end of the billing cycle, and works out the bill for that usage
  - Example: 100 kWh over 5 days of a 30-day cycle = 600 kWh, priced as a full bill
- **Hybrid Method**: Weighted combination of cost trend + historical average (when 2+ months of data available)
  - Early in the cycle (days 1-6): 30% trend, 70% history
  - Middle of the cycle (days 7-20): 60% trend, 40% history
  - Late in the cycle (days 21+): 80% trend, 20% history
- **Confidence Levels**: High (3+ months of history), Medium (2 months, or less history after the first 6 days), Low (less history, days 1-6)

### Holiday Detection (ToU only)
- Uses Calendarific API to check Malaysian holidays
- **Matches TNB's official 15-holiday list exactly**:
  - Hari Tahun Baharu, Chinese New Year (2 days), Hari Raya Aidilfitri (2 days)
  - Hari Pekerja, Wesak, Yang di-Pertuan Agong's Birthday, Hari Raya Haji (1 day)
  - Awal Muharram, Hari Kemerdekaan, Hari Malaysia, Maulidur Rasul, Deepavali, Krismas
- Automatically applies off-peak rates on holidays
- Islamic dates dynamically updated annually from Calendarific API

## Usage Examples

### Basic Setup
After installation, your sensors will show:
- Current month's electricity costs
- Remaining days in billing cycle
- Holiday status (ToU users)

### Dashboard

Version 5.0 and newer come with their own cards. You need nothing else from HACS, and you do not have to add a resource.

1. After the update, reload the page in your browser once
2. Go to Settings > Dashboards, click **Add dashboard**, then **New dashboard from scratch**. Give it a name and open it
3. Click the pencil (**Edit dashboard**), then the three dots, then **Raw configuration editor**
4. Delete what is there and paste all of [`dashboards/tnb_calculator_cards.yaml`](dashboards/tnb_calculator_cards.yaml)
5. Save, then close the editor

It works on a computer and on a phone, and also if you renamed your entities.

**Show live power on the house (optional):** go to Settings > Devices & services > TNB Calculator > Configure and open **Dashboard cards**.

| Setting | What to choose |
|---|---|
| **Grid power sensor** | The power from TNB now, in W or kW. A positive number means buying |
| **Grid power is negative when buying** | Turn this on if your sensor shows the opposite |
| **Solar power sensor** | The power your panels make now, in W or kW. Leave empty without solar |
| **Weather source** | Any weather integration you have, such as Met.no, OpenWeatherMap or Pirate Weather. Shows clouds, rain, storms and haze. When empty, the sky is clear |

None of these changes your bill.

- **Peak colours and festive decorations** need Time of Use, so a Calendarific API key. There are decorations for Hari Raya, Chinese New Year, Deepavali, Merdeka and Malaysia Day. New Year and Christmas have theirs in every home
- **Today's rates** is only shown with Time of Use, **Solar** only with an export sensor, and **Check with TNB** only with the MyTNB integration
- **NEM credit** beside the TNB pole is what is left after the running bill. In December it also says when it expires
- **The colours of the cables:** gold is your solar power, orange is TNB at the peak rate, blue is TNB off-peak, and grey is TNB without Time of Use
- **To turn off motion**, edit a card and turn off **Motion**
- **On a slow screen**, edit the home card and set **Drawing** to **Flat**

**The AFA limit:** the house tells you when you come close. After the limit it shows that AFA applies and the extra cost, and the power you buy glows brighter:

<img src="https://raw.githubusercontent.com/salihinsaealal/home-assistant-tnb-calculator/master/images/dashboard-phone.webp" alt="The house card on a phone after the AFA limit is passed: bright orange cables from TNB, the words AFA applies beside the meter, and the extra cost on the bill" width="300"/>

More about each card, and dashboards in YAML mode: [dashboards/README.md](dashboards/README.md).

### Check with TNB

This card compares your own meter with TNB's figures, day by day. If your meter is wrong or missed some days, you can use TNB's figures instead.

**What you need**

1. The [MyTNB](https://github.com/feiming/homeassistant-MyTNB) integration. It is made by someone else, so install it with its own instructions. It signs in to your myTNB account. TNB Calculator never sees your password and asks TNB nothing about your account: it only reads what MyTNB has put in Home Assistant
2. The card. It is in the [dashboard](#dashboard) of version 5.2 and newer. To add it to another dashboard, edit that dashboard, click **Add card** and choose **TNB: check with TNB**. Or press **TNB check** on the house, which opens the same card in a window

The card shows itself when MyTNB has data. That can take up to an hour. If MyTNB has more than one meter, choose yours in Configure, in **Your meter in MyTNB**. The figures of a bill must then be typed in. Two homes should not use the same TNB meter.

**TNB's data is about two days late,** so the newest days are always missing.

**What the result means**

| The card says | Meaning |
|---|---|
| **Tallies with TNB** | The difference is not more than 2% or 1 kWh |
| **Compared days agree with TNB** | The same, but not every day could be compared. The card says which ones |
| **Close to TNB** | The difference is not more than 5%, or 3 kWh if that is at most a third of TNB's figure, or your meter missed an hour in which you used little |
| **Differs from TNB** | The difference is larger |
| **Your meter looks swapped** | TNB's import looks like your meter's export. Check the direction of the clamp |
| **Waiting for TNB** | TNB has sent nothing for this month yet |
| **Not compared yet** | TNB has data, but only for days of which your meter's hours are not known |

The result is always about your meter, so it stays the same after a sync. A line below it then says that your totals use TNB's figures.

**Sync**

1. Choose **Running** or **Last closed**, then press the **Sync** button
2. The card shows the import and the bill before and after. Press **Yes, sync** if that looks right

- TNB's import then replaces your meter's in every hour that TNB has, so nothing is added to today. Other hours stay from your meter, and so does the export
- Import that you corrected by hand in that month is replaced too
- There is no automatic sync. Newer data from TNB waits for your next one
- On Time of Use, a day of which TNB has only the total is not synced, because its peak hours are not known
- The past hours of TNB Calculator's own energy sensors are corrected in Home Assistant's history. This takes up to about an hour
- **Your meter's own history does not change.** If your Energy dashboard reads your meter directly, it keeps showing your meter's figures

**Add the figures of TNB's bill**

For the last closed month you can also use the import and export of the bill, or only the import if you have no export sensor. The month then has exactly TNB's figures, and usage that comes in late no longer changes it.

- If MyTNB could read them from the bill, the card uses them by itself. On Time of Use it cannot, so type them in. Add peak and off-peak together
- They are optional. Without them, the month is synced by the hour and its export stays from your meter
- The import must match TNB's hours of that month, or the card says why it cannot be used. This also happens if your billing start day here is not TNB's
- You can do this only while the month is the last closed one. December, for example, can be changed until January closes

**Undo**

**Undo** brings back your meter's figures, the bill and the NEM balance, and keeps what was counted since. It is possible until the next month closes, but not while the history is still being corrected, or after you set the import with `set_import_energy_values`.

**If it says that the past hours could not be corrected**

Your totals and your bill are right. Only the graphs of past hours in Home Assistant still have the old figures. Check that Home Assistant's recorder is running and does not leave out the TNB Calculator sensors. To try again, press **Undo** and then sync again.

### Simple Entities Card
You can also use the sensors in any other card:

```yaml
type: entities
entities:
  - entity: sensor.tnb_calculator_total_cost_non_tou  # or total_cost_tou
  - entity: sensor.tnb_calculator_import_energy
  - entity: sensor.tnb_calculator_net_energy
```

### Older Dashboard Template
`dashboards/tnb_calculator_dashboard.yaml` still works. It is one view with plain lists and charts, and needs the [ApexCharts Card](https://github.com/RomRider/apexcharts-card) from HACS. If you renamed any sensors, change their entity IDs in it. How to use it: see [dashboards/README.md](dashboards/README.md#older-dashboard).

### Automations

#### High Bill Alert
```yaml
alias: High Electricity Bill Alert
trigger:
  - platform: numeric_state
    entity_id: sensor.tnb_calculator_total_cost_tou
    above: 150
action:
  - service: notify.mobile_app
    data:
      message: "Electricity bill is RM{{ states('sensor.tnb_calculator_total_cost_tou') }} this month"
```

#### AFA Weird Zone Alert (when more usage saves money)
```yaml
alias: AFA Weird Zone Alert
trigger:
  - platform: state
    entity_id: sensor.tnb_calculator_afa_weird_zone
    to: "on"
action:
  - service: notify.mobile_app
    data:
      message: >
        AFA weird zone detected! Going just above
        {{ states('number.tnb_calculator_afa_threshold') }} kWh could actually
        lower your bill. Current: {{ states('sensor.tnb_calculator_import_energy') }} kWh.
        Consider shifting some usage to this month.
```

#### AFA Value Zone Alert (cheap extra kWh)
```yaml
alias: AFA Value Zone Alert
trigger:
  - platform: state
    entity_id: sensor.tnb_calculator_afa_value_zone
    to: "on"
action:
  - service: notify.mobile_app
    data:
      message: >
        AFA value opportunity! Extra kWh up to
        {{ states('sensor.tnb_calculator_ideal_monthly_import') }} kWh are very cheap
        ({{ state_attr('sensor.tnb_calculator_afa_explanation', 'marginal_rate_to_target_myr_per_kwh') }} MYR/kWh).
        Consider running heavy appliances this month.
```

#### Monthly Bill Summary
Sends the bill late on the last day of your billing cycle, when **Days Until Reset** is 0.
```yaml
alias: Monthly Electricity Summary
trigger:
  - platform: time
    at: "23:55:00"
condition:
  - condition: template
    value_template: "{{ states('sensor.tnb_calculator_days_until_reset') | int(-1) == 0 }}"
action:
  - service: notify.notify
    data:
      message: >
        This billing cycle's electricity bill: RM{{ states('sensor.tnb_calculator_monthly_bill') }}
        Total usage: {{ states('sensor.tnb_calculator_import_energy') }} kWh
        AFA zone: {{ states('sensor.tnb_calculator_afa_explanation') }}
```

## Troubleshooting

### Sensor Shows Zero
- Check if your energy sensors are working
- Make sure the sensor entities exist in Home Assistant
- Verify the sensor is updating with new values

### Wrong Calculations
- Double-check your tariff type (ToU vs non-ToU)
- For ToU users, verify your Calendarific API key is working
- Check if your energy sensors report in kWh, Wh or MWh
- Check that the AFA Threshold and your billing start day match your bill
- Compare your usage with TNB's: see [Check with TNB](#check-with-tnb)
- With solar, check that **NEM Excess Credit** fits your last bill, and that the NEM setting in Configure is right
- Check which AFA rate is used: the `source` attribute of `number.tnb_calculator_afa_rate` says where it comes from. `manual` is your own rate, and `link` is from your AFA link. See [AFA Rate and Threshold](#afa-rate-and-threshold)

### Sudden Spikes or Meter Resets
- **Outages**: When your meter comes back, the energy used meanwhile is added and spread over the time it was away
- **Meter resets**: Automatically detected and handled
- **Impossible jumps**: A jump bigger than a home could normally use in that time (10 kWh, plus 15 kWh for each hour since the last change, up to 1,000 kWh) is set aside. Later usage keeps counting

If the meter goes back to its old reading, the jump is dropped. If it stays for about 10 minutes, a notice appears in Settings > Repairs:
- **Count it**: The energy was really used, for example during a long outage. It is added to your usage
- **Ignore it**: It was a glitch. Only this jump is left out. The "Accept Spike Reading" button does the same

### Holiday Detection Not Working
- Check your internet connection
- Verify your Calendarific API key is valid
- Make sure the API has quota remaining

### Integration Won't Load
- Check Home Assistant logs for errors
- Make sure all required files are in the custom_components folder
- Try restarting Home Assistant

## Support

If you have issues:
1. Check the troubleshooting section above
2. Look at Home Assistant logs for error messages
3. Make sure your energy sensors are configured correctly

## License

This integration is open source. Feel free to modify and share.

## Version History

- v5.2.1: Check with TNB in a window from the house, "Close to TNB", decorations for New Year and Christmas
- v5.2.0: Check with TNB, Sync and Undo, TNB's bill for the last month, corrected solar credit, NEM balance used on the next bill, NEM setting
- v5.1.0: 3D house, power flowing through the cables, more weather, calmer AFA limit
- v5.0.2: Day and Month in the History card, better layout, cards load on slow phones
- v5.0.1: New icon
- v5.0.0: Animated dashboard cards, own AFA rate, working AFA link, entities sorted into devices
- v4.5.1: Correct bills with dated AFA threshold and monthly AFA rates, daily TNB rate check, no more frozen totals, meter replacement, Configure fixed
- v4.5.0: Spike indicator sensor, HA notification alert, instant fix button, smart button availability
- scraper v3.1.0: rates.js direct fetch, fixed sign bug, daily schedule, non-blocking startup
- v4.4.9: Smarter spike detection — time-aware recovery, auto-reset safety net, "Accept Spike Reading" button
- v4.4.8: Fix baseline corruption during router/integration reconnects; preserve last known baseline when sensors unavailable
- v4.4.7: Fix ideal_import_kwh_tou/non_tou unavailable on fallback path (PR #4, @zubir2k)
- v4.4.6: KWTBB/Service Tax correctly outside NEM floor; today cost fix for solar/NEM users
- v4.4.5: NEM credits capped (no negative bills), NEM excess carry-forward, monthly bill history + calibration services
- v4.4.4: Accurate daily peak/off-peak tracking (delta-based, boundary-aware splitting)
- v4.4.3: Separate ToU/non-ToU recommendation entities, Option B gating, stay_put zone, normalized attribute keys
- v4.4.2: Smarter AFA optimization with marginal rate analysis (practical targets, rate-based labels)
- v4.4.1: AFA optimization sensors + dashboard + automation examples
- v4.4.0b2: AFA explanation state cleanup, dashboard section, and automation examples [beta]
- v4.4.0b1: AFA optimization sensors (ideal import, savings, weird/value zones, human-readable explanation) [beta]
- v4.3.5: State-only energy entity support in config flow (fallback when entity registry entry is missing)
- v4.3.4: Weekly AFA-only and full-tariff auto-fetch improvements, configurable AFA API URL entity
- v4.3.2: Dynamic full-tariff loading from scraper `/complete`, auto-fetch switch, and MYR currency standardisation
- v4.1.1: Dynamic AFA rate management, external scraper support, and automation blueprint for automatic AFA updates
- v4.0.0: Configuration & calibration overhaul, billing start day helpers
- v1.0.0: Initial release with non-ToU and ToU support
