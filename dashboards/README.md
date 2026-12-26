# TNB Calculator Dashboards

Ready-made dashboards for the TNB Calculator integration.

## Cards Dashboard (recommended)

`tnb_calculator_cards.yaml`, for TNB Calculator 5.0 and newer. The cards come with the integration, so you need nothing else from HACS. It shows your home, the AFA limit, the bill, the rates, the history and solar, on a computer and on a phone.

### Add it

1. After the update to 5.0, reload the page in your browser once. In the phone app, close the app completely and open it again
2. Go to Settings > Dashboards, click **Add dashboard**, then **New dashboard from scratch**. Give it a name and open it
3. Click the pencil (**Edit dashboard**), then the three dots, then **Raw configuration editor**
4. Delete what is there and paste all of `tnb_calculator_cards.yaml`
5. Save, then close the editor

Do this in a **new** dashboard. Pasting replaces everything that was in it.

**Only want some of the cards?** Edit any dashboard, click **Add card** and search for "TNB".

### Choose your power sensors and weather

This is optional. Go to Settings > Devices & services > TNB Calculator > Configure and open **Dashboard cards**.

| Setting | What to choose |
|---|---|
| **Grid power sensor** | The power from TNB now, in W or kW. A positive number means buying, a negative one means selling |
| **Grid power is negative when buying** | Turn this on if your sensor shows the opposite |
| **Solar power sensor** | The power your panels make now, in W or kW. Leave empty without solar |
| **Weather** | Shows clouds and rain |

They only change what the cards show, never your bill.

### The cards

| Card | What it shows |
|---|---|
| `custom:tnb-home-card` | Your home, the power flow, the meter, and a flag close to or above the AFA limit |
| `custom:tnb-afa-card` | Your usage against the AFA limit |
| `custom:tnb-bill-card` | The bill so far, line by line |
| `custom:tnb-rates-card` | Today's peak and off-peak hours. Only shown with Time of Use |
| `custom:tnb-afa-rate-card` | The AFA rate and where it comes from. Here you can set your own rate, or remove it |
| `custom:tnb-history-card` | Your last 12 bills, and the energy of each of the last 30 days |
| `custom:tnb-solar-card` | Energy sent to TNB, the credit, and the NEM balance. Only shown with an export sensor |

- **Peak colours and festive decorations** need Time of Use, so a Calendarific API key. There are decorations for Hari Raya, Chinese New Year, Deepavali, Merdeka and Malaysia Day
- **Above the AFA limit**, the red light around the house runs for about 3 seconds when you open the page and when you pass the limit. Then only the flag, the red meter, the extra cost and a thin red border stay

### Settings of a card

| In the editor | In YAML | |
|---|---|---|
| **Motion** | `motion: false` | Turns off the animations of this card |
| **Home to show** | `entry: <entry ID>` | Only if you have more than one TNB Calculator. Without it, the first one is shown |

In a sections view, the house needs the full 12 columns of a section, and the other cards at least 9.

### Dashboards in YAML mode

Save the file in your Home Assistant `config` folder and add this to `configuration.yaml`. Then restart Home Assistant:

```yaml
lovelace:
  dashboards:
    tnb-energy:
      mode: yaml
      title: TNB
      icon: mdi:home-lightning-bolt
      filename: tnb_calculator_cards.yaml
```

You do not have to add the cards as a resource, also if you keep your resources in YAML. The integration then loads them on every page by itself. If a card shows an error when the page opens, reload the page.

---

## Older Dashboards

These still work. They need other cards from HACS.

### 1. `tnb_calculator_dashboard.yaml` (Basic)
A simple, functional dashboard using standard Home Assistant entities and ApexCharts.

**Requirements:**
- ApexCharts Card (via HACS)

**Features:**
- Basic entity cards for costs and energy
- Monthly cost comparison chart
- Daily energy flow chart

---

### 2. `tnb_calculator_bubble_modern.yaml` (Modern)
An Apple-inspired dashboard with soft colors, clean typography, and intuitive organization.

**Requirements:**
- [Bubble Card](https://github.com/Clooos/Bubble-Card) (via HACS)
- [ApexCharts Card](https://github.com/RomRider/apexcharts-card) (via HACS)

**Design Philosophy:**
- **Soft Colors**: Subtle 12% opacity backgrounds instead of bold gradients
- **Clean Typography**: Lightweight fonts (400-600) with proper hierarchy
- **Organized Sections**: Clear headers (Overview, Energy, Cost, Today, Status, Analytics)
- **Consistent Spacing**: Apple-like margins and padding
- **Minimal Distractions**: Hidden separator lines, focus on content

**Features:**
- Soft, non-intrusive color palette
- Organized into logical sections with headers
- Consistent card sizing and spacing
- Lightweight typography (0.8em labels, 1.3em values)
- Optimized chart appearance
- Works beautifully with any dark theme

**Installation:**
1. Install Bubble Card via HACS:
 - Go to HACS -> Frontend
 - Search for "Bubble Card"
 - Install and restart Home Assistant

2. Install ApexCharts Card via HACS:
 - Go to HACS -> Frontend
 - Search for "ApexCharts Card"
 - Install and restart Home Assistant

3. Copy the dashboard YAML:
 - Navigate to Settings -> Dashboards
 - Create a new dashboard or edit existing
 - Switch to YAML mode
 - Paste the contents of `tnb_calculator_bubble_modern.yaml`

**Sections:**
- **Overview**: Monthly Bill, Forecast, Usage Tier
- **Energy**: Import, Export, Net Energy
- **Cost Breakdown**: ToU vs Flat, Peak vs Off-Peak
- **Today**: Real-time daily import/export
- **Status**: Period, Day Type, Holiday indicators
- **Analytics**: Monthly cost trends, daily energy flow charts

---

### 3. `tnb_calculator_bubble_dashboard.yaml` (Legacy)
The original colorful version with bold gradients. Kept for users who prefer vibrant colors.

---

## Customization

These notes are for the older dashboards.

### Entity Names
If you've renamed your TNB Calculator sensors, update the `entity:` fields in the YAML to match your entity IDs.

### Colors
Modify gradient colors in the `styles:` sections. Example:
```yaml
.bubble-icon-container {
  background: linear-gradient(135deg, #YOUR_COLOR_1, #YOUR_COLOR_2) !important;
}
```

### Layout
- Change `card_layout: large` to `normal` for compact cards
- Adjust `graph_span:` in ApexCharts for different time ranges
- Remove sections you don't need

---

## Troubleshooting

### "Custom element doesn't exist: tnb-..."
- Reload the page (Ctrl+F5 or Cmd+Shift+R). In the phone app, close it completely and open it again
- Check that you installed 5.0 or newer and restarted Home Assistant

More help with the cards is in the [troubleshooting guide](../troubleshooting.md#dashboard-cards).

### "Custom element doesn't exist: bubble-card"
- Install Bubble Card via HACS
- Clear browser cache (Ctrl+F5 or Cmd+Shift+R)
- Restart Home Assistant

### "Custom element doesn't exist: apexcharts-card"
- Install ApexCharts Card via HACS
- Clear browser cache
- Restart Home Assistant

### Charts showing incorrect scale
- Ensure your sensors are reporting numeric values
- Check that sensor units are set correctly (kWh, RM)
- Verify `min: 0` is set in yaxis configuration

### Colors too vibrant
- Use `tnb_calculator_bubble_modern.yaml` for soft, Apple-like colors
- Or adjust opacity values in `styles:` (e.g., `rgba(255, 152, 0, 0.12)` - lower the last number)

---

## Support

For issues or questions:
1. Check the [troubleshooting guide](../troubleshooting.md)
2. Review Home Assistant logs for error messages
3. [Open an issue](https://github.com/salihinsaealal/home-assistant-tnb-calculator/issues) on GitHub
