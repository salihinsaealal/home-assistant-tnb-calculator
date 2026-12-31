# TNB Calculator - Troubleshooting Guide

This guide helps you fix common problems with the TNB Calculator integration.

## Installation Problems

### Integration Not Showing Up
- Make sure you restarted Home Assistant after installation
- Check if the files are in the correct folder: `custom_components/tnb_calculator/`
- Look at Home Assistant logs for error messages

### HACS Installation Failed
- Check your internet connection
- Try clearing HACS cache
- Make sure the repository URL is correct

## Configuration Issues

### Can't Find Energy Sensors
- Go to Developer Tools > States in Home Assistant
- Look for sensors with device_class: energy
- Make sure your energy meter is properly configured
- Check if the sensor is updating with new values

### Setup Wizard Won't Complete
- Make sure you selected a valid energy sensor
- For ToU users, check your Calendarific API key
- Try restarting the setup process

## Sensor Problems

### Sensors Show "Unknown" or "Unavailable"
- Check if your energy sensors are working
- Make sure Home Assistant can read the sensor values
- Try restarting Home Assistant

### Values Not Updating
- Check if your energy meter is sending data
- Verify the sensor entity IDs in the configuration
- Look at the sensor's last_update time

### Sudden Spikes or Energy Meter Resets
The integration reads your meter every 5 minutes and checks each rise.

**Outages**
- When your meter comes back, the energy used meanwhile is added and spread over the time it was away

**Impossible jumps**
- A rise is impossible if it is more than 10 kWh, plus 15 kWh for each hour since the meter reading last changed, or more than 1,000 kWh
- The jump is set aside, not added. Later usage keeps counting
- If the meter goes back to its old reading, the jump is dropped
- If it stays for about 10 minutes, a notice appears in Settings > Repairs:
  - **Count it**: the energy was really used. It is added to your usage
  - **Ignore it**: it was a glitch. Only this jump is left out. The "Accept Spike Reading" button does the same for all waiting jumps
- `sensor.tnb_calculator_spike_detected` is `on` while a jump is waiting

**Meter resets and drops**
- A lower reading adds nothing at first. If it stays low for 3 readings (about 10 minutes), it is accepted as a reset, and counting goes on from the lower value
- If the meter jumps back to its old level within 24 hours, it is treated as a glitch, and the old total is not counted a second time

**New meter**
- Choose it in Configure. Do not delete the integration. Answer any open jump notice first

**Totals that were frozen before 4.5.1**
- If your totals were frozen, the update usually counts the missed usage itself, or asks you in Settings > Repairs. Compare your total with your meter before you add anything by hand.

### Wrong Cost Calculations
- Check which tariff you are on: ToU is used when a Calendarific API key is set, otherwise the general (non-ToU) tariff
- Check that your meter reports in kWh, Wh or MWh
- Check that the billing start day and the AFA Threshold match your bill
- Check the AFA rate, see [Wrong AFA Rate](#wrong-afa-rate)

### Wrong AFA Rate
Look at `number.tnb_calculator_afa_rate`. Its `source` attribute says where the rate comes from:

| `source` | Meaning | To stop using it |
|---|---|---|
| `manual` | Your own rate. It stays until you remove it, also in a new month | Press **Use TNB's AFA Rate** (on the card: **Remove my own rate**) |
| `webhook` | Sent to the integration's webhook | Stop what sends it, then run `reset_tariff_rates`. This also clears your link and your AFA threshold |
| `link` | From your link, or from a URL given to `fetch_afa_rate` or `fetch_all_rates` | Stop any automation that fetches, then clear the **AFA API URL** field. If it is empty already, run `reset_tariff_rates`. To go back to your saved link only, stop the automation and run `fetch_afa_rate` without a URL |
| `tnb` | TNB's rate, read once a day | |
| `built_in` | TNB's rate as known when this version was released. TNB's file has not been read yet | |

- **The rate changed after the update to 5.0:** A link saved in an older version now works, so its rate can replace TNB's. Look at the **AFA API URL** field. To use TNB's rate, clear it
- **Your link does not work:** The `problem` attribute of `text.tnb_calculator_afa_api_url` says why. The last good rate stays, and the link is tried again after an hour
- `reset_tariff_rates` clears everything at once: your own rate, the link and your AFA threshold. Type `RESET` in its confirm field

## Dashboard Cards

### "Custom element doesn't exist" or "Configuration error"
- Reload the page in your browser (Ctrl+F5, or Cmd+Shift+R on a Mac). You may need this once after the update to 5.0. In the phone app, close the app completely and open it again
- Check that you installed 5.0 or newer and restarted Home Assistant
- Look for "Could not load the TNB Calculator dashboard cards" in the logs
- Before 5.0.2, a slow phone connection could cause this too. Update to 5.0.2 or newer

### "This card could not be loaded yet"
- A part of the cards did not reach your browser. They try again by themselves, also when you come back to the page. If it stays, check your connection to Home Assistant, then reload the page

### "TNB Calculator was updated"
- Your browser has files of two versions. Restart Home Assistant if you have not done that since the update, then reload the page

### A Card Is Missing
- **Today's rates** is only shown with Time of Use, so with a Calendarific API key
- **Solar** is only shown with an export sensor
- **Check with TNB** is only shown with the MyTNB integration, once that has data. This can take up to an hour. A dashboard from before 5.2 does not have this card yet
- While you edit the dashboard, they are visible and say why they are hidden

### Check with TNB
- What each result means, and what to do when the past hours could not be corrected: see [Check with TNB](README.md#check-with-tnb)

### No Moving Light or Watts on the House
- Choose the **Grid power sensor** in Configure > **Dashboard cards**. It must report W or kW
- If the house says "Selling to TNB" or "Sending out" while you buy, turn on **Grid power is negative when buying**
- If you have solar, choose the **Solar power sensor** too. The home's use needs both

### The House Is Flat, or the Dashboard Is Slow
- The 3D house needs its pictures. If they do not load, the card shows a flat house and tries again by itself
- On a slow screen, edit the home card and set **Drawing** to **Flat**

### No Peak Colours or Festive Decorations
- Both need Time of Use, so a Calendarific API key
- There are decorations for Hari Raya, Chinese New Year, Deepavali, Merdeka and Malaysia Day

### The Card Is Pale and Says "has given no reading since"
- Your meter's sensor is unavailable, or its state is not a number. Look at that sensor in Home Assistant. A drop of less than 15 minutes is not shown
- Your totals and bill are only counted up to that time. When the meter is back, the energy it measured meanwhile is added. If that is a very large amount, TNB Calculator asks you in Settings > Repairs

### The Card Is Pale and Says "Last updated"
- TNB Calculator has not updated for more than an hour. Check it under Settings > Devices & services, and look at the logs

### Too Much Movement
- Turn off **Motion** in the card's settings. The cards also follow the "reduce motion" setting of your device

### An Automation Stopped Working After the Update to 5.0
- If it targets the whole **TNB Calculator** device, it now reaches only the entities that are still on that device. Choose the new device, or better, choose the entity itself. Entity IDs have not changed

### ToU Specific Issues

#### Holiday Detection Not Working
- Check your internet connection
- Verify your Calendarific API key is valid
- Make sure you have API quota remaining
- Check the integration logs for API errors

#### Wrong Peak/Off-Peak Rates
- Verify your Calendarific API key is working
- Check if holiday detection is functioning (holidays should show as off-peak)
- Ensure your import energy sensor is updating correctly
- Verify the integration is splitting energy correctly (check peak/off-peak sensors)
- Make sure your Home Assistant timezone matches Malaysia (for accurate peak period detection)

## API Key Problems
- Get a new API key from Calendarific website
- Make sure you copied the key correctly
- Check for extra spaces in the key

### API Quota Exceeded
- Free tier allows 1000 calls per month
- Upgrade to paid plan if needed
- The integration checks holidays once per day

## Performance Issues

### Slow Updates
- The integration updates every 5 minutes
- Check your Home Assistant performance
- Make sure your energy sensors update quickly

### High CPU Usage
- Check if you have many energy sensors
- Make sure Calendarific API is responding quickly

## Logs and Debugging

### Check Home Assistant Logs
Go to Settings > System > Logs and look for:
- "TNB Calculator" messages
- Error messages related to the integration
- API call failures

### Debug Mode
Enable debug logging by adding this to configuration.yaml:
```yaml
logger:
  default: info
  logs:
    custom_components.tnb_calculator: debug
```

### Common Log Messages
- "Error updating TNB data" - Check your energy sensors
- "Failed to fetch holidays" or "Error fetching holidays" - Check API key and internet
- "Validation warning" - Check the sensor named in the message
- "Failed to fetch AFA rate from API" - Your own link or server did not answer with a usable rate. The rest of the message says why
- "The import meter jumped from ... is set aside" (or "export meter") - See Settings > Repairs
- "The import meter was reset from ..." (or "export meter") - A lower reading was accepted as a meter reset (shown when info or debug logging is on)
- "Calendarific API key is invalid" (in the setup or Configure form) - Get a new key from Calendarific

## Getting Help

If you can't fix the problem:
1. Check this troubleshooting guide
2. Look at Home Assistant community forums
3. Check the GitHub repository for known issues
4. Provide error logs when asking for help

## Reset and Reinstall

Your totals and history are kept when you remove and add the integration again with the same import meter. To clear them, run `tnb_calculator.reset_storage` with `confirm: RESET`.

If nothing works:
1. Remove the integration from Home Assistant
2. Delete the custom_components/tnb_calculator folder
3. Restart Home Assistant
4. Reinstall the integration
5. Try the setup again
