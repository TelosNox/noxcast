"""Constants for Noxcast."""
from datetime import timedelta

DOMAIN = "noxcast"

# a time series: start of the period in UTC seconds -> value (Wh, W, ...; hourly unless a function says otherwise)
type Series = dict[float, float]
TOTAL = None                             # key of the sum of all arrays in the series per array of NoxcastData

# main entry
# a further site beside the Home Assistant location (sites.py); the first entry has none of them
CONF_SITE_NAME = "site_name"
CONF_SITE_LATITUDE = "latitude"
CONF_SITE_LONGITUDE = "longitude"
CONF_SITE_ELEVATION = "elevation"         # m
CONF_SOC_SENSORS = "soc_sensors"       # until 1.8: batteries whose full state left every array out of learning
CONF_UNENTERED_SOC = "unentered_soc_sensors"  # from 1.8: those of them no battery had (a repair asks for the battery)
CONF_SOC_FULL = "soc_full_pct"            # until 1.9: from what % every battery counted as full (systems.drop_soc_full)
DEFAULT_SOC_FULL = 95
CONF_HOUSE_LOAD = "house_load"           # optional: enables the load forecast
CONF_BASE_LOAD = "base_load_w"           # optional, W: a fixed load in every hour where no house load is measured
CONF_GRID = "grid_power"                  # optional: grid power, > 0 = import (measured instead of derived energy paths)
CONF_GRID_INVERT = "grid_invert"          # the grid sensor counts export as positive
CONF_FEED_IN = "feed_in"                  # until 1.5: surplus can be fed into the grid (bool); now CONF_FEED_IN_MODE
CONF_FEED_IN_MODE = "feed_in_mode"        # the household's feed-in rule: free / limited (W) / percent / none (zero export)
FEED_IN_OPTIONS = ("free", "limited", "percent", "none")
CONF_FEED_IN_LIMIT = "feed_in_limit_w"    # W, with feed_in_mode "limited"
CONF_FEED_IN_PCT = "feed_in_limit_pct"    # % of the installed PV peak power, with feed_in_mode "percent"
CONF_DAY_TYPE = "day_type_entity"         # optional: entity whose state at noon is the day type (workday sensor, input_select)

# consumer subentry: a device with its own power sensor, removed from the base load
SUBENTRY_CONSUMER = "consumer"
CONF_POWER_SENSOR = "power_sensor"
CONF_ENERGY_SENSOR = "energy_sensor"     # instead of a power sensor: energy per program or meter (kWh)
CONF_REMAINING_TIME = "remaining_time"   # optional: minutes a running program still needs
CONF_ELAPSED_TIME = "elapsed_time"       # optional: minutes it has run; with the energy sensor gives its power
CONF_TIMING = "timing"                   # fixed: part of the load forecast; flexible: the forecast picks its moment
TIMING_OPTIONS = ("fixed", "flexible")
CONF_KIND = "kind"                        # fixed consumers: profile, program (runs with an end) or session (on until ...)
KIND_OPTIONS = ("profile", "program", "session", "regulated")
CONF_RUN_POWER = "run_power"              # flexible consumers: power of a run (W), empty = learned
CONF_RUN_MINUTES = "run_minutes"          # duration of a run (min), empty = learned
CONF_START_SHARE = "start_share"          # flexible consumers: PV share (%) from which "start now" turns on
START_SHARE_DEFAULT = 70

# battery subentry: simulated against PV and the load forecast
SUBENTRY_BATTERY = "battery"
CONF_SOC_SENSOR = "soc_sensor"
CONF_BATTERY_POWER = "battery_power"      # optional: charge / discharge power, > 0 = charging (for the card)
CONF_BATTERY_INVERT = "battery_power_invert"
CONF_CAPACITY = "capacity"                # kWh
CONF_MAX_SOC = "max_soc"                  # % or an entity with the current limit
CONF_MAX_SOC_ENTITY = "max_soc_entity"
CONF_MIN_SOC = "min_soc"
CONF_MIN_SOC_ENTITY = "min_soc_entity"
CONF_RESERVE = "reserve"                  # percent points above min_soc where discharging stops in practice
CONF_FULL_MARGIN = "full_margin"          # percent points below max_soc from which it counts as full in learning
DEFAULT_FULL_MARGIN = 3                   # near the top a battery charges slower and PV is curtailed (backtest, 0.7.0)
MAX_FULL_MARGIN = 20                      # the most the battery form allows
CONF_COUPLING = "coupling"                # dc / ac
COUPLING_OPTIONS = ("dc", "ac")
CONF_EFFICIENCY = "efficiency"            # round trip %, empty = default of the coupling
CONF_MAX_CHARGE = "max_charge_w"
CONF_MAX_DISCHARGE = "max_discharge_w"
CONF_PLAN_ENTITY = "plan_entity"         # optional: entity whose attribute "plan" lists grid charging and pauses
CONF_OUTPUT_LIMIT = "output_limit_w"    # until 1.5 on the battery; now on the system (see below)
CONF_BATTERY_ARRAY = "array"             # until 1.5: subentry id of the PV array behind the same inverter

# system subentry: what delivers through one output to the house or to its parent system (docs/concept.md,
# installation model). Arrays and batteries name their system, a subsystem its parent.
SUBENTRY_SYSTEM = "system"
CONF_SYSTEM = "system"                    # on arrays and batteries: subentry id of their system
CONF_PARENT = "parent"                    # on systems: subentry id of the parent system (one level only)
CONF_TEMPLATE = "template"
TEMPLATE_OPTIONS = ("inverter", "pv_battery", "ac_battery", "coupled")
# CONF_OUTPUT_LIMIT: what the system delivers at most (W)
CONF_LIMIT_PER_PHASE = "limit_per_phase"  # the output limit holds per phase (subsystems name their phase)
CONF_PHASE = "phase"
PHASE_OPTIONS = ("l1", "l2", "l3", "three")
CONF_REGULATION = "regulation"            # all: full power; load: self-consumption (follows the meter); fixed: fixed power
REGULATION_OPTIONS = ("all", "load", "fixed")
CONF_FIXED_POWER = "fixed_power_w"
CONF_WHEN_FULL = "when_full"              # until 1.6: battery full, deliver everything or keep covering the load
CONF_OWN_FEED_IN = "own_feed_in"          # a system's deviation from the household's feed-in rule; empty: follows it
OWN_FEED_IN_OPTIONS = ("export", "never")  # feeds the rest in anyway / never feeds in
CONF_CHARGES_FROM = "charges_from"        # own_pv: DC, before the output; house: AC, from the surplus of the house
CHARGES_FROM_OPTIONS = ("own_pv", "house")
CONF_BALANCE = "balance"                  # the batteries of the subsystems balance each other

# array subentry
SUBENTRY_ARRAY = "array"
CONF_NAME = "name"
CONF_POWER_SENSORS = "power_sensors"
CONF_TILT = "tilt"
CONF_AZIMUTH = "azimuth"
CONF_PEAK_POWER = "peak_power"
CONF_VALID_SINCE = "valid_since"
CONF_TEMP_COEFF = "temp_coeff"           # datasheet Pmax temperature coefficient in %/K (optional)
CONF_HEATING = "heating"                 # cell heating in K at 1000 W/m², depends on the mounting (optional)
# further orientations of one array (modules facing different ways, measured together), each a section
# with tilt, azimuth and its own peak power; the main fields above are then the first orientation
CONF_ORIENTATIONS = ("orientation_2", "orientation_3", "orientation_4")
# fixed power limit per power sensor (MPPT, micro-inverter): {entity_id: W}; not part of the geometry key
CONF_SENSOR_LIMITS = "sensor_limits"

# options (advanced): history archives used for learning
CONF_ARCHIVE_TEMPERATURE = "archive_temperature"
CONF_ARCHIVE_URL = "archive_url"
CONF_SATELLITE = "satellite"
CONF_SATELLITE_URL = "satellite_url"
CONF_SATELLITE_MODEL = "satellite_model"
CONF_API_KEY = "api_key"                 # of the temperature archive only
CONF_SATELLITE_API_KEY = "satellite_api_key"
CONF_WEATHER_MODELS = "weather_models"   # Open-Meteo models; several are averaged hour by hour
# day-ahead hindcast 12/2025-10/2026 (230 days): the mean of ICON and ECMWF IFS beat every single model,
# their errors run in opposite directions (ICON too low, IFS too high)
DEFAULT_WEATHER_MODELS = ("icon_seamless", "ecmwf_ifs")
WEATHER_MODEL_OPTIONS = ("icon_seamless", "ecmwf_ifs", "ecmwf_ifs025",
                         "ecmwf_aifs025_single", "meteoswiss_icon_ch2", "meteofrance_seamless", "gfs_seamless",
                         "knmi_seamless", "ukmo_seamless", "gem_seamless", "best_match")
# Open-Meteo ends these on 2026-11-30 (DWD's feed migration); ICON stays available as icon_seamless
DISCONTINUED_MODELS = {"icon_global": "icon_seamless", "icon_eu": "icon_seamless", "icon_d2": "icon_seamless",
                       "dwd_icon_global": "icon_seamless", "dwd_icon_eu": "icon_seamless", "dwd_icon_d2": "icon_seamless"}
# weather model comparison (hindcast.py): a year covers every season; a run asks Open-Meteo once per model
COMPARE_DAYS = 365
COMPARE_COOLDOWN = timedelta(days=7)      # after a successful run; a failed one may be repeated at once
COMPARE_PAUSE = 5.0                       # seconds between the models' requests, spreading them out
WEATHER_MAX_AGE = timedelta(hours=24)    # a stored forecast stands in this long when Open-Meteo cannot be reached
WEATHER_RETRY = (60, 180)                # seconds: a failed weather fetch is retried once within this range
ARCHIVE_RETRIES = 2                      # a learning run asks each archive this many times again after an outage
ARCHIVE_RETRY = (30, 60)                 # seconds: the pause before each of them
DEFAULT_ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
DEFAULT_SATELLITE_URL = "https://satellite-api.open-meteo.com/v1/archive"
DEFAULT_SATELLITE_MODEL = "satellite_radiation_seamless"

FORECAST_DAYS = 3                         # default horizon: today and the next two days
MAX_FORECAST_DAYS = 7                     # beyond a week a weather forecast says little about the yield
WEATHER_DAYS = 7                          # the weather entity shows a week, whatever the PV horizon
CONF_FORECAST_DAYS = "forecast_days"
UPDATE_MINUTES = (0, 30)                 # forecast refresh at these minutes of every hour, plus once at start
STALE_AFTER = timedelta(hours=6)         # sensors stay available this long after the last successful update
POWER_UNIT_FACTORS = {"W": 1.0, "kW": 1000.0, "MW": 1_000_000.0}
ENERGY_UNIT_FACTORS = {"Wh": 1.0, "kWh": 1000.0, "MWh": 1_000_000.0}
MINUTE_FACTORS = {"min": 1.0, "h": 60.0, "s": 1 / 60, "d": 1440.0}
LEARN_TIME = (1, 30)                     # local time of the nightly learning run
HISTORY_YEARS = 2                        # history window used for learning

STORAGE_VERSION = 1
# ensembles archived with tomorrow's forecast (archive.ensemble): ICON-EPS and ECMWF ENS, the runs of the default models
ENSEMBLE_MODELS = ("icon_seamless", "ecmwf_ifs025")
ENSEMBLE_INTERVAL = timedelta(hours=3)    # the ensembles are recomputed every 6 to 12 hours; no need to ask more often
ARCHIVE_DAYS = 400                       # day-ahead forecasts kept for evaluation: a year for seasonal checks
# what the band, the backtest and the accuracy page read of the archive: as many days as it kept before it grew
# to a year, so their results do not change until a seasonal evaluation decides how to use the older days
EVAL_DAYS = 120
ERROR_DAYS = 30                          # window of the forecast error sensor
MORNING_HOUR = 6                         # local hour at which today's forecast is fixed
ATTR_SCHEMA_VERSION = 1
# schema of the websocket payloads ("v" in every answer, see views.py); the frontend checks it and asks
# for a reload when a browser tab still runs the scripts of another version
WS_SCHEMA_VERSION = 11

SERVICE_EXCLUDE_PERIOD = "exclude_period"
SERVICE_RELEARN = "relearn"
