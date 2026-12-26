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

</div>

---

## What's New in v4.5.1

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
- An AFA rate that you set yourself, or fetch from your own server, wins over TNB's only while the **Auto Fetch Tariffs** switch is off. To keep your own rate, turn the switch off first (turning it off clears the rate), then set or fetch it. To follow TNB automatically, run `reset_tariff_rates`.
- Solar credit has not been checked against a real solar bill.

All changes are in the [changelog](CHANGELOG.md).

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

- NEM export credits are capped at import base charges (prevents negative bills; matches TNB billing).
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
- **Automatic AFA Rates**: Uses TNB's AFA rate for each month and checks for new ones every day
- **Smart Meter Reset Handling**: Automatically detects and handles daily/monthly meter resets
- **Follows TNB's Calculator**: Bills are worked out the way TNB's own online calculator does it, for both ToU and non-ToU. Solar credit has not been checked against a real solar bill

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
Set the rolling NEM credit balance (kWh) from your TNB bill (carried across months):

```yaml
service: tnb_calculator.calibrate_nem_balance
data:
  nem_balance_kwh: 150.0
```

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

### AFA Rate and Threshold

You normally do not need these. TNB's monthly AFA rates and usage limit are used automatically.

- `tnb_calculator.set_afa_rate` - use your own AFA rate for every month, until you reset it. Turn the **Auto Fetch Tariffs** switch off **before** you set it (turning it off clears the rate) and leave it off, or TNB's rate takes over again
- `tnb_calculator.reset_tariff_rates` - go back to TNB's rates and limit. This clears an AFA rate, fetched rates or an AFA threshold that you set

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
3. **Optional**: Enter your Calendarific API key to enable ToU calculations
  - Get a free API key from [Calendarific.com](https://calendarific.com)
  - Without API key: Uses standard non-ToU tariff
  - With API key: Automatically enables ToU with peak/off-peak splitting
4. Finish setup

### Changing Settings Later

Go to Settings > Devices & Services > TNB Calculator > Configure.

- **Replaced your meter?** Choose the new one there. Do not delete the entry. Totals, history, NEM balance and settings are kept, and counting goes on from the new meter's present reading. If Settings > Repairs shows a jump on the old meter, answer it first, or that amount is dropped.
- **No more solar or ToU?** Clear the export sensor or the Calendarific API key.
- **Billing start day:** see [Custom Billing Cycles](#monthly-calculation--custom-billing-cycles).

## Requirements

### Required:
- Home Assistant 2024.12 or newer
- Import energy sensor (kWh, Wh or MWh) - tracks your total electricity consumption
- Export energy sensor (kWh, Wh or MWh) - optional, for solar users

### Optional (for ToU):
- Calendarific API key (free from calendarific.com)
- Internet connection for holiday detection

**Note**: The integration automatically handles peak/off-peak splitting internally when ToU is enabled. You don't need separate peak/off-peak sensors.

## Sensor Entities

After setup, these sensors will be created:

### Main Sensors
- **Total Cost (ToU)**: Your monthly TNB bill with Time of Use rates
- **Total Cost (Non-ToU)**: Your monthly bill with flat tariff
- **Import Energy**: Monthly electricity imported in kWh
- **Export Energy**: Monthly electricity exported in kWh
- **Net Energy**: Net consumption (Import - Export) in kWh
- **NEM Excess Credit**: Excess NEM credit carried forward (kWh)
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

### Settings on the Device Page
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
- **AFA rate**: TNB's rate for each month. The integration reads TNB's public rate file once a day and sends no user data. Until TNB confirms a new month, the last confirmed rate is used
- A billing cycle over a month end uses the rate and threshold of each month
- The energy rate is higher when a cycle's usage is above 1,500 kWh
- Calculates export credits for solar users, at the same energy rate as the import. This has not been checked against a real solar bill
- ToU mode automatically splits import energy and applies appropriate rates and NEM rebates
- NEM credits are capped at import base charges (KWTBB/Service Tax are never offset), so total cost never goes negative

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

### Dashboard Cards
You can add these sensors to your dashboard:

```yaml
type: entities
entities:
  - entity: sensor.tnb_calculator_total_cost_non_tou  # or total_cost_tou
  - entity: sensor.tnb_calculator_import_energy
  - entity: sensor.tnb_calculator_net_energy
```

## Pre-built Dashboard (Bubble Card + ApexCharts)
- **Location:** `dashboards/tnb_calculator_dashboard.yaml`
- **Dependencies:**
  - [Bubble Card](https://github.com/Clooos/Bubble-Card)
  - [ApexCharts Card](https://github.com/RomRider/apexcharts-card)

### Use as a dedicated dashboard
1. Make sure both custom cards are installed and added under *Settings -> Dashboards Resources*.
2. Copy `dashboards/tnb_calculator_dashboard.yaml` into your `config/www/` (or include it via your dashboard YAML).
3. In Home Assistant, create a new dashboard and paste the contents of the file. It renders monthly summaries, daily usage, diagnostics, and service buttons.

### Add as an extra view to an existing dashboard
1. Open your dashboard YAML.
2. Append the `views:` block from `dashboards/tnb_calculator_dashboard.yaml` (or merge its single view with your layout).
3. Update entity IDs if you renamed any sensors.

The layout uses Bubble Card for quick metrics and ApexCharts for energy/cost trends. Buttons at the bottom call `tnb_calculator.compare_with_bill` and `tnb_calculator.reset_storage`.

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
- If you set the AFA rate yourself, it is used until you run `reset_tariff_rates`, but only while the **Auto Fetch Tariffs** switch is off. With the switch on, TNB's rate takes over again. Turn the switch off first, then set your rate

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
