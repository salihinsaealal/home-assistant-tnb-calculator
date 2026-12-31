<div align="center">

<img src="https://raw.githubusercontent.com/salihinsaealal/home-assistant-tnb-calculator/master/icon.png" alt="TNB Calculator" width="120"/>

# TNB Calculator

[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-donate-ff813f.svg)](https://buymeacoffee.com/salihin)

**Calculate your TNB electricity costs in Malaysia**

</div>

<img src="https://raw.githubusercontent.com/salihinsaealal/home-assistant-tnb-calculator/master/images/dashboard.webp" alt="The TNB Calculator dashboard: a house with solar panels selling to TNB, the AFA limit, the bill so far, the history by day, today's rates, the AFA rate and solar" width="100%"/>

A Home Assistant integration to calculate your TNB (Tenaga Nasional Berhad) electricity costs in Malaysia. Supports both Time of Use (ToU) and non-ToU tariffs with accurate monthly billing calculations.

## Features

- **Automatic ToU Detection**: Simply provide your Calendarific API key to enable Time of Use calculations
- **Peak/Off-Peak Splitting**: Integration automatically splits your import energy into peak (2PM-10PM weekdays) and off-peak (10PM-2PM + weekends + holidays) based on TNB schedule
- **Monthly Reset**: Automatically resets on your billing start day (the 1st, unless you change it) to match your TNB billing cycle
- **Holiday Detection**: Uses Calendarific API to identify Malaysian public holidays for accurate off-peak rates
- **Persistent Storage**: Monthly data survives Home Assistant restarts, integration updates, and delete/re-add operations
- **Smart Meter Reset Handling**: Automatically detects and handles daily/monthly meter resets
- **Dashboard Included**: Animated cards for your home, bill, rates, history and solar, with nothing else to install
- **Check with TNB**: Compares your meter with TNB's own figures, and can use those instead. Optional, and needs the MyTNB integration
- **Follows TNB's Calculator**: Bills are worked out the way TNB's own online calculator does it, for both ToU and non-ToU

## What's New in v5.2.1

### Check your meter against TNB's own figures

- **Check with TNB** — A new card shows your meter beside TNB's figures, day by day, and says if they tally. It needs the separate [MyTNB](https://github.com/feiming/homeassistant-MyTNB) integration, which is made by someone else and is optional. Without it, the card stays hidden and you miss nothing else.
- **The check opens from the house** — With MyTNB, the home card has a button **TNB check**. It opens the whole check in a window, so a small dashboard does not need a card for it.
- **New Year and Christmas** — Fireworks and confetti on 1 January, and a lit tree at the road on 25 December, in every home. Deepavali has moved from the house to the road and the tree too.
- **Sync, and Undo** — Did your meter miss some days, or was it connected the wrong way round? Press **Sync** to use TNB's import instead, at the hours in which it was used. Nothing changes until you press it, and **Undo** brings your meter's figures back.
- **Last month too, with its bill** — The last closed month can be synced until the next one closes. Add the import and export of TNB's bill, and the month gets exactly those figures.
- **TNB's data has its own colour** — In the **Day** view of the History card, import from TNB is green and import from your meter stays blue.

**For solar homes:**

- **Correct solar credit** — TNB credits your export only up to the kWh you imported. The rest goes on to the next month in kWh. Before, all of the export was credited.
- **The NEM balance is now used** — What is left of one month lowers the next bill. It expires on 31 December, as with TNB. The house shows how much you have.
- **Solar without NEM?** — Turn off **My solar export is under NEM** in setup or Configure. Your export is still shown, but gives no credit.

**Your running bill and your NEM balance can change after this update.** The balance is worked out again from this year's bills, unless you have set it yourself since the last one. It can become lower, but never higher. Compare it with your last TNB bill, and correct it with `calibrate_nem_balance` if needed. Bills of closed months stay as they are, unless you sync the last one with TNB.

**Did you paste the dashboard before?** Paste it again to get the new card, or add the card yourself. Search for "TNB" in **Add card**.

How to use the check and the sync: [README](https://github.com/salihinsaealal/home-assistant-tnb-calculator#check-with-tnb).

## What's New in v5.1.0

### A 3D house that shows where your power goes

Bills are calculated as before.

- **A 3D house** — It follows the time of day and your weather, with decorations on festive days.
- **Light runs through the cables** — Gold is your solar power, orange is TNB at the peak rate, blue is TNB off-peak. More power means more and faster light. Choose your power sensors in Configure > **Dashboard cards**.
- **Any weather integration works** — Choose it as **Weather source** in the same place. Clouds, rain, storms and haze are shown.
- **A calmer AFA limit** — The red alarm and the flag are gone. You are warned before the limit, while you can still do something. After it, the card only says that AFA applies and what it costs.
- **Slow screen?** — Edit the home card and set **Drawing** to **Flat**.

## What's New in v5.0

### An animated dashboard, your own AFA rate, and tidy devices

Bills are calculated as in v4.5.1. Your entity IDs, their history and your totals stay.

- **New dashboard** — An animated house shows your power flow, your meter and how close you are to the AFA limit. More cards show the bill, today's rates, the AFA rate, your history and solar. The cards come with the integration.
- **Your own AFA rate** — Type it in the new **AFA Rate** field. It stays until you press **Use TNB's AFA Rate**, also in a new month.
- **Your AFA link works** — Save the address of your own rate server in **AFA API URL**.
- **Devices** — Entities are sorted into TNB Calculator, Bill, Energy, Today, Solar, and Rates & AFA.
- **Day and Month in the History card** (v5.0.2) — See each day of a billing cycle, or each month of a year with its bill. Tap a bar for its numbers.
- **Better on phones and wide screens** (v5.0.2) — The cards no longer show "Configuration error" when a phone loads them slowly. For the new arrangement on wide screens, paste the dashboard again.
- **New icon** (v5.0.1) — Shown by Home Assistant 2026.3 and newer.

**Before you update:** Make a backup. Coming from v4.5.0 or older, read the v4.5.1 notes below too, because your costs will change. Automations that target the whole TNB Calculator device now reach only the entities still on that device; choose the new device or the entity. A link saved earlier in **AFA API URL** now works, so its rate can replace TNB's; clear the field to use TNB's. If you go back to v4.5.x with **Auto Fetch Tariffs** on, your own rate and your link are lost at its next fetch.

## What's New in v4.5.1

### ✅ Correct bills, and recording that does not stop

**Your costs will change after this update, because the old ones were wrong.** At 800 kWh in December 2026, the general tariff goes from RM345.88 to RM328.62. ToU (240 kWh peak) goes to RM317.46, from RM386.64 with the current AFA rate or RM309.66 with v4.5.0's built-in January rate. So some bills go up. Closed months are not recalculated.

- **Right usage limit** — AFA, the RM10 retail charge and service tax apply only above 800 kWh until 31 December 2026. After that 600 kWh is used, but the limit for 2027 is not confirmed.
- **Right AFA rate every month** — Built in, and checked daily against TNB's public rate file. No user data is sent.
- **Outages and restarts** — They no longer freeze totals. Impossible jumps are not added by themselves: they appear in Settings > Repairs. If your totals were frozen, the update usually counts the missed usage itself, or asks you in Settings > Repairs. Compare your total with your meter before you add anything by hand.
- **New meter?** — Choose it in Configure and keep your data. Do not delete the entry. Answer any open jump notice first.
- **Configure works again** on current Home Assistant.

**Before you update:** Home Assistant 2024.12 or newer is required. Meters in Wh or MWh start from a new baseline; correct old totals with `set_import_energy_values`. Solar credit had not been checked against a real solar bill; since v5.2.0 it is checked, and corrected.

## What's New in v4.5.0

### 🚀 Better spike visibility, instant fix button

- **Spike indicator sensor** — New diagnostic sensor shows `on`/`off` spike status at a glance.
- **HA notification alert** — Persistent banner fires when spike is first detected, auto-dismisses when resolved.
- **Instant fix** — Pressing "Accept Spike Reading" now takes effect immediately (integration reload).
- **Smarter button** — Greyed out when not needed, active only when spike is blocking data.

## What's New in v4.4.9

### 🔧 Smarter spike detection — no more stuck readings

**The problem:** If your energy sensor went offline (router reboot, WiFi dropout), the jump when it came back looked like a "spike" and got permanently rejected. Your data stopped updating forever.

**The fix:**
- **Time-aware recovery** — Accounts for how long the sensor was offline and correctly accepts catch-up energy. No data lost.
- **Auto-reset** — If timestamps are missing, auto-recovers after 3 attempts.
- **New "Accept Spike Reading" button** — On the integration page under Diagnostics. Press to manually accept a blocked reading.

### What's New in v4.4.7

### AFA optimization sensor fix

- Fixed `ideal_import_kwh_tou` and `ideal_import_kwh_non_tou` sensors showing as unavailable when the optimization calculation takes the early-return fallback path (PR #4, @zubir2k).

## What's New in v4.4.5

### Solar / NEM billing accuracy and monthly bill history

- NEM export credits capped at import base charges (no negative bills). Since v5.2.0 the export is credited only up to the imported kWh, as on TNB's bill.
- New sensor: `sensor.tnb_calculator_nem_excess_kwh` (excess NEM credit carried forward).
- New sensor: `sensor.tnb_calculator_monthly_bill` with last-12-month history in attributes.
- New service: `tnb_calculator.calibrate_monthly_cost` for actual bill storage.
- Accurate daily peak/off-peak tracking with delta-based, boundary-aware splitting.

## Dashboard

The cards come with the integration. You need nothing else from HACS.

1. After the update, reload the page in your browser once.
2. Go to Settings > Dashboards, click **Add dashboard**, then **New dashboard from scratch**. Give it a name and open it.
3. Click the pencil (**Edit dashboard**), then the three dots, then **Raw configuration editor**.
4. Delete what is there and paste all of `tnb_calculator_cards.yaml`, from the `dashboards` folder on GitHub.
5. Save, then close the editor.

To show live power and weather on the house, go to Configure and open **Dashboard cards**. On a slow screen, edit the home card and set **Drawing** to **Flat**. Peak colours and festive decorations need a Calendarific API key, except those for New Year and Christmas.

## Optional: Your Own AFA Rate Server

You normally do not need this. TNB's Automatic Fuel Adjustment (AFA) rates are built in, and the integration checks TNB's public rate file every day.

To use your own server, save its address in the **AFA API URL** field, on the device **TNB Calculator Rates & AFA**. Its rate is then used instead of TNB's. It is fetched at once and then every week, and the **Auto Fetch Tariffs** switch does not replace it. To go back to TNB's rate, clear the field.

There are also:

- **External scraper service** (FastAPI + Playwright) in `tnb-afa-scraper/`
- **Automation blueprint** in `blueprints/automation/tnb_calculator/auto_update_afa_rate.yaml`, if you want to choose the time of the fetch yourself

### External scraper (tnb-afa-scraper)

Run the scraper on a small Linux server (e.g. N150 Ubuntu) with Docker Compose. It exposes:

```http
GET /afa/simple
```

Example response:

```json
{
  "afa_rate": 0.0379,
  "afa_rate_raw": 0.0379,
  "effective_date": "2026-12-01",
  "last_scraped": "2026-12-26T06:00:00"
}
```

The integration reads the `afa_rate` field, which is negative for a rebate. The link to save is `http://<your-server-ip>:8001/afa/simple`.

### Automation blueprint

1. Copy the blueprint file to your Home Assistant config:

 ```text
   /config/blueprints/automation/tnb_calculator/auto_update_afa_rate.yaml
   ```

2. In Home Assistant, go to Settings -> Automations & Scenes -> Blueprints.
3. Select "TNB Calculator - Auto Update AFA Rate" and choose Create automation from blueprint.
4. Configure:
 - **Scraper API URL**: `http://<N150-IP>:8001/afa/simple`
 - **Time of day**: e.g. `00:10:00`
 - **Day of month**: e.g. `1`

The automation will call `tnb_calculator.fetch_afa_rate` monthly with the scraper URL and update the AFA rate automatically. Use the same address as in **AFA API URL**. If you use a different address, its rate is used instead of your link's rate. The **Auto Fetch Tariffs** switch can replace it.

## Configuration

1. Go to Settings > Devices & Services
2. Click "Add Integration"
3. Search for "TNB Calculator"
4. Follow the setup steps:
 - Select your **import energy sensor** (required)
 - Select your **export energy sensor** (optional, for solar users). Is your solar not under NEM? Turn off **My solar export is under NEM**
 - **Optional**: Enter your Calendarific API key to enable ToU calculations
 - Get a free API key from [Calendarific.com](https://calendarific.com)

## Requirements

### Required:
- Home Assistant 2024.12 or newer
- Import energy sensor (kWh, Wh or MWh) - tracks your total electricity consumption

### Optional:
- Export energy sensor (kWh, Wh or MWh) - for solar users
- Calendarific API key (free) - for Time of Use calculations
- The [MyTNB](https://github.com/feiming/homeassistant-MyTNB) integration, made by someone else - for Check with TNB

## Sensor Entities

After setup, these sensors will be created:

### Main Sensors
- **Total Cost (ToU/Non-ToU)**: Your monthly TNB bill
- **Import/Export Energy**: Monthly electricity flow in kWh
- **Net Energy**: Net consumption (Import - Export)
- **Predicted Monthly Cost**: Smart forecast with 5% tolerance
- **Today Import/Export/Cost**: Real-time daily tracking

### Status & Automation
- **Period Status**: Peak/Off-Peak indicator
- **Usage Tier**: Billing tier, based on the AFA threshold (for example Below 800 kWh, 800-1500 kWh, Above 1500 kWh)
- **AFA Rate**: The rate in use. It follows TNB, or you can set your own
- **AFA Threshold**: The usage limit for AFA, the RM10 retail charge and service tax. It follows TNB, or you can set it
- **Peak Period/Holiday Today**: Binary sensors for automations

### Diagnostic Sensors
- **Prediction Method**: Shows Cost Trend or Hybrid algorithm
- **Configuration Scenario**: Your setup type (e.g., "Import + Export (ToU)")
- **Storage Health**: Data persistence status
- **Validation Status**: Configuration health check

### Detailed Cost Breakdown (ToU only)
- Generation Charge Peak/Off Peak, Capacity, Network, Service Tax
- KWTBB Charge, NEM Rebates, Rate Sensors

## Support

For issues or questions:
1. Check the [troubleshooting guide](https://github.com/salihinsaealal/home-assistant-tnb-calculator/blob/master/troubleshooting.md)
2. Review Home Assistant logs for error messages
3. [Open an issue](https://github.com/salihinsaealal/home-assistant-tnb-calculator/issues) on GitHub
