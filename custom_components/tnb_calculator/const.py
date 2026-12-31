"""Constants for TNB Calculator integration."""

from homeassistant.helpers.entity import EntityCategory

DOMAIN = "tnb_calculator"

DEFAULT_NAME = "TNB Calculator"
DEFAULT_UPDATE_INTERVAL = 300  # 5 minutes

# Configuration keys
CONF_IMPORT_ENTITY = "import_entity"
CONF_EXPORT_ENTITY = "export_entity"
CONF_NEM = "nem"  # whether solar export is under NEM; on when missing
CONF_CALENDARIFIC_API_KEY = "calendarific_api_key"
# Options that Configure leaves for the next setup, which removes them once the
# storage file has the result: {"from": entity ID or None, "at": ISO time}
CONF_REPLACED_IMPORT = "replaced_import"
CONF_REPLACED_EXPORT = "replaced_export"
CONF_COUNTRY = "country"
CONF_YEAR = "year"
CONF_BILLING_START_DAY = "billing_start_day"
# Which of MyTNB's statistics is this home's meter. Only asked when it has several.
CONF_TNB_STATISTIC = "tnb_statistic"
# What the dashboard cards show. No bill uses them.
CONF_CARDS = "cards"  # their section in Configure; the options store them flat
CONF_GRID_POWER = "grid_power"
CONF_GRID_POWER_REVERSED = "grid_power_reversed"
CONF_SOLAR_POWER = "solar_power"
CONF_WEATHER = "weather"
CONF_VERSION = "5.2.0"

# Tariff defaults (can be overridden via service)
DEFAULT_RETAILING_CHARGE = 10.0    # MYR fixed charge for usage above the AFA threshold

# Tariff source types
TARIFF_SOURCE_DEFAULT = "default"
TARIFF_SOURCE_MANUAL = "manual"
TARIFF_SOURCE_API = "api"
TARIFF_SOURCE_WEBHOOK = "webhook"

# Tariff API configuration
CONF_TARIFF_API_URL = "tariff_api_url"
DEFAULT_TARIFF_API_URL = None  # No default - user must configure
TARIFF_API_TIMEOUT = 10  # seconds

# Auto-fetch tariff configuration (experimental)
AUTO_FETCH_API_URL = "https://tnb.cikgusaleh.work/complete"
AFA_AUTO_FETCH_API_URL = "https://tnb.cikgusaleh.work/afa/simple"
AUTO_FETCH_ENABLED_KEY = "auto_fetch_enabled"

# TNB's own file, read once a day for the AFA rates and the threshold
TNB_RATES_URL = "https://www.mytnb.com.my/tariff/js/rates.js"

# Webhook configuration
WEBHOOK_ID = "tnb_calculator_tariff_webhook"

# Base sensor types (always exposed) - ordered by priority
BASE_SENSOR_TYPES = {
    # PRIORITY: Most important sensors at the top - Both cost types for easy comparison
    "total_cost_tou": {
        "name": "Total Cost (ToU)",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": None,  # Main entity
    },
    "total_cost_non_tou": {
        "name": "Total Cost (Non-ToU)",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": None,  # Main entity
    },
    "import_energy": {
        "name": "Import Energy",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": "total_increasing",
        "entity_category": None,  # Main entity
    },
    "export_energy": {
        "name": "Export Energy",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": "total_increasing",
        "entity_category": None,  # Main entity
    },
    "net_energy": {
        "name": "Net Energy",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": "total",  # Goes negative when exporting more than importing
        "entity_category": None,  # Main entity
    },
    "nem_excess_kwh": {
        "name": "NEM Excess Credit",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": "measurement",
        "entity_category": None,  # Main entity
        "icon": "mdi:solar-power-variant",
    },
    "monthly_bill": {
        "name": "Monthly Bill",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "total",
        "entity_category": None,  # Main entity
        "icon": "mdi:receipt-text",
    },
    # Status sensors for monitoring
    "day_status": {
        "name": "Day Status",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "entity_category": None,  # Main entity
    },
    "period_status": {
        "name": "Period Status",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "entity_category": None,  # Main entity
    },
    # Prediction sensors
    "predicted_monthly_cost": {
        "name": "Predicted Monthly Cost",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": None,
        "entity_category": None,  # Main entity
    },
    "predicted_monthly_kwh": {
        "name": "Predicted Monthly Import",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": None,
        "entity_category": None,  # Main entity
    },
    "predicted_from_trend": {
        "name": "Predicted Cost (Current Trend)",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": None,
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "predicted_from_history": {
        "name": "Predicted Cost (Historical)",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": None,
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "prediction_confidence": {
        "name": "Prediction Confidence",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "daily_average_cost": {
        "name": "Daily Average Cost",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": None,
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "daily_average_kwh": {
        "name": "Daily Average Consumption",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": None,
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "days_remaining": {
        "name": "Days Until Reset",
        "unit": "days",
        "device_class": None,
        "state_class": None,
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    # Daily usage sensors (today's consumption)
    "today_import_kwh": {
        "name": "Today Import",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": "total_increasing",
        "entity_category": None,  # Main entity
    },
    "today_export_kwh": {
        "name": "Today Export",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": "total_increasing",
        "entity_category": None,  # Main entity
    },
    "today_net_kwh": {
        "name": "Today Net Usage",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": "measurement",
        "entity_category": None,  # Main entity
    },
    "today_cost_tou": {
        "name": "Today Cost (ToU)",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": None,  # Main entity
    },
    "today_cost_non_tou": {
        "name": "Today Cost (Non-ToU)",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": None,  # Main entity
    },
    "today_import_peak_kwh": {
        "name": "Today Import Peak",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": "total_increasing",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "today_import_offpeak_kwh": {
        "name": "Today Import Off-Peak",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": "total_increasing",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    # Binary sensors for automations
    "peak_period": {
        "name": "Peak Period",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "entity_category": None,  # Main entity (for automations)
    },
    "high_usage_alert": {
        "name": "High Usage Alert",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "entity_category": None,  # Main entity (for automations)
    },
    "holiday_today": {
        "name": "Holiday Today",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "entity_category": None,  # Main entity (for automations)
    },
    "spike_detected": {
        "name": "Spike Detected",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "entity_category": EntityCategory.DIAGNOSTIC,
        "icon": "mdi:alert-circle",
    },
    # Status sensors
    "tier_status": {
        "name": "Usage Tier",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "entity_category": None,  # Main entity
    },
    # Optimization sensors - AFA sweet spot analysis
    "ideal_import_kwh": {
        "name": "Ideal Monthly Import",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": "measurement",
        "entity_category": None,  # Main entity
        "icon": "mdi:target",
    },
    "ideal_import_kwh_tou": {
        "name": "Ideal Import (ToU)",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": "measurement",
        "entity_category": None,  # Main entity
        "icon": "mdi:target",
    },
    "ideal_import_kwh_non_tou": {
        "name": "Ideal Import (Non-ToU)",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": "measurement",
        "entity_category": None,  # Main entity
        "icon": "mdi:target",
    },
    "savings_if_ideal_kwh": {
        "name": "Savings at Ideal Import",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": None,  # Main entity
        "icon": "mdi:piggy-bank",
    },
    "afa_optimization_savings": {
        "name": "AFA Optimization Savings",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": None,  # Main entity
        "icon": "mdi:cash-refund",
    },
    "afa_weird_zone": {
        "name": "AFA Weird Zone",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "entity_category": None,  # Main entity (for automations)
        "icon": "mdi:alert-circle",
    },
    "afa_value_zone": {
        "name": "AFA Value Zone",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "entity_category": None,  # Main entity (for automations)
        "icon": "mdi:hand-coin",
    },
    "afa_explanation": {
        "name": "AFA Explanation",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "entity_category": None,  # Main entity
        "icon": "mdi:information-outline",
    },
    # Diagnostic sensors (health & monitoring)
    "storage_health": {
        "name": "Storage Health",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "cached_holidays_count": {
        "name": "Cached Holidays",
        "unit": "holidays",
        "device_class": None,
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "last_update": {
        "name": "Last Update",
        "unit": None,
        "device_class": "timestamp",
        "state_class": None,
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "integration_uptime": {
        "name": "Integration Uptime",
        "unit": "hours",
        "device_class": "duration",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "validation_status": {
        "name": "Validation Status",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "prediction_method": {
        "name": "Prediction Method",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "configuration_scenario": {
        "name": "Configuration Scenario",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    # Secondary cost breakdown
    "peak_cost": {
        "name": "Peak Cost",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "off_peak_cost": {
        "name": "Off Peak Cost",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    # Rate sensors (always visible)
    "rate_import": {
        "name": "Import Rate",
        "unit": "MYR/kWh",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "rate_capacity": {
        "name": "Capacity Rate",
        "unit": "MYR/kWh",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "rate_network": {
        "name": "Network Rate",
        "unit": "MYR/kWh",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "rate_ict": {
        "name": "ICT Rate",
        "unit": "MYR/kWh",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
}

# Additional sensors exposed when ToU processing is available
TOU_SENSOR_TYPES = {
    # PRIORITY: ToU energy breakdown at top
    "import_peak_energy": {
        "name": "Import Peak Energy",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": "total_increasing",
        "entity_category": None,  # Main entity
    },
    "import_offpeak_energy": {
        "name": "Import Off Peak Energy",
        "unit": "kWh",
        "device_class": "energy",
        "state_class": "total_increasing",
        "entity_category": None,  # Main entity
    },
    # Detailed charges (diagnostic - hidden by default)
    "charge_generation_peak": {
        "name": "Generation Charge Peak",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "charge_generation_offpeak": {
        "name": "Generation Charge Offpeak",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "charge_afa": {
        "name": "AFA Charge",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "charge_capacity": {
        "name": "Capacity Charge",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "charge_network": {
        "name": "Network Charge",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "charge_retailing": {
        "name": "Retailing Charge",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "charge_ict": {
        "name": "ICT Adjustment",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "charge_service_tax": {
        "name": "Service Tax",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "charge_kwtbb": {
        "name": "KWTBB Charge",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    # Rebates (diagnostic - hidden by default)
    "rebate_nem_peak": {
        "name": "NEM Rebate Peak",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "rebate_nem_offpeak": {
        "name": "NEM Rebate Offpeak",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "rebate_nem_capacity": {
        "name": "NEM Rebate Capacity",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "rebate_nem_network": {
        "name": "NEM Rebate Network",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "rebate_insentif": {
        "name": "Insentif Leveling Rebate",
        "unit": "MYR",
        "device_class": "monetary",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    # ToU-specific rates (diagnostic - hidden by default)
    "rate_generation_peak": {
        "name": "Generation Peak Rate",
        "unit": "MYR/kWh",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "rate_generation_offpeak": {
        "name": "Generation Off Peak Rate",
        "unit": "MYR/kWh",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "rate_nem_peak": {
        "name": "NEM Peak Rate",
        "unit": "MYR/kWh",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "rate_nem_offpeak": {
        "name": "NEM Offpeak Rate",
        "unit": "MYR/kWh",
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    # Tariff override sensors
    "rate_afa": {
        "name": "AFA Rate",
        "unit": "MYR/kWh",
        "device_class": None,
        "state_class": "measurement",
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "tariff_source": {
        "name": "Tariff Source",
        "unit": None,
        "device_class": None,
        "state_class": None,
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
    "tariff_last_updated": {
        "name": "Tariff Last Updated",
        "unit": None,
        "device_class": "timestamp",
        "state_class": None,
        "entity_category": EntityCategory.DIAGNOSTIC,
    },
}

ALL_SENSOR_TYPES = {**BASE_SENSOR_TYPES, **TOU_SENSOR_TYPES}

# Calendarific API
CALENDARIFIC_BASE_URL = "https://calendarific.com/api/v2"
CALENDARIFIC_HOLIDAYS_ENDPOINT = "/holidays"
