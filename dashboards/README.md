# TNB Calculator Dashboards

Ready-made dashboards for the TNB Calculator integration.

## Cards Dashboard (recommended)

`tnb_calculator_cards.yaml`, for TNB Calculator 5.2 and newer. The cards come with the integration, so you need nothing else from HACS. It shows your home, the AFA limit, the bill, the rates, the history and solar, on a computer and on a phone.

<img src="https://raw.githubusercontent.com/salihinsaealal/home-assistant-tnb-calculator/master/images/dashboard.webp" alt="The TNB Calculator dashboard: a house with solar panels selling to TNB, the AFA limit, the bill so far, the history by day, today's rates, the AFA rate and solar" width="100%"/>

### Add it

1. After the update, reload the page in your browser once. In the phone app, close the app completely and open it again
2. Go to Settings > Dashboards, click **Add dashboard**, then **New dashboard from scratch**. Give it a name and open it
3. Click the pencil (**Edit dashboard**), then the three dots, then **Raw configuration editor**
4. Delete what is there and paste all of `tnb_calculator_cards.yaml`
5. Save, then close the editor

Do this in a **new** dashboard. Pasting replaces everything that was in it.

**Did you paste it before 5.0.2?** The cards get better by themselves with the update. Only for the new arrangement, with three columns on a wide screen, you have to paste the file again.

**Did you paste it before 5.2?** Paste it again to get the card **Check with TNB**, or add only that card as below. You can also leave it out and press **TNB check** on the house. To hide that button, edit the home card, or write `check_button: false` in YAML.

**Only want some of the cards?** Edit any dashboard, click **Add card** and search for "TNB".

### Choose your power sensors and weather

This is optional. Go to Settings > Devices & services > TNB Calculator > Configure and open **Dashboard cards**.

| Setting | What to choose |
|---|---|
| **Grid power sensor** | The power from TNB now, in W or kW. A positive number means buying, a negative one means selling |
| **Grid power is negative when buying** | Turn this on if your sensor shows the opposite |
| **Solar power sensor** | The power your panels make now, in W or kW. Leave empty without solar |
| **Weather source** | Any weather integration you have, such as Met.no, OpenWeatherMap or Pirate Weather. Shows clouds, rain, storms and haze. When empty, the sky is clear |

They only change what the cards show, never your bill.

### The cards

| Card | What it shows |
|---|---|
| `custom:tnb-home-card` | Your home, the power flow, and your usage against the AFA limit. With the MyTNB integration, the button **TNB check** opens the check in a window |
| `custom:tnb-afa-card` | Your usage against the AFA limit |
| `custom:tnb-bill-card` | The bill so far, line by line |
| `custom:tnb-rates-card` | Today's peak and off-peak hours. Only shown with Time of Use |
| `custom:tnb-afa-rate-card` | The AFA rate and where it comes from. Here you can set your own rate, or remove it |
| `custom:tnb-history-card` | Your last 12 bills, and the energy of each day or month. See below |
| `custom:tnb-check-card` | Your meter beside TNB's own figures, with **Sync** and **Undo**. Only shown with the MyTNB integration. [How it works](../README.md#check-with-tnb) |
| `custom:tnb-solar-card` | Energy sent to TNB, the credit, and the NEM balance. Only shown with an export sensor |

- **Day** in the History card shows each day of a billing cycle. Tap a bar for its energy from and to TNB. There is no bill for a single day. After a sync with TNB, import from TNB is green
- **Month** shows each billing cycle of a year. Tap a bar for its energy and bill, then **Show days** to open it. A month without a kept bill shows its energy only
- The arrows go back as far as Home Assistant has the energy of your meter, or a bill is kept
- **Peak colours and festive decorations** need Time of Use, so a Calendarific API key. There are decorations for Hari Raya, Chinese New Year, Deepavali, Merdeka and Malaysia Day. New Year and Christmas have theirs in every home
- **The light in the cables** moves with the power: more power, more and faster light. Gold is your solar power, orange is TNB at the peak rate, blue is TNB off-peak, and grey is TNB without Time of Use
- **NEM credit** beside the TNB pole is what is left after the running bill. In December it also says when it expires
- **Close to the AFA limit**, the home card says beside the meter how much is left. **Above it**, the card says **AFA applies** with the extra cost, the power you buy glows brighter, and the usage over the limit is amber

### Settings of a card

| In the editor | In YAML | |
|---|---|---|
| **Motion** | `motion: false` | Turns off the animations of this card |
| **Drawing** | `drawing: flat` | Only for the home card. A flat house instead of the 3D one, for slow screens |
| **Button for the check with TNB** | `check_button: false` | Only for the home card, and only shown with MyTNB. Hides the button **TNB check** |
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

You do not have to add the cards as a resource, also if you keep your resources in YAML. The integration then loads them on every page by itself. On a slow connection a card can be empty for a moment. If a file does not load, the cards try again by themselves.

---

## Older Dashboard

`tnb_calculator_dashboard.yaml` still works. It shows costs and energy in plain lists and charts, and needs the [ApexCharts Card](https://github.com/RomRider/apexcharts-card) from HACS.

**Add it.** The file is one view, not a whole dashboard, so do not paste it into the Raw configuration editor:

1. Install the ApexCharts Card from HACS, then reload the page
2. Go to Settings > Dashboards, click **Add dashboard**, then **New dashboard from scratch**. Give it a name and open it
3. Click the pencil (**Edit dashboard**), then the pencil next to the name of the view
4. Click the three dots, then **Edit in YAML**
5. Delete what is there, paste all of `tnb_calculator_dashboard.yaml` and save

**Change it.** If you renamed your TNB Calculator sensors, change the `entity:` lines to your entity IDs. For another time range in a chart, change its `graph_span:`.

---

## Troubleshooting

### "Custom element doesn't exist: tnb-..."
- Reload the page (Ctrl+F5 or Cmd+Shift+R). In the phone app, close it completely and open it again
- Check that you installed 5.0 or newer (5.2 or newer for `tnb-check-card`) and restarted Home Assistant

More help with the cards is in the [troubleshooting guide](../troubleshooting.md#dashboard-cards).

### "Custom element doesn't exist: apexcharts-card"
- Install ApexCharts Card via HACS
- Clear browser cache
- Restart Home Assistant

### Charts showing incorrect scale
- Ensure your sensors are reporting numeric values
- Check that sensor units are set correctly (kWh, RM)
- Verify `min: 0` is set in yaxis configuration

---

## Support

For issues or questions:
1. Check the [troubleshooting guide](../troubleshooting.md)
2. Review Home Assistant logs for error messages
3. [Open an issue](https://github.com/salihinsaealal/home-assistant-tnb-calculator/issues) on GitHub
