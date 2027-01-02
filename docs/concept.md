# Noxcast – Concept

Status: draft, October 2026.

## Goal

A PV generation forecast for Home Assistant that is **accurate, explainable and stable**.
Later, the same integration optionally adds a load forecast and surplus / grid-draw planning.

The name combines *Nox* (night) and *forecast*: the sun's energy of the day should carry the
household through the night.

## Core idea

The forecast is built from four independently learned parts:

| Part | Learned from | Changes |
|---|---|---|
| Geometry and efficiency per array | clear-sky hours | almost never (soiling, ageing) |
| Shading map (sun azimuth × sun elevation) | clear-sky hours, only where direct light is geometrically possible | rarely (tree, new building) |
| Direction factor (non-shade effects on beam) | clear-sky hours at unshaded positions | rarely |
| Reflected light (sunlit surroundings) | clear-sky hours where the module gets little beam | rarely |
| Sky view (share of the sky diffuse the array sees) | overcast hours with satellite irradiance | rarely |
| Weather forecast correction and uncertainty | all hours, forecast vs. actual | continuously |

Only the last part is "machine learning" in the narrow sense, and even there conditional
quantile tables or a small gradient-boosting model are sufficient. Geometry and shading are
statistics on top of physics (clear-sky model, plane-of-array irradiance, incidence angle losses).

### Calculation chain

The forecast is not "clear-sky output × cloud factor". Clouds change the *kind* of light, so
the weather enters first and every later step works on its result:

1. **Weather:** hourly irradiance, split into direct (beam) and diffuse.
2. **Geometry:** both parts projected onto the module plane (incidence-angle losses on beam).
   Sky diffuse follows Hay-Davies: on clear days a large part of the sky light comes from around
   the sun. This circumsolar share is treated like beam (incidence losses, shading); the rest is
   isotropic. A purely isotropic sky underestimated sun-facing planes on clear days, which a
   tilt fit compensated with about 8° too steep modules on both arrays.
3. **Shading:** learned transmission applied to the **beam part only** – on an overcast day a
   morning shadow costs almost nothing, on a clear day it costs everything.
4. **Sky view:** share of the isotropic sky diffuse not obstructed by surroundings, applied to
   the sky diffuse only (ground reflection unchanged).
   **Reflected light:** sunlit walls or roofs in front of the module add light in proportion to
   the direct normal irradiance, learned per sun position.
5. **Temperature:** loss from air temperature and irradiance, applied to the result.
6. **Efficiency:** one factor for everything else (inverter, cables, tolerance, soiling).

### Temperature

Module output drops with cell temperature, and cell temperature depends on air temperature,
irradiance (heating) and wind (cooling) – and on mounting/ventilation, which differs strongly
between e.g. a freely hanging balcony array and modules close to a roof:

    T_cell = T_air + heating · irradiance on the plane / 1000 W/m²
    temperature factor = 1 + a · (T_cell − 25 °C)

Only the coefficient a is learned: per 5 K cell-temperature bin the upper envelope (90th
percentile) of actual/expected is taken, and a line is fitted through the bins. With hourly data a
free regression of a, heating and wind is not identifiable (noise ~11 %), while the envelope gave
−0.23 to −0.28 %/K for a balcony array (datasheet −0.26 %/K). a starts at −0.35 %/K, is shrunk
towards it when few bins exist and rejected outside [−0.5, −0.2] %/K. Learning runs only on
satellite-confirmed clear hours: in a first installation, learning over all hours gave 0 and
−0.06 %/K, because cloudy summer hours and clear winter hours share temperature bins. Without the
satellite filter the typical value is used. An optional datasheet value per array replaces both
and is recommended: cell temperature rises with irradiance, so
learning over cell-temperature bins also picks up irradiance-dependent model errors (geometry,
diffuse model, low-light behaviour).

The heating is set per array (default 30 K, free behind). Typical values: balcony or rack
about 30 K, parallel on a tiled roof 45–55 K, integrated into the roof about 60 K (PVsyst uses
U = 29 / 20 / 15 W/m²K for free, semi-integrated and insulated mounting). On steady clear hours of
one installation the balcony fitted 30 K, while glass-glass full-black modules close to dark roof
tiles needed about 50 K: with 30 K the roof's output fell with irradiance and rose by about
1.2 % per m/s of wind, both signs of a hotter module, and the excess showed up as a direction
factor below 1 at near-normal incidence. Learning the heating automatically was tried and is not
robust: halves of the same data gave different values, and seasonal effects (air temperature,
haze) correlate with irradiance. Wind is not used. Air temperature comes from the weather forecast
(15 °C if missing); for learning from history it comes from the reanalysis archive.

### Optional: satellite irradiance for learning

Which past hours were really clear can be taken from satellite-derived irradiance instead of
being inferred statistically. Checked against one installation (Dec 2025 – Oct 2026, unshaded
hours only):

| Archive | Correlation with PV clearness | "clear" in archive but cloudy at the site | hourly error |
|---|---|---|---|
| ERA5 reanalysis (~25 km) | 0.69–0.78 | 4–5 % | 22–24 % |
| Satellite (EUMETSAT, ~5 km) | 0.90–0.94 | 0.4–1.3 % | 12–14 % |

Consequences:

- **Satellite irradiance is used as a pre-filter for clear hours.** Expectations are scaled to
  the measured clearness and the median is used for efficiency (over unshaded positions) and per
  shading cell: clouds are already removed, so a high percentile would only pick satellite errors
  (it gave 100 % system efficiency in a first test). Cells with too few clear hours for the
  median keep the 90th percentile over all hours, but only if they have at least a few clear
  hours at all: where the sun passes only a few weeks a year (noon at 25–30° elevation in
  February and November), those weeks may be all overcast, and the 90th percentile is then a
  cloud, not a shadow. On a balcony array, a single frosty clear day had made two such cells
  look shaded (0.58 / 0.39); cross-validated on its real data, without them the error on noon
  hours in February and October fell from 9.6 to 9.0 % per day, at +0.1 points per day overall
  (cells at a shadow edge with few clear hours now take their neighbours' value).
- **Unshaded means known as free** (`model.known_free`) for the efficiency median: the sun position lies in a
  learned cell (or the facade covers it). The forecast treats an unlearned position as free, but learning must
  not. A user's installation shaded by a fir and oaks showed the pattern this causes (not confirmed from its
  hours): an efficiency of about 54 %, a direction factor at its upper limit of 1.2 over the free cells (it is
  relative to the efficiency), and a geometry check that turned the plane away from the trees. On the reference
  installation (hold-out, daily energy error) the roof went from 9.6 to 9.3 % (bias −3.7 → −2.9 %), the balcony
  stayed at 5.6 %. Two stricter variants lost in the same backtest and were dropped: a margin of one cell around
  shaded cells for the efficiency (roof 10.1 %), and the same rule for the direction factor (balcony 5.8 %).
  The geometry check, a diagnostic only, uses the margin and needs at least 15 free hours on each side of the
  plane's direction, since an azimuth error only shows as one side against the other.
- **Regressions over many hours** (sky view, temperature loss) may use satellite irradiance
  directly, because hourly errors are random and average out.
- **Steady hours only** for efficiency, direction factor, reflection and the clear-hour median per
  shading cell, when the power sensors' hourly minimum and maximum are known (long-term
  statistics keep them): a sensor within ±15 % of its hourly mean. A 5 km satellite pixel
  called many hours clear while clouds passed over the installation; on one installation only
  a quarter to a third of the "clear" hours were steady. The others carried cloud-edge peaks cut at the
  inverter's 500 W input limit, restarts and dropouts, and they spread the direction factor to
  0.97–1.15 and pulled the efficiency median down by 2.5 % on the balcony. With steady hours the
  direction factor stayed within about ±5 % and the balcony's daily hindcast error dropped from
  5.8 % to 5.4 % (bias −2.2 % → +0.8 %); the roof stayed at 5.8 %. With fewer than 30
  steady clear hours (new installation, sensors without statistics) all clear hours are used.
- **Several sensors per array** (one per module or input) tell a cloud from a shadow: a cloud
  reaches all of them, a shadow edge often only one. An hour counts as steady when at least one
  sensor was steady, or when the sensors are far apart relative to their own peaks (below 60 %
  of each other: one part shaded). A steady test on the sum alone dropped exactly the hours with
  a shadow edge, so these cells kept the 90th percentile over all hours and stayed too bright: on
  a roof whose upper module lies in the shadow of a wall in the morning, the clear-hour forecast
  at sun azimuth 90–120° was 28 % too high and became 14 % too high; on the balcony the
  afternoon (azimuth 240–300°) improved from −9/−17 % to 0/−7 % bias. Daily errors hardly moved
  (balcony 5.4 → 5.5 %, roof 5.7 %): these hours carry little energy. Hours with the sun behind
  the plane are still too high on that roof (diffuse light from the bright side of the sky is
  blocked by the house behind the wall); the isotropic diffuse model cannot show that.
- **A single sensor per array** cannot tell a cloud from a shadow edge: both make the hour unsteady. Its edge
  cells then had too few steady clear hours and kept the 90th percentile over all hours. For such arrays the
  per-cell median therefore also takes unsteady hours, but only in cells with too few steady ones, only very clear
  hours (clearness of at least 0.9 instead of 0.8, `EDGE_KT`) and only from 20° sun elevation (`EDGE_MIN_EL`).
  Efficiency, direction factor, reflection and the fit within the hour stay on steady hours. A change (a tree cut, a
  new obstacle) needs six recent hours there instead of three (`EDGE_RECENT`): three may be clouds. In a simulation
  a new tree then showed as fast as before, a cut one slightly slower. Tested by adding up the two sensors of each array of the reference
  installation (hold-out, daily error): roof 11.0 → 8.7 % (95 % range of the change over weeks −3.4 to −1.3 points),
  its edge hours 91 → 28 %; balcony 6.1 → 6.0 % (−0.4 to +0.3); the winter months unchanged. Two other ways to split
  the days gave the same picture. That installation reported nothing below 12 W per module; without all hours in which
  a module fell below it, the roof goes from 11.4 to 9.8 %, the balcony from 5.8 to 6.2 %. The limits were chosen on the same installation; its
  shade comes from houses, trees are untested.
  Without the two limits (roof 9.3 %, balcony 6.2 %) the winter months got 0.2 to 0.4 points worse, and in a simulated
  year with broken clouds and no obstacle, December came out about 6 points too low: below 20° the sun's own rise and
  fall make nearly every hour unsteady, and broken cloud passes for clear. A simulated tree at low sun is learned from
  the 90th percentile already. Taking the unsteady hours into the fit as well made the balcony worse (6.9 %). With
  several sensors the gain was not certain, so they keep the comparison above. String voltage (#480) was considered as
  a further signal: it drops only when part of a string is bypassed, not when all of it is in shade, and on the
  reference installation's single modules it showed no dip at the edges looked at.
- **Shadow edges within the hour.** The per-cell estimate gives each hour to the cell of its
  mid-hour sun position; an edge crossed during the hour is smeared over about one and a half
  cells, and the forecast, which integrates over 10-minute sub-steps, smears it again. On steady
  clear hours the cells are therefore finally fitted so that the forecast integrated over the
  sub-steps meets the hourly means (bounded least squares, a weak pull towards the per-cell
  estimate, one reweighting against outliers). The sun path of a clock hour shifts across the
  edge from day to day, which places it within the hour – from the hourly history, no finer data
  needed. Only hours whose expected light is at least 70 % direct take part: with the sun nearly
  behind the plane, errors of the diffuse model would otherwise darken the cells (balcony
  afternoon bias went from 0 to −14 % without that limit). Result on the installation above:
  roof at sun azimuth 90–120° from +14 % to 0 % bias (error 23 → 15 %), held up when fitting on
  even and checking on odd days and vice versa; balcony daily error 5.5 → 5.4 %. A smoothing
  term between neighbouring cells was tried and dropped: it blurred a sharp synthetic wall edge
  and did not help on real data.
- **Temperature and wind** come from the reanalysis archive; spatial resolution is sufficient.
- The feature is **optional** (on by default). When the archive is unreachable, learning falls
  back to the percentile method and the diagnostics say so; the forecast never fails because of it.
- A diagnostic reports the ongoing agreement (correlation) between archive and installation,
  because satellite quality varies by region (mountains, coastal fog).

**Sources are configurable** under advanced options, with Open-Meteo as default: archive URL
for irradiance (`https://satellite-api.open-meteo.com/v1/archive`), irradiance model
(`satellite_radiation_seamless`), archive URL for temperature/wind
(`https://archive-api.open-meteo.com/v1/archive`) and an optional API key for each of the two archives. This allows
self-hosted Open-Meteo instances, commercial access and model changes without an update. A
different response format still needs a new source adapter; each source sits behind its own
small interface. URLs are validated with a test request when saved.

### Why shading only matters where direct light is possible

A shadow can only remove direct light that would otherwise reach the module. When the sun is
behind the module plane, physics already expects zero direct light and the shading is both
undetectable and irrelevant. The shading map is therefore learned and applied only where the
expected beam irradiance is significant.

### Shade and other effects are kept apart

A real obstacle has a shape: a building or the terrain shades low sun, an overhang high sun, and
the edge moves smoothly across the sky from day to day. Temperature, haze and model errors lower
values without such a shape. The shading map therefore follows physical rules after learning:

- Per azimuth the transmission rises with elevation to a free band and may fall again above it
  (overhang); dips in between are raised, a clear core (below 0.7) is never changed.
- Values from 0.9 count as free (dead band).
- Values between 0.7 and 0.9 are shade only within two cells of a core, in any direction: side
  walls give edges across azimuth.

What remains at unshaded positions on clear hours goes into a separate, coarse direction factor on
the beam part (20° × 15° bins, median, 0.8–1.2). It may exceed 1 and covers geometry and model
errors. Light reflected by the surroundings is learned apart from it (see below). Both are learned
against the measured irradiance, split into beam and diffuse exactly as in the forecast, so that
they correct the forecast's own chain and not a clear-sky estimate. The map shows shade only; the
direction factor is reported as a key figure.

Two modules of the same array that deliver equally at a sun position rule out partial shade
there; diverging modules confirm it. The roof analysis showed exactly that: the wall in the east
shades one module more than the other, while the reduced output at high south-west sun was equal
on both modules and is therefore no shade – it turned out to be module heat (see Temperature).
Using per-module sensors as shade evidence is a later step.

### Horizon line for cells without data

Low winter sun crosses positions that only a few clear days a year reach; many such cells stay
without a learned value and used to take their neighbours' mean, or count as free. In a town the
obstacle there is usually a row of houses, a forest edge or a hill. It is modelled as a straight
row (`facade` in the code), whose edge follows from geometry: with height H above the modules at a
distance d at right angles,
tan(edge) = H / d · cos(azimuth − row direction), the row being further away towards the sides.
Two numbers (row direction, H / d as an angle) and an azimuth range describe it.

- Fitted to clear hours (satellite clearness ≥ 0.8) with the learned efficiency, sky view,
  direction and reflection; only hours with the sun below 44° take part.
- The range grows from the row direction in 10° steps as long as the edge explains the hours of
  that azimuth at least as well as a free sky. Azimuths without such hours do not stop it: the row
  is drawn on into positions only winter reaches.
- Kept only if it removes 20 % of the error in its range against no shade, over at least 30°.
- The edge is soft over 8°: the sun's bright aureole still shines over a roof the sun itself is
  just behind, and roofs are not straight lines.
- Learned cells stay as they are; the edge only fills cells without a learned value (also as
  corners of the bilinear interpolation).

On the balcony (60° tilt, 135° azimuth) it found the row at 131°, 24.5° high, 50–220°; a map
gave 132° at right angles and a row from 69° to 210°. Learned on March to October and checked on
November to February, the hourly error went from 26.9 to 26.7 % and the bias from +4.5 to
+4.0 %; with only 23 clear winter hours the effect cannot be measured better. In the parity
cross-validation over the whole year it is neutral, as it should be where cells are learned. A
height per 10° section along the row (gables) and the edge in place of learned cells were tried
and dropped: a few hours per gable do not carry a height, and replacing learned cells lost at
noon in February and October.

### Sky view

Diffuse light reaches the module from the whole half-space in front of it, weighted by the cosine
of the angle to the module normal. Everything in that half-space that hides sky costs diffuse
light: houses opposite, an overhang or the floor above a balcony module, a neighbouring roof.
Hiding ground costs little, since the ground reflects only about a fifth of the light. The
shading map cannot see this, because it is learned from the beam part on clear hours.

The sky view is learned from overcast hours (satellite clearness below 0.4), which carry almost
only diffuse light: what the installation produced beyond beam and ground reflection, relative to
the sky diffuse a free plane would receive from the measured irradiance (limits 0.2–1). Clear
hours contain diffuse light too, so efficiency, shading map and direction factor are learned again
with the new value until it settles. Without satellite data the sky view stays 1.

On one installation the hindcast against satellite irradiance gave a sky view of 0.45 for a steep
balcony array (houses opposite up to about 27°, a floor above) and 0.69 for a roof array; a
geometric estimate for the balcony gave 46–55 %. The daily error fell from 20 % to 9 % on the
balcony and from 13 % to 7 % on the roof; overcast days had been overestimated by 65 % and 34 %.
Partly cloudy hours now come out 7–16 % low, clear balcony days about 4 % low: one isotropic
factor cannot fit every sky.

### Reflected light

Sunlit surfaces in front of the module, such as a bright wall or a glass roof, send light to it.
Unlike shade this light does not depend on how the sun meets the module but on how strongly the
sun lights the surface, so it is modelled as an addition proportional to the direct normal
irradiance, per coarse sun-position bin (same bins as the direction factor). On overcast days it
vanishes like a shadow does.

Where the module gets a lot of direct light itself, "a little more beam" and "light from a wall"
cannot be told apart in hourly data. The reflection is therefore learned only where the beam on the
plane is below 30 % of the direct normal irradiance (grazing sun or sun behind the plane), as the
median of what remains beyond beam and diffuse; never negative, at most 0.3. The direction factor is
learned after it on the rest. In a setup with a lot of reflected light (a white wall opposite, a
neighbour's glass front) this keeps the direction factor from running into its limit.

On one installation the steep balcony array showed 3.5–4.6 % of the direct normal irradiance from
south-west to west at low sun, where bright house walls opposite are lit while the module only gets
grazing light; the roof array showed none. Together with learning against the measured irradiance
the balcony's clear-day bias went from −4.5 % to −1.5 %.

### Several orientations in one array

An array is what is measured together: one or more power sensors whose sum is learned and
forecast, typically one MPPT input. Sometimes the modules on such an input face different ways,
for example 3 × 400 W at 30° tilt facing east, south and west in parallel, or vertical modules on
both sides of a railing. Only their combined power can be measured. An array may therefore have
up to three further orientations, each with tilt, azimuth and its own peak power; the main fields
are then the first orientation, and the array's peak power is the sum.

**Physics per plane.** Beam and diffuse are computed for each plane on its own and summed,
weighted by each plane's share of the peak power. Each plane is clipped at zero by itself: when
the sun is behind the west modules they get no beam, and they do not take any from the east
modules. The rest of the chain (shading, direction factor, reflection, temperature, efficiency)
works on that sum.

**Why not one equivalent plane.** Summing the module normals (weighted by peak power) gives one
plane with the same response as long as the sun is in front of every module: the projection of
the sun direction onto a sum of normals is the sum of the projections. For east + south + west at
30° the equivalent plane has 10.9° tilt facing south and a factor |Σn| / 3 = 0.882. From about
30° sun elevation it is exact, but at low sun one of the real planes is behind the sun and
contributes zero, not the negative share the vector sum subtracts. Real over equivalent (beam
only, pure projection):

| Sun elevation / azimuth | E + S + W, 30° | E + W, 30° |
|---|---|---|
| 10° / 90° | 1.76 | 2.14 |
| 10° / 135° | 1.25 | 1.66 |
| 20° / 90° | 1.20 | 1.29 |
| from 30° (sun in front of all planes) | 1.00 | 1.00 |

For east + west at 30° the equivalent plane is flat with a factor 0.87; for vertical east + west
modules the normals cancel and no equivalent plane exists at all. Incidence-angle losses make the
low-sun error larger still, since grazing light on the equivalent plane loses more than near-normal
light on the plane the sun faces. Entering only one of the real orientations is worse in another
way: the shading map would then learn the missing morning or afternoon light of the other modules
as "shade" (a transmission of about 0.5 in a simulation of east + south + west), and the direction factor and the
reflection would absorb the rest. Hiding a geometry error in learned parameters contradicts
"physics first", so the planes are modelled.

**Learning is unchanged.** Efficiency, sky view, temperature coefficient, shading map, direction
factor and reflection stay per array and keep their structure. They depend on the sun position,
and for a given sun position the split of beam between the planes is fixed (it depends only on
the incidence angles), so the summed response is a unique function of the sun position just as
for one plane. A shadow that reaches only the east modules is learned as the share of the array's
direct light it removes at that sun position, which is exactly what the forecast needs. The
reflection is learned where the summed beam on the modules is below 30 % of the direct normal
irradiance, as before. The shading map is drawn as behind the modules only where the sun is behind
every plane, and each plane's normal is marked on it.

**Temperature per plane.** Each module heats with its own irradiance. Since the temperature
factor is linear in the irradiance, Σ share · f(POA_i) · POA_i equals f(POA) · POA of the weighted
mean irradiance when the heating is scaled by Σ share · POA_i² / POA² (at least 1). The planes'
irradiance for this ratio comes from the model without shade, direction factor and reflection,
which are learned per array, not per plane. One common cell temperature from the mean irradiance
would overestimate a clear day by 1–2.6 % (hourly up to about 4 %) for east + south + west,
east + west and vertical east + west at 50° N, with a time-of-day pattern the efficiency cannot absorb.

**Geometry check.** The panel's tilt / azimuth search fits one best plane. For an array with
several orientations it is skipped: one plane does not describe it, and shifting one of its planes
would mostly fit learned shade or direction factor. The panel lists the configured planes instead.
For one plane the fit minimises the spread (interquartile range over median) of measured to modelled power on a
coarse and a fine grid; the confidence comes from how much the spread drops and from the number of hours, so a
flat array, where the azimuth barely matters, gets no hint. The panel shows it as the hint of a deviation (none,
weak, clear), not as a confidence: none means the measurements give no reason to change the configured geometry.
It is never applied automatically, since the shading
map depends on the geometry.

**Compatibility.** An array without further orientations is computed exactly as before (bit for
bit), and its learned state and geometry key stay valid. Adding, changing or removing an
orientation changes the geometry key and starts relearning.

## Requirements

- **Primary measurement required:** power per array, preferably DC per MPPT. A system whose input or
  inverter clips systematically (e.g. 800 W micro-inverter on 2 kWp) needs its limit configured per sensor, so
  the forecast is capped and learning counts hours at the limit as lower bounds (see Data filters); efficiency
  and shade at high sun are only partly identifiable there, since the modules never show what they could
  deliver. A flat maximum in the measurements is suggested as a limit (`plateau.py`), it acts once confirmed.
- **Open-Meteo as the only weather source** (GHI / DNI / DHI, free for non-commercial use, no key).
  Global irradiance is split into direct and diffuse (e.g. Erbs) if only GHI is available.
  - Several models are averaged hour by hour (GHI, DNI and DHI alike, so the mean stays
    consistent); default ICON (`icon_seamless`) + ECMWF IFS (`ecmwf_ifs`), changeable under
    advanced options. A day-ahead hindcast over 230 days (12/2025–10/2026, one installation,
    learned model, previous-runs API) gave 10.0 % daily error for that mean against 11.7 % (IFS,
    bias +5 %) and 12.6 % (ICON / Open-Meteo default, bias −7 %): the two err in opposite
    directions. Only the mean was significantly better (bootstrap); single models were not.
  - Weather entities were dropped as a source: the common ones (met.no, the Open-Meteo
    integration) carry no irradiance, and DWD MOSMIX irradiance was clearly worse in the archive
    (31–36 % against 16–17 % daily error over the same days).
  - The last answer is stored; when Open-Meteo cannot be reached it stands in for up to 24 h,
    also across a restart.
  - **Own weather entity** from the same averaged values, for a week regardless of the PV horizon,
    so dashboard weather and expected yield agree; the cards use it by default. The condition is
    derived from the averaged numbers rather than a weather code, which cannot be averaged:
    precipitation ≥ 0.1 mm/h is rain (≥ 4 mm pouring; snow at ≤ 0 °C, sleet up to 2 °C), otherwise
    cloud cover < 20 % sunny / clear night, < 70 % partly cloudy, else cloudy; wind ≥ 10.8 m/s
    windy. Only thunderstorms (any model) and fog (first model) come from the weather code. A day
    is judged on its daylight hours, rain on its sum (≥ 1 mm).
- **No local weather sensors** (temperature, humidity, lux, wind). A 2 K deviation is ~0.7 %
  power, while badly placed sensors cause much larger errors. Fog probability comes from the
  weather service; current conditions are visible in the PV output itself. Revisit only if
  backtesting shows a measurable need.

## User groups

1. **With history.** Import Home Assistant long-term statistics (hourly means; 5-minute data
   is kept only ~10 days). The date since which the current configuration exists is required.
   Noxcast proposes it automatically via change-point detection (jump in time of daily peak or
   in the ratio to clear-sky expectation); the user confirms. This also catches relocations
   with the same sensor.
2. **Without history.** Start from user-supplied tilt, azimuth and peak power without shading.
   Geometry settles after a few clear days; the shading map fills over a year, because each
   sun position occurs only twice a year. Coverage is shown as a diagnostic sensor.

## Learning and adaptation

- **Learning run:** nightly, incremental, seconds of CPU.
- **Forecast:** on every new weather dataset (hourly), milliseconds.
- **Intraday correction:** hourly or every 15 minutes; the deviation of the last hours
  (actual vs. forecast) corrects the rest of the day with decaying weight.
- **Ageing:** per shading-map cell, the most recent clear observations dominate (half-life
  around one year) to follow slow changes such as a growing tree.
- **Change detection:** if several new clear observations in a cell deviate consistently,
  the cell is replaced rather than averaged (a felled tree disappears within days).
- **Efficiency drift** raises a hint (soiling / degradation) instead of being absorbed silently.

## Installation model

The installation is entered as household -> system -> subsystem (`systems.py`, decisions on #250). A system is
everything that delivers through one output to the house or to its parent: its PV arrays, at most one battery, its
regulation. A system holds either arrays and a battery, or subsystems, never both; two levels at most. Every array
belongs to a system. The common installations (micro-inverter, string inverter, compact device or hybrid inverter
with battery, battery at the house grid, coupled devices such as EcoFlow Stream) are templates of the one block,
not types of their own. Independent devices are systems of their own, side by side.

- Cascade: a subsystem's limit and its system's both hold, the tighter wins, and all subsystems together never
  deliver more than their system. Behaviour (regulation with its fixed power, the deviation from the feed-in rule)
  is set on the system only: subsystems are devices one control coordinates and follow it. A device that does not
  follow that control is a system of its own. Device properties stay on the subsystem (its output limit, phase,
  battery and where that charges from).
- A system's output limit holds for all its subsystems together, whatever phase they feed into (a balcony system
  that keeps the feed-in point at 800 W), or, set per phase, for each phase on its own: the subsystems on one phase
  share it (EcoFlow Stream in three-phase mode), every phase may reach it (`systems.limit_groups`). A three-phase
  subsystem feeds the three phases evenly, as three-phase inverters do: a third of its output counts in the limit
  of every phase (`systems.THREE_PHASE_SHARE`, the shares of `installation.Cap` and `Outlet`), so a phase holds
  its single-phase subsystems plus a third of each three-phase one, and three-phase subsystems alone share three
  times the limit. The battery forecast keeps one shared limit per battery: the single-phase subsystems of a phase
  share the limit, the three-phase ones three times it; each bound holds whatever the other side delivers
  (simplified where a phase holds both and a battery). A subsystem without a phase takes an unknown part of every
  phase; it belongs to no phase group, so a phase's limit stays an upper bound of its other subsystems, only an
  hour in which the other took a part shows no cut (simplified).
- An outer rule holds inside unless a deviation is set: the household's feed-in rule (free, at most W, at most a
  share of the PV peak power, zero export) is a requirement, not a fact; each system follows it, or names its
  own deviation ("feeds the rest in anyway", "never feeds in"). A deviation is optional and only set where it
  exists.
- Chain of ceilings, the rule all later computation steps follow. Power passes several links on its way from the
  modules to the public grid: module -> input (MPPT, micro-inverter), input -> the output of its subsystem and
  system, system -> house, house -> grid. Each link may hold a ceiling. What sits in front of a ceiling and takes
  power buffers it: a battery that can still charge, and at the house the house load. A battery that is full or
  charges at its maximum takes no more, and its buffer falls away. Learning aims at exactly one kind of hour: the
  modules could have given more than was measured, because a ceiling further towards the grid was reached and no
  buffer in front of it took the rest. Such an hour is left out, or counts as a lower bound where the measured value
  is still true as "at least" (a fixed limit, a battery at its maximum, an output limit reached); every other hour
  counts as measured. A buffer counts only for the ceilings behind it: a battery does not raise the input limit
  in front of it, and a battery outside the system takes only what reaches it. In detail: PV of a system <= its
  output + the charge power
  of its own battery (0 when full); the output <= the output limit, and with zero export or load following also <=
  the house load + what coordinated batteries take; the household's feed-in <= its feed-in limit. A battery at the
  house grid raises another system's ceiling only when both coordinate (same coupled system); otherwise it only
  charges from what is fed in anyway. Only "output limit + largest charge power" of a system that delivers
  everything is a fixed cap; everything below it is a state, decided by the battery simulation for the forecast
  and by measurement in learning (an hour is left out when no battery that could take more still takes, and the
  output is at its current ceiling). The input limit, the first link, is a fixed limit (Data filters, Fixed
  limits). Where the measurement that judges a link is missing for an hour (a gap in the grid sensor's statistics,
  hours before it was recorded), the hour counts as at the ceiling, the safe side. Without the sensor at all, a
  full battery's hours stay out; the hours a system without a battery may have held back for a low load or at the
  feed-in limit are not recognised (the Installation tab says "not yet"), and a repair asks for the grid sensor
  (`issues.held_systems`): such a device regulates by a meter at the grid connection, so the value exists and only
  its entity is missing. Leaving all their hours out instead would stop their learning.
- Grid charging is not entered: forecasts start from the measured state of charge and learning uses measurements;
  only future grid charging would change a forecast, and its timing is decided by an automation or the firmware.
- Order of work: the complete input comes first with one migration (config entry 1.5) and the panel tab
  *Installation*; computation follows setting by setting, each step proven in the backtest. Until a setting counts
  exactly, it errs on the safe side (learning leaves out more, the forecast caps only with fixed limits), and the
  tab shows per setting "exact", "simplified" or "not yet" (`systems.effects`). What the migration cannot derive is
  asked through a repair; until answered it computes as before.

## Several sites

One config entry per site (`sites.py`, December 2026), each with its own location, household, systems, store and learned
state. The alternative, a location per system within one entry, was rejected: house load, grid and feed-in limit belong
to one household, so the surplus of one site would be set against the load of another.

- The first entry is the Home Assistant location and stores no site, as before; a fixed unique ID keeps it single. Only
  adding Noxcast once more asks for a site (`latitude`, `longitude`, `elevation`, `site_name` in the entry's data). Its
  name is part of its device names, so the entity IDs of two sites do not collide; those of the first stay.
- A single site shows nothing of this: no field in the setup, no choice in the panel or the card editors, no name in the
  repairs. The one trace is a collapsed section in the two services, which Home Assistant cannot hide by condition.
- The websocket commands take an optional `site` (entry ID). Without one they answer for the first site; a site that is
  gone, disabled or not loaded gives an empty answer, never another site's numbers. Only once the entry of the Home
  Assistant location is removed does the oldest further site answer without a name, and the cards then say which it is.
  Adding Noxcast again brings the Home Assistant location back with its entity IDs. `noxcast/sites` lists the sites.
- Issue IDs of a further site end with `@<entry id>`, so equal problems do not replace each other.
- Learned state belongs to the location to two decimals (about a kilometre): moving the pin further relearns and drops
  the forecast archive with what was computed from it.
- One learning run at a time across sites (`LEARNING_TURN`), since all start at the same time of night and each holds
  years of hours in memory.
- Limit: days and hours follow the Home Assistant time zone at every site. No totals across sites.

## System swap

Status: built (#356–#366), in use since the maintainer's own device switch in December 2026.

The modules stay, the device they feed changes (a new inverter, compact device or battery system), and the old
device's integration is deleted with its entities. Learning is recomputed every night from Home Assistant's
long-term statistics, so the learned state lives only as long as the old power sensors stay readable, and the
filters need the old battery, grid and output sensors to sort those hours (`installation.battery_hours`,
`installation.held_hours`, `installation.output_hours`). A swap must therefore keep the old hours readable without
the old statistics, and it must keep apart what belongs to the modules and what belongs to the device:

- Modules (carried over): shading map, direction factor, sky view, reflection, facade, temperature coefficient.
  This holds while the modules keep their wiring: a change from string MPPT to micro-inverters, or fewer MPPTs,
  changes how partial shade costs, and the old map then fits less (open, below).
- Device (learned anew): efficiency (inverter and MPPT losses, the meter of the power sensor), power limits,
  curtailment by the battery and the output limit, battery learning. Mixing old and new hours would bend the
  efficiency for as long as the old hours are in the learning window (two years, `HISTORY_YEARS`).
- House (unchanged by a swap, but often measured by the device): house load and grid. When they come from the old
  device's integration, the load history is lost the same way; the frozen store holds the grid hours the filters
  need, the load relearns (below).

### Freezing the old hours

A swap is an action on a system (*Installation* tab). It needs the old statistics, not the old entities:
statistics are read by statistic ID (`sources.async_hourly_statistics`, the unit from their metadata), and Home
Assistant keeps them after the entities are deleted until someone removes them under *Statistics*. So the swap
works before and after the old integration is deleted, as long as that has not happened; the tab says so.

The user names the new sensors (power per array, battery, output) and the swap time. The default is the first
hour of the new power sensors' statistics, not "now": a device replaced days before the action would otherwise
freeze its days without output as old-device hours and leave out the new device's first days. Noxcast then writes,
per array of that system, its history up to the swap time into a store of its own (`noxcast.<entry>.frozen`):

- per old power sensor the hourly mean, minimum and maximum of every hour with the sun above the horizon (sky
  view, facade and the hours with the sun behind the plane need them), in W, as lists per day like `fine.py`;
- per hour the classification the battery, grid and output filters gave it with the installation as it was:
  full, charge, held, unsure, output, as the hour sets of `PvHistory`;
- the old sensor IDs and their fixed limits. The lower bounds at a fixed limit (`learning.floor_hours`) are not
  frozen: they are a model decision and are recomputed from the frozen means and maxima.

The swap day itself is left out (part of it on each device). Size: about 4,400 daylight hours a year, three values
per sensor in day lists; two years and four sensors come to about 1 MB, within the storage budget. Days older than
the learning window are pruned, like the live history; several swaps of one array therefore add up to at most the
window.

Why frozen hours, not something else:

- Pointing at the orphaned statistics of the old sensor: one click on "fix" under *Statistics* deletes the only
  copy, and an entity selector cannot offer a deleted entity. Too fragile.
- Giving the new sensor the old entity ID: the statistics run on without a seam, and nothing can tell the old
  device's hours from the new one's; the efficiency would drift for two years.
- Freezing the learned state as a prior: needs no raw data, but the prior never learns again, and learned state is
  only a cache of the history (Architecture).
- Frozen hours keep the raw power, so later changes to the PV model and the fixed-limit bounds still learn from
  them. What they cannot follow is a later change to the battery, grid and output filters: those need sensors that
  are gone, so their result is frozen. That is the price of deleting the old integration.

### Learning across a swap

An array's history becomes segments: the frozen ones, then the live statistics of the current sensors from the
last swap on. `PvHistory` is built from both; the battery, grid and output hour sets of a frozen segment are
taken as stored, the fixed-limit bounds are computed per segment with that segment's limits.

- Two kinds of swap per array, chosen in the swap with a default: a new device converts the array's power (a new
  inverter, compact device or micro-inverter; the default when the array's power sensors change), or only the
  storage or the meters around it change (a battery swap; the default when the power sensors stay). Only the first
  starts a new efficiency segment; the second freezes the hour classifications and nothing else, its ratio is 1.
  Power is frozen for every sensor of the array before the swap, also one that stays: its statistics may be deleted
  later, and then the frozen copy is the only one. The frozen copy holds before the swap, the live statistics after.
- The scale between segments: the shading map is a transmission relative to the efficiency, so a new inverter 3 %
  better would otherwise show up as 3 % less shade on every cell learned from old hours. Each older efficiency
  segment's samples, lower bounds included, are scaled by its ratio to the newest segment, and learning then runs
  on the joined samples as on one device: the efficiency it finds is the newest device's, and an older segment's
  is that divided by its ratio. There is no efficiency learned per segment on its own and no second threshold.
- The ratio of a segment is the median efficiency of the newest segment's hours over that of the segment's hours,
  each over measured clear hours in cells both cover as known free, so that a swap in November does not put the
  low-sun error of the model into the ratio. Until each side has `MIN_UNSHADED_HOURS` such hours the ratio is 1:
  the joined efficiency then holds, which in the first days is the previous device's, since nearly all hours are
  its. The panel says whether the ratio is learned or still 1. Several swaps give each older segment its own ratio
  to the newest, not a chain.
- Order inside a run (`learning.learn_array`, `learning.learn_ratios`): learn as today on the joined samples,
  compute the ratios with that map, and when one is not 1 learn again on the samples scaled by them and measure the
  ratio once more, until it settles within 0.2 % (`RATIO_ROUNDS`, at most four rounds). The first map still holds
  the step where an hour's sun path crosses cells that only one device saw, which biased a 5 % step to 3.8 % in the
  synthetic swap (`prototype/backtest.py --swap`); the second round brings it to 5.0 %. An array without a device
  swap learns once as before. The ratio is the median over the shared cells of the per-cell ratio of medians, weighted by
  the fewer side, so that a different mix of sun positions on the two devices does not enter it, and is held within
  0.75 to 1.33 (a unit or configuration error, not an inverter). The temperature coefficient is a module property and is learned on all hours. Limits: each segment's fixed-limit
  bounds come from its own limits; the strong hours and the typical-efficiency fallback (`limit_w`) use the
  newest segment's.
- Everything that compares a past hour with the model uses the efficiency of the hour's segment: the hour table and
  day view (`databasis`), the hindcast, hold-out and backtest, the accuracy archive. Learning scales the measured
  value; the views scale the model instead, so they keep showing what was really measured.
- Ageing, change detection and the rest of learning work on the joined samples unchanged: a swap does not reset
  the shading map.
- The panel's efficiency by month (`efficiency_months`) and the season check (`arraycheck`, `SEASON_SWING`) see the
  scaled samples, all on the newest device's scale, so the device step does not read as a seasonal swing.
- The 5-minute archive is keyed by sensor: its nightly prune keeps the sensors of frozen segments, and the fine
  learning sums each day over the sensors of the segment that day belongs to. Both are changes to `fine.prune` and
  `learning.learn_array`. The archive keeps three years, the frozen hours two; older fine days of a gone sensor are
  pruned with the frozen store.
- The forecast archive is keyed by array and runs on; the accuracy view marks the swap day.

- House load and grid from the old device's integration are switched to the new sensors like any setting, not
  frozen: the load profiles learn from `PROFILE_DAYS` (six weeks) and are back within that time, regulated
  consumers within a year; until then they learn from the fewer days there are. The grid hours the PV filters
  need are in the frozen classification.

### What the user sees

- Installation tab: the swap per system, with its date, the old sensors and whether their statistics are still
  there.
- Data basis / panel: segment boundary in the day and month views, "efficiency since the swap: N hours (until
  enough: ratio 1, the joined value 0.91 holds)", the efficiency of each segment and the ratio, so the device's
  effect is a visible number.
- Undo: removing the swap restores the live old sensors while their statistics exist; after that, the frozen store
  is the only copy and is deleted only with the array.

### Compatibility and proof

- The segments (swap time, the sensors and limits before, the kind of swap) are kept with their hours in the new
  store (`swap.py`, its own version), not in the config entry: one place, no config entry migration;
  the learned array gains the ratios per segment, an optional key that older stored data simply lacks (no new
  `LEARNED_VERSION`). Nothing existing is renamed.
- Backtest before it is merged: on the maintainer's history, a synthetic swap (freeze at a date, scale the later
  power by 0.95, and without fixed limits by 1.05, so that the limit bounds stay comparable) must give the shading
  map and hold-out error of the run without a swap within its noise, and the scaled efficiency for the new segment.
  Swap dates in winter and summer, for the seasonal bias of the ratio.
- The real swap of the maintainer's two systems runs as a pre-release through at least one nightly learning run.

Open: an array that moves to another system in the swap (a different topology); a change of wiring (string MPPT
to micro-inverters, a different number of sensors), after which the old shading map fits less and the old
segment might better count only for sky view, reflection and facade.

## Data filters

- Curtailment by a state (`curtailment.py`, `installation.py`): an hour in which the highest state of charge of a
  battery that can curtail the array reaches "full", and the output then met the next ceiling, is left out of
  learning and flagged `curtailed` in the archive (`systems.after_full`, `Installation.full_at_ceiling`). With free
  feed-in, full power and no output limit the rest goes out and the hour is exact. Under zero export (also "never
  feeds in", and following the load unless the system feeds the rest in anyway: nothing else says it passes the rest
  on once full)
  and a feed-in limit, the household's lowest grid import tells it (as the held hours below; an hour without a grid
  value counts); an output limit with a battery below it is measured by `output_hours` and makes the hour a lower
  bound. Where that cannot be measured (no grid sensor, a battery below the limit without power sensor) every full
  hour stays out, and so does a single full hour in which that power sensor has no value. Until 0.10 every full hour was left out, also those that fed in freely. "Full" is a margin per battery below its upper limit, 3 points by default since 0.7.0 (5 before): on the maintainer's data
  (hold-out, 2026-11-13 export) a level of 95–96 % was best, from 97 % hours with curtailed PV slipped into
  learning (Roof hour error 12.2 % at 95 %, 12.9 % at 97 %, 14.0 % at 98 %), since a battery charges slower near
  the top. Until 0.6.0 the household set one level for all batteries. An upper limit from an entity changes
  (an automation that holds the battery at 80 % in summer); each past hour is judged by the limit that held then.
  The recorder keeps an entity's states for days only and a number entity has no long-term statistics, so Noxcast
  records each change itself (`installation.log_limit`, store `noxcast.<entry>.charge_limits`), starting from the
  states the recorder still holds; an hour before the oldest known value goes by that value. In an hour in which
  the limit changed the lower one holds (`Store.full_at`). The maximum is robust against saw-tooth charging when MPPTs throttle in steps; a constant state of
  charge alone is not used, since it can also mean PV exactly covers the load. Hours in which such a battery
  charges at its maximum power (a 5-minute mean from 95 % of it where the 5-minute archive holds the battery's power
  sensor, else an hourly mean from 85 %; between 70 and 85 % the hour is left out; never a period's maximum, which a
  spike of a second lifts), in which a system following the load without a battery may have held PV back
  (the household imported less than 100 W), and in which the household's export reached its feed-in limit count
  as lower bounds instead. So do the hours in which an output limit with a battery below it was reached: the PV
  of the system's arrays less what its batteries charged (a discharge counts as nothing) came to 95 % of the limit,
  by the 5-minute means where an hour has all of them, else by the PV's hourly maximum less the charge's hourly mean, which
  overestimates the output (the safe side). This needs the power sensor of every battery below the limit
  (`installation.Outlet`).
- Fixed limits (`installation.py`, `curtailment.py`): a configured limit per power sensor (MPPT input,
  micro-inverter). An hour whose maximum reaches 95 % of it is at the limit (`limited` in the archive; the band
  skips it, the forecast error does not, since forecast and measurement are both capped). For learning
  (`learning.floor_hours`) a peak of a minute is not enough, the light at a cloud edge passes the limit for that
  long and the limit cuts little. An hour stays as measured when its
  mean stayed below 80 % of the limit (an hour near it was spent at it) and reached 90 % of free modules
  (geometry, default efficiency, no learned shade) under the satellite sky: what the limit cut would be missing
  from the mean. Below that, a cut and shade look alike and the hour stays a lower bound, which is true either
  way. The learned model is no reference here, its shade would confirm itself. On the maintainer's history (500 W
  per input, the backtest's config with limits) the lower bounds fell from 101 to 39 hours (balcony) and from 252 to
  138 (roof); hold-out hour error / bias roof 12.7 % / -2.9 % -> 12.2 % / -1.6 %, balcony 12.7 % / +0.3 % ->
  12.7 % / +0.5 %. The 5-minute means are no better judge: passing clouds cut within each 5 minutes without
  bringing their mean to the limit, and gaps hide the periods at it. The default efficiency, not the learned one,
  stands for free modules: the learned one comes from these hours and would confirm itself. Otherwise it is a
  lower bound ("at least this much", `floors` in `model.learn`). Dropping it would select hours on their
  measured value: with a strong limit only clouded and shaded "clear" hours stay (E1, #248: efficiency -4 to
  -90 points, hold-out worse in 3 of 4 cases); keeping it as measured bends efficiency and midday shade low
  (-3 to -15 points). Every statistic of the learning is either a quantile or a fit, and each treats a bound
  in its own way:
  - Quantiles are Kaplan-Meier quantiles (`censored_quantile`): a bound stays in the weight still to be
    distributed until its value is passed, then passes its weight to the measured values above it. Without
    bounds this is the plain weighted quantile, bit for bit. When more than 1 - q of the weight is known only
    as "at least", the quantile is hidden: a shading cell then holds the physics default 1 (no shade) and is
    listed in `limit_cells` ("at the power limit" on the map), a temperature bin and a bin of the direction
    factor or reflection are left out (default 1 / 0), a month or sun sector of the panel's efficiency is not
    shown. The efficiency median, when hidden, takes the typical 0.9 unless the median with the bounds taken
    as measured is higher; `efficiency_source` is then "typical" (panel, image, a warning in the log), as when
    the median of the few measured hours falls outside 0.5-1.2. A cell at the limit does not count as known free for the efficiency, since nearly
    all its hours are bounds.
  - The shading fit needs exact hours: a bound is met by any bright cell on the hour's sun path, so the
    measured hours, those below the limit, would alone decide the others and darken them. Cells such hours
    cross keep their per-cell estimate, and measured hours that cross one of them leave the fit (with them the
    fit would put the shade into the neighbours of a held cell). The facade search counts a bound as an error only where the forecast stays below it; sky view and
    the satellite agreement leave bounds out (overcast hours hardly ever reach a limit).
  - Strong hours for the efficiency start at 40 % of the lower of the expected maximum and the array's limit,
    so that hours below the limit remain (this holds for a configured limit even before it was ever reached;
    without a limit the learning is the same as before, bit for bit). The limits are part of the geometry key,
    so setting one relearns the array at once. These are low-sun, morning and evening hours, where the model's
    errors are largest: E1 rerun (limits at 50 % / 70 % of the P99): efficiency +4.4 / +0.1 points (Balcony),
    -4.2 / +5.1 (Roof) against -15 / -3 and -14 / -4 for keeping the bounds as measured; with only a few
    measured clear hours a median outside 0.5-1.2 is not taken (typical value instead). Hold-out error against
    the clipped truth with the forecast cap lower in all four cases (13.4 / 12.1 / 11.8 / 11.2 % against
    14.1 / 12.1 / 13.4 / 12.1 %; with the sub-step cap 13.2 / 12.0 / 11.9 / 11.2 % against 15.6 / 12.9 / 14.7 /
    12.9 %). Of the cells that keeping the bounds darkened by more than 0.03, all but two (Roof 70 %) are within
    0.03 or at the limit. Not identifiable, and said here rather than hidden: the efficiency at high sun with a
    strong limit, the direction factor in bins that are mostly at the limit (they keep 1), and shade that never
    pushes the power below the limit (it costs only on hazy days).
- Days without output (`model.dead_days`): a solar day (solar midnight to solar midnight, no time zone needed) on
  which an array delivered at most 2 % of its clear-sky energy is left out, from its first production on. The clear
  sky is pure physics (default efficiency, no learned shade), so a model that already took such days for shade
  cannot hide them. It catches an inverter that was off, modules fully under snow and days too dark for the
  inverter to start; the last say nothing either. On the exported history (one installation, 337 days) 11 days
  fell below it: six with 0 kWh under a sky the reanalysis put at 24-81 % of clear (outages, one full snow cover),
  the rest days with a reanalysis sky of 4-13 %. The darkest day with a bright sky and deep winter shade gave
  3.7 %. Learning and the backtest leave the same days out; the panel lists them (*Does the configuration fit?*).
  A synthetic outage of 22 sunny days (July, September) bent the sky view by -0.03 / -0.06 and 16 roof cells by
  more than 0.03 without the filter; with it, the learned model equals the one with the days excluded by hand.
  Not caught: an outage of part of a day, or of one of several modules on a shared sensor.
- Snow (`model.snow_hours`): a window opens with the first hour of snow on a solar day with at least 1 cm of
  snowfall at the site (reanalysis archive, fetched with the temperature) and closes with the first of: an hour
  in which the array gives half of what free modules give under the measured sky (satellite clearness at least
  0.5; without satellite, under the clear sky), 24 degree hours above 0 °C after the last snow, 7 days after the
  last snow. The hours in it are left out. Real shade can only delay the end, never hide the snow; a longer full
  cover is a day without output. These thresholds are physical assumptions, not fitted: the installation behind
  the defaults hardly sees snow. They are to be checked on installations with winters (the panel lists the snow
  days per array). The correction of today's forecast is unchanged: it works per array on its own clearness, so a
  covered array lowers only its own coming hours, which is what it will deliver.
  Snowfall in an hour above 3 °C air temperature counts as none: there it falls as rain or slush, and the
  reanalysis books the precipitation of a shower as snow at 7-8 °C (on the maintainer's history a false window
  after such a shower took the next morning's hours). In the backtest the balcony array got 19 hours back, the
  errors stayed within ±0.02 points.
  Snow in the forecast (`model.snow_cover`) follows the model of Marion et al. (2013, Solar Energy 97), as in
  pvlib (`snow.coverage_nrel`), NREL's SAM and Solcast: snow covers the modules fully, and in every hour in which
  the air is warmer than the light on the module divided by -80 W/(m²·°C) (at 0 °C always, at -5 °C from
  400 W/m²) a share of the slant height slides off, the slide coefficient times sin(tilt); the array delivers the
  uncovered share. Marion has no melting, so 24 degree hours above 0 °C after the last snow melt what is left, the
  thaw rule of the snow windows (a flat module, which nothing slides off, would else stay covered through any
  thaw). The light on the module is the forecast itself (its power over the peak power, in W/m²), so
  shade that keeps the light off keeps the snow on too. Marion's start, 1 cm of snow in one hour, hardly ever
  fires where snow falls slowly (on the north roof below: never in a whole winter), so a solar day of at least
  1 cm at up to 3 °C covers the modules from each such hour, the rule of the snow windows above. Where the
  weather source gives a snow depth below 1 cm (Open-Meteo `snow_depth`), nothing lies: forecast snow that does
  not stay covers nothing, the risk of a too low forecast where snow is rare. The cover shows as the step *snow*.
  The slide coefficient is the array's own once learned (`model.learn_snow`), else Marion's 0.197 for glass
  modules. Per window the array itself ended (an hour of free modules, not the 7 days; a thaw-ended window when
  the first bright hour within 24 hours after it, before new snow, shows free modules) with satellite values in
  all its covered hours, the coefficient that brings the cover from full to the 0.5 at which the window sees the
  array free in the hours of sliding weather after the last snow up to and including that hour (snow_cover lets
  an hour slide before its share counts), with the light on the module
  from the learned model under the satellite's sky, within 0.02-0.4; after two such snowfalls their median
  weighted by what the learned model gives in each window is the array's `snow`. Snowfalls differ: on the north roof
  below a wet snowfall at up to 5 °C slid off within three hours (0.4), a week of snow under frost held until a
  night of thaw (0.04); the plain median of the two, 0.22, would forecast that week worse than Marion's value, the
  weighted one takes the week, which held back 38 kWh against well under 1. Since the free hour is the first bright one, snow may have slid off earlier: the learned
  coefficient errs to the slow side. A coefficient is one number per array in fixed bounds, so two snowfalls give a
  usable value, where the earlier learning of covered hours and share needed the reference of free modules in a
  single transitional hour (#435). The sliding threshold is not learned: with a handful of snowfalls it cannot be
  told apart from the coefficient, both move the same end.
  Replayed on a user's north roof (35°, 12/2025-12/2026, archive temperature and snowfall at city level), the day
  sums under snow missed by 38 kWh as free modules, by 7 kWh with Marion's coefficient and by 2-3 kWh with
  0.03-0.05: a week of snow under steady frost stayed on the roof, where Marion's coefficient let it slide on the
  bright days. A mild wet snowfall slid off faster than the model.
  The forecast sees snow back over the weather source's past seven days (`sources.SNOW_LEAD_DAYS`): with a slow
  slide under frost a cover lasts days. The panel shows the learned coefficient, the diagnostics each snowfall's
  (`each`). In the day view's deviation the model on measured weather carries the forecast's cover, so a cover
  that came as forecast is no weather part; snow that was forecast but did not fall shows as *model* there.
- Outages of a sensor: hours without statistics (a sensor unavailable the whole hour, or one of the array's
  sensors missing) are left out. A sensor unavailable for part of an hour still enters with the recorder's mean.
- Unsteady hours: hourly minimum or maximum of every power sensor of an array more than 15 % from
  its mean (passing clouds, peaks cut at the inverter limit, restarts, telemetry dropouts) are
  left out of efficiency, direction factor, reflection and the clear-hour median of the shading
  map – unless the sensors disagree strongly, which is a shadow on part of the array, or the array has a single
  sensor and the cell too few steady hours (above, A single sensor per array). A fully clipped hour is the
  steadiest hour there is: this filter does not remove a plateau.
- Time reference: an hourly mean belongs to the sun position at the middle of the hour.
  Learning and forecasting (`model.py`) also take another period length: a sample is the mean of that
  period, and minimum numbers of hours stay the same observed time. Everything running uses hours.

## Outputs

- Per array and total, 15-minute and hourly resolution, today / tomorrow / day after. The weather comes in hours, so
  the 15-minute steps split each published hour (`forecasting.quarter_hours`) by the clear-sky output of the learned
  model at the hour's 10-minute sub-steps (a sub-step that spans two steps counts half in each): every step has the
  hour's clearness, and none passes the clear sky unless the hour does. Where a fixed limit capped the hour, the
  capped sub-steps of `curtailment.cap_group_steps` are the shape; a measured hour at a limit is filled flat at the
  limit (`curtailment.fill_steps`). The steps add up to the hour and stay under the limit. The model's own sub-steps
  under the hourly mean weather were the first idea and do not work as a shape: at sunrise the first sub-step above
  the horizon gets the whole hour's beam, and a quarter came out at twice its clear-sky value.
- Remaining energy today, peak time, P10 / P50 / P90. The band is empirical (`band.py`): from the
  day-ahead archive, the shift in clearness per day and per hour, (actual - forecast) / clear-sky
  output of the current learned model, grouped by the clearness of the forecast (overcast below
  0.35, mixed, clear from 0.7; forecast GHI relative to clear-sky GHI), gives the 10th and 90th
  percentile (as ranks, see below); a class with fewer than 8 days (40 hours) falls back to all days together, and hours
  with possible curtailment or at a fixed limit are left out. The band varies the clouds, not the output: P10 and P90
  stay between no sun and a clear sky plus 5 % (geometry and shading errors, cloud enhancement), or the
  forecast itself if the weather source reports more irradiance than the clear-sky model.
  A first version used the ratio actual / forecast; on a mixed day it put P90 at 2.2 times the
  forecast, 10.1 kWh against 8.3 kWh with a clear sky. Applied to today's rest,
  tomorrow and the day after (attributes `p10` / `p90` of the total sensors), per hour in the day
  card, and to the battery simulation (lost surplus and full time with PV at P10 and at P90).
  P10 and P90 are ranks, not the percentile of the past shifts: of n shifts, the one at rank floor(0.1 (n + 1))
  and ceil(0.9 (n + 1)), so a new day falls below or above with a tenth's chance even when a class has few days
  (up to 18 days the band spans the smallest to the largest shift, with 99 it is the 10th and 90th value). So that
  a single bad day cannot set it, the band leaves out what learning leaves out: days without output, hours under
  snow and excluded periods, besides curtailed and limited hours and hours without the actual value of every array. The plain percentile is too
  narrow on unseen days. C6 (#249) replayed a year of day-ahead forecasts (`prototype/band_replay.py`: Open-Meteo
  previous-runs archive, today's learned model, the band learned walk-forward from the 120 days before each day)
  on one installation, two arrays, 153 clean days:

  | Days | below P10 | inside | above P90 | width | interval score |
  |---|---|---|---|---|---|
  | percentile | 19.6 % | 66.0 % | 14.4 % | 13.8 % | 34.8 % |
  | rank | 17.0 % | 73.2 % | 9.8 % | 17.3 % | 33.2 % |

  Width and interval score (width plus 10 times the miss, the score of an 80 % interval) relative to the
  clear-sky energy; the rank form has the lower score in 97.6 % of bootstrap resamples of the days. Hours change
  little (2120 hours, inside 75.6 → 76.5 %, score 65.8 → 66.1 %): their classes hold enough hours for the two to
  agree. Neither a minimum of 20 days per class nor one band for all days without classes did better. Days still
  fall below P10 more often than above P90: the remaining gap is a bias of the forecast on clear days, not the
  width of the band.
  Whether the published band holds on an installation is in the diagnostics download (`band.coverage`): the
  share of days and hours below, inside and above, per weather class, on the band archived with each forecast.
  Curtailed or limited hours and hours without the actual value of every array are left out, and a day with one
  of them entirely; with a battery that removes mostly sunny days.
- Today three ways: the forecast from the evening before (to see the day's deviation), the expected total
  (measured hours + corrected rest) and the remaining energy. What is shown as measured is never a forecast: a
  sensor without a value counts as zero, the others still count, and the array is named. The expected total does the
  same for past hours, except the hour just ended until its statistics exist (15 minutes) and when the statistics
  cannot be read at all. The intraday correction, the archived actuals and learning use only hours in which every
  sensor of the array has a value. The intraday correction works on
  clearness (output relative to the clear-sky output of the same hour): if the last three hours
  were clearer than forecast, the coming hours get fewer clouds, never more than a clear sky. An
  hour already forecast as sunny is not lifted. Half of the shift applies to the current hour,
  halving every further hour, because the weather forecast itself is updated during the day.
  Hourly statistics are compiled a few minutes after each hour, so the hour just ended and the
  running hour come from 5-minute statistics. The running hour counts from 15 measured minutes,
  weighted by its measured share and compared with the clear-sky profile of the measured part;
  a change in the weather shows within half an hour instead of after the next full hour.
- With several weather models, each one is also computed on its own and archived next to their
  mean (no extra request: Open-Meteo returns all models in one answer), so each model can be
  compared with the mean on the same days. Each archived day names the models of its forecast
  (`models`), so the accuracy view can say which mean it was and when the choice changed.
- Weather model comparison (`hindcast.py`), see below: which models suit this installation.
- One reference for a day: its day-ahead forecast, the last one made before midnight, taken from the archive and never
  recomputed (`forecasting.Fixed`). An earlier version fixed today's forecast at 06:00. That was no planning value, since
  the day had begun, and no current one either, which the expected total is; and it changed what a day was measured
  against at midnight, when the archive took over. An array without a day-ahead forecast keeps its first of the day.
- Weather outage: Open-Meteo's last answer stands in for 24 hours (`WEATHER_MAX_AGE`), so the updates go on with the
  current measurements. After that they fail, and 6 hours later (`STALE_AFTER`) everything computed from the forecast
  becomes unavailable together: PV, weather, load, battery, surplus and planning. An automation must not charge or start
  on a forecast that old. What was learned stays visible.
- Energy dashboard solar forecast: the archived day-ahead forecast for past days, the current one from today on.
- Diagnostics: shading-map coverage, last learning run, excluded hours with reason,
  forecast error of the last 30 days.
- Sidebar panel "Noxcast" (no dashboard setup needed): what the system has learned, to check
  whether it can be right. An overview with all arrays (shade, reflection, direction factor as
  small maps and key figures) leads to one array: the full map over sun azimuth and elevation with
  sun paths, a date slider that moves the sun path through the year (with the day as a timeline),
  details per cell (values, when the sun is there) and a year grid of month × hour for those who do
  not think in sun angles. A layer *Certainty* shows per cell how well it is backed (`views.cell_certainty` from
  `LearnedArray.cell_info`: hours, origin, P75 − P25 of their transmission), stored by learning for the panel only
  and never read by the forecast. A card *Last learning run* and a layer *Change* show what the last run changed
  (`learnchange.changes`, kept by the coordinator with the state before the run): parameters before and after, the
  cells that moved by 0.05 or more with their value before, and per month the energy of a clear day (the 15th) with
  the old and the new state, so every change is told in the same unit. Also only for the panel. Follows the Home Assistant theme (light and dark). Data comes from the
  websocket command `noxcast/learned`, not from attributes, so the maps do not grow the database.
  Further sections are tabs in the panel header, each a module of its own. One shared stylesheet
  (`noxcast-theme.js`, adopted into the panel and every section) gives all pages the same look:
  a page header with title and lead, frosted cards with a gradient edge, key figures as tiles.
  The websocket payloads (panel and cards) are named and versioned: every value has a key, no
  positional tuples; a time series is a column table `{"t": [hour starts], "wh": [...]}` (compact,
  the names once per series), and every answer carries the schema version `v`
  (`WS_SCHEMA_VERSION`). The scripts check it: an open browser tab that still runs the scripts of
  another version shows "Noxcast was updated – please reload the page" instead of misreading the
  data. Conventions in `views.py`; a change the frontend has to follow raises the version.
  - **Day** (`noxcast/day`, offset −120 … +2 days): one day in detail. The groups stacked (actual
    where measured, the expectation or forecast for the rest), the reference as a dashed line (the
    day-ahead forecast, today and for past days), the running forecast and the
    P10–P90 band; a weather strip (clearness of each hour, temperature) and today's shade and
    reflection periods per group. A chart per group with its deviation, correction and share: all groups
    on one scale so their heights compare, or one chosen group large on its own scale with its shade and
    reflection periods. A chip choice instead of an inner scroll area keeps the card bounded with many
    groups; the same choice sets the waterfall.
    Until an hour is chosen, the same waterfall shows the whole day: the steps of all hours summed, per array
    or for all; today it goes on over newer data and the correction of the hours ahead, the rest up to the
    expectation is what the measured hours brought, and the measured and expected parts are named below.
    For a chosen hour a waterfall shows how its forecast comes about (`explain.py`): clear sky with
    the learned efficiency, then clouds, shade, reflection, direction factor, heat and, in hours that snow
    covers, snow (stored as a seventh value only there), the steps adding up to the forecast, in Wh of that hour.
    The steps explain the reference the day is measured against, not a recomputation: they are stored with the
    day-ahead forecast in the archive (`steps`), so a newer weather report or a model learned since does not change
    them. Today the waterfall goes on with the change from newer data (weather and the nightly learning run),
    today's correction (the expectation, for hours still ahead) and the actual value, without a
    subtotal after the newer data: the whole day by the model alone is a number nobody acts on. For an array with a power limit a last step *Limit* leads from the steps down to the
    capped forecast (`explain.with_limit`); it is not stored, it follows from the forecast. Days archived without steps are replayed from the archived weather with the
    current model and say so.
    For a past day the chain goes on from that forecast to the actual value (`explain.deviation`), in parts that add
    up hour by hour. The model on measured weather (satellite irradiance, archived with the parameters learned then
    and capped like the forecast) separates the sky from the rest: *weather* is that model minus the forecast; the
    actual value minus that model is *limit* in hours that were curtailed or at a fixed limit, *shade* in hours whose
    shade step takes at least 10 % of the light after clouds, and *model* otherwise. Shade is not a separate effect
    there, it names the hours in which the shading map shaped the forecast, so a miss points at the map rather than at
    efficiency or sky view. Hours without satellite irradiance or without an actual value stay *open*. Past days come from the day-ahead archive. At every full hour from 5 to 21 o'clock the expectation for the
    whole day (all arrays) is recorded in the archive (`history`); the day view draws these
    snapshots as a fan of curves from early to late next to the day-ahead forecast, and the day
    total of each snapshot over time, so it shows when the day became foreseeable and where the
    forecast jumped.
    "The day in energy" shows two Sankey diagrams. The loss side sums the forecast steps over all
    hours: clear sky, losses branching off (clouds, shade, heat), gains joining (reflection), the
    forecast, and the deviation to the actual value (the expectation today). The use side
    (`flows.py`, past days and today) estimates hour by hour from long-term statistics where the
    energy went: PV, battery discharge and grid into house, battery charge and grid. The battery
    energy of an hour is the change of its mean state of charge (central difference) times its
    capacity; within an hour PV supplies the house first, then the battery. Self-consumption and
    self-sufficiency follow from it. With the optional grid sensor (configuration, positive =
    import, can be inverted) import and export are measured instead of derived, and a missing
    house load follows from the balance PV + import − battery charge + discharge. Without a house-load sensor only PV into the battery and the
    rest are shown; without house load and batteries the use side is left out.
  - **Calendar of the data basis** (`databasis._calendar`): per day actual against the model on the satellite
    irradiance over the used hours. A user cannot tell from the bare percentage whether a day points at the model or
    the configuration, at too little data, or at the input. The satellite's error grows with the clouds, so each
    day is measured against the spread the input alone causes under its sky (model against the learned clear sky);
    within two spreads the cell is pale. The spread was measured on the maintainer's two arrays of different
    orientation (169 days with both, export until 2026-11-13): an error of the input moves both alike on the same
    day, one of an array's model or configuration does not, so their covariance is the input's part.

    | Sky | Days | Spread balcony / roof | Shared (input) |
    |---|---|---|---|
    | 0.09 | 10 | 36 % / 23 % | 27 % |
    | 0.25 | 11 | 20 % / 23 % | 21 % |
    | 0.38 | 25 | 11 % / 10 % | 7 % |
    | 0.52 | 24 | 10 % / 8 % | 6.5 % |
    | 0.67 | 40 | 6 % / 8 % | 3.5 % |
    | 0.80 | 59 | 4 % / 4 % | 2 % |

    Under a dull sky (< 0.3) the two arrays correlate at 0.92 and 16 of the 18 days off by more than 20 % went the
    same way on both; under a bright one (> 0.6) at 0.16, with 5 % each: what is left there is the arrays' own
    model error. The direction changes from day to day (median ratio 1.0), which a shared part of the model (the
    diffuse split, say) would not do. One installation so far; the points (`INPUT_SPREAD`) may move with other
    users' data.

    The input alone left 21 % (balcony) and 29 % (roof) of the days strong, most of them bright days at 92-96 % or
    104-109 %: the array's own model scatters too (shade map resolution, temperature, soiling), about 4-5 % on a
    bright day. So the band adds it (`model_spread`): the robust spread (1.4826 × MAD) of the difference between
    one bright day (sky >= 0.6) and the next, divided by √2, minus the input's part there; at least 20 bright days
    (else 4 %), at most 6 %. Differences of neighbours leave out what drifts slowly: a steady offset or a seasonal
    course (a tilt that does not fit gives summer above and winter below the model) would otherwise widen the band
    it is judged by. Satellite and model add as independent errors (root of the sum of squares), two of them make
    the band, symmetric in log terms: the tooltip names it as a range, from 95-105 % (balcony) or 92-108 % (roof)
    on a clear day to 58-172 % on a very dull one. With it 18 % (balcony) and 16 % (roof) of the days stay strong,
    against 21 % and 29 % with the input alone. The balcony's bright days drift a few percent below the model in
    June and July; that course stays visible, an estimate around the median took it for noise (12 % strong).

    A per-hour version of the same question misleads: binned by the satellite's clearness, both arrays looked 7-13 %
    above the model in partly cloudy hours (0.45-0.75) in every month, which looked like a diffuse split that
    misses broken clouds. Binned by the *other* array's PV clearness (the same sky, free of the satellite's noise
    and of the array's own outcome) it is gone: balcony ±0 %, roof +3 % as in all its classes. A noisy predictor as
    the key gives regression to the mean (errors in variables). Judge model bias by sky class only with a key
    that is independent of the error.
  - **Data basis suffices?** (`backtest.data_verdict`): the calendar judges past days with the model learned from
    them, so too little data hardly shows there; it shows on unseen days. The nightly hold-out gives both: the
    hourly error on days the model has not learned against that on its learned half. More than 10 % apart
    (`LEARNING_GAP`, not fitted) means the model still memorises chance, and the panel says strong days may come
    from missing data; else that they do not. On the maintainer's arrays after eight and nine months the two lie
    within 1 % (balcony 12.65 / 12.65 %, roof 12.15 / 12.09 %). Shown with the filling of the shading map. Both
    halves learn from half the days, so the verdict is cautious against the full model; and since the halves
    alternate day by day, it speaks for the sun positions already seen (the days the calendar shows), not for a
    coming season. Its word differs from the learning stage of the status box (shade map coverage): that one says
    how much of the sky is known, this one whether what is known is known well enough.
  - **Forecast accuracy** (`noxcast/accuracy`, from the day-ahead archive): daily error and bias over
    14 / 30 / 90 days, per array or in total, per weather source (the mean used for the forecast, each averaged model on its own);
    forecast against actual per day, a calendar coloured by error, the hourly course of a chosen day
    (hours with a full battery hatched), the error by weather class (forecast irradiance relative to
    clear sky) and each model against the mean on the days it was archived. With the satellite archive enabled, the
    deviation is split into a weather part and a model part ("Weather or model?"): the learning run
    computes the model once more for every past hour on the satellite irradiance and the measured air
    temperature (stored as `measured` per array, once, with the parameters of that night). Weather
    part = forecast − model on measured weather, model part = model on measured weather − actual;
    both add up to the daily deviation, and a verdict names the larger source of error. The range check
    (`band.coverage`, also in the diagnostics download) counts how often the actual total fell below, inside or above the
    published P10–P90 range, per weather class, for whole days and single hours; below 30 days a class says
    "not enough data". The backtest
    (`noxcast/backtest`, see PV backtest under Architecture) sits below it: forecast then against today's
    model on the same days, unlearned against learned days, each with the model without the shading map.
  - **Load** (`noxcast/load`): rest of today and tomorrow, the correction now, the backtest against a
    7-day mean (both without flexible consumers, which the forecast leaves to planning); the forecast by part (base load and each consumer, stacked per hour), the learned
    profile (workday, weekend, fixed consumers) and the consumers with their timing, sensor and share.
  - **Battery & surplus** (`noxcast/battery`): the simulation until tomorrow's charge start (state of
    charge, full and empty times, surplus without room, grid); a what-if on the same forecast until
    tomorrow midnight with another capacity and an additional consumer (power, duration, start),
    compared with the plan, including the share of the consumer covered by PV and battery; the last 30
    days as lowest and highest state of charge per day from the long-term statistics, with the days
    full and the days at the lower limit. The what-if runs in the browser with the same rules as
    `battery.simulate`.
    There is no review of the simulation against the measured level: it showed that a time was missed, not whether
    weather, load or battery caused it, and fed nothing else. Such an evaluation belongs in a backtest.
  - **Diagnostics** (`noxcast/diagnostics`): weather source, last learning run (with its duration and the backtest's, to see what
    they cost on the real machine) and archive at a glance;
    notes on missing or unavailable sensors, missing statistics, low statistics coverage (last 30
    days), learning and archive errors; every sensor Noxcast reads with role, state, state class and
    coverage; learned arrays and excluded periods.
- Day card `custom:noxcast-card` (registered as a Lovelace resource on start). Its sensors come from
  the Noxcast configuration (`noxcast/card_config`: PV arrays with their sensors, house load, grid,
  batteries with state of charge, capacity, limits and the optional charge / discharge power, and
  whether surplus is fed in). The card configuration changes the display only: what the day chart
  shows (battery forecast, shade and reflection, P10–P90, house load), icons, text size, and per PV
  group a display name, an icon instead of the name, or not listing it on its own (its power still
  counts). Sensors cannot be set in the card, so it never shows other values than Noxcast learns
  from; sensor settings of earlier versions are ignored and the editor offers to remove them. It shows the power flow now
  (PV, grid, home, batteries; inactive paths dimmed, PV to battery never through the home; lines
  have one width and the speed of the dots shows the power, so no line covers another; a charging battery takes PV before the grid; the house icon is coloured
  by its sources PV, battery and grid in proportion to their share; Home Assistant icons (battery icon by
  state of charge, configurable), arrows instead of signs, tapping an element opens its more-info dialog;
  hovering or tapping an hour of the chart shows its values; with the load forecast, batteries and
  flexible consumers configured in Noxcast the card shows their results instead of its own estimate)
  and the
  calendar day from sunrise to sunset on one time axis:
  - PV on a fixed kW scale (installed peak power + 10 %, so a weak day shows as a low curve): the expectation pale, the measured hours solid, the forecast
    as a dashed contour. Hours ahead follow the latest forecast; an hour keeps its value once it has
    begun, so a deviation stays visible instead of being replaced by the actual value. The shade
    loss is hatched below the potential without shade.
  - House load per hour (measured, then the mean of the last 7 days), capped at the PV scale;
    hours whose mean is cut off by the scale are marked once per run with their highest mean. Blue where the load is above the generation.
  - One lane per array: shade periods always, reflection where it adds max(15 Wh, min(50 Wh,
    10 % of the day)) or more. An effect is the forecast with vs without the learned part under
    today's weather.
  - Battery level (measured, then simulated between the configured min/max limits): red where it
    sits at the upper limit with surplus (lost), orange within 5 % of it. The night is not drawn
    on the time axis; end caps show the level at the start of charging today and the expected
    level at the start of charging tomorrow (or when it runs empty).
  - A planning line (surplus until, battery full, unused kWh; in the evening whether the battery
    lasts until tomorrow) and the three numbers actual, expected and day-ahead forecast; after
    sunset actual against the day-ahead forecast. A legend lists only what the chart shows (`legend: false`
    hides it). A visual editor covers every option: text size of the flow (`font_scale`, 0.8 to 1.6; the flow numbers are larger than the rows below), legend, main
    entities, PV groups and batteries with their limits. The card reloads every 5 minutes, when it becomes
    visible again and after midnight.
  Data from the websocket command `noxcast/today`, live values from the configured entities.
- Shading map per array as image entity (SVG): learned transmission over sun azimuth and
  elevation, sun paths (solstices, equinox, today) and key figures; usable in any dashboard.
- Shade today per array: today's sun path through the shading map in 10-minute steps. A sensor
  reports the shaded minutes (transmission below 0.8) with the shaded periods (start, end, lowest
  transmission) and the periods not learned yet as attributes; an image entity shows the day as a
  timeline with the current time. Times are accurate to about a quarter of an hour (cell size).
- Forecast archive: the day-ahead forecast (with the weather it used) is kept for 400 days (`ARCHIVE_DAYS`) and
  completed with actual values during the nightly run; until then the ended hours of the day hold the live
  measurement, so the previous day does not show 0 between midnight and that run. Weather forecasts are not recorded by
  Home Assistant, so this is the only basis for evaluating and calibrating against the forecast
  source (e.g. the sky view). For daylight hours it also keeps what each source says besides
  irradiance – cloud cover, sunshine share of the hour, wind speed and direction, as far as the
  source has them – so other predictors can be tested on archived days: on one installation the
  sunshine duration of Open-Meteo matched sunny autumn days better than its irradiance, while
  total cloud cover was too pessimistic under thin high cloud; wind cools the modules by about
  1 % per m/s. These values are not used by the model. They add about 40 bytes per daylight hour
  and source, about 1 MB over the 400 days.
- A year of days allows seasonal checks (band calibration, bias by season, comparison of weather sources). The
  band, the nightly backtest and the accuracy page still read only the last 120 days (`EVAL_DAYS`), so their
  results did not change when the archive grew; how to use the older days is decided by those evaluations.
- Per day the archive also keeps what was published and applied, which cannot be recomputed later: the P10 / P90
  of the band per hour and for the day as published with the forecast (not one recomputed from the band learned
  since), DNI and DHI of the mean and of each weather model for daylight hours, and the intraday clearness shift
  per array at each full hour of the history (`shift`). Together about 3 KB per summer day. A day of the archive
  takes 15–30 KB with two arrays and two weather models, about 9 MB over 400 days; each further array adds
  roughly 1.5 MB.
- The archive also keeps the spread of the ensemble runs for each daylight hour (`archive.ensemble`): P10, P50
  and P90 of the GHI of ICON-EPS (40 runs) and ECMWF ENS (51 runs), fetched every 3 hours from Open-Meteo's
  ensemble API, about 0.3 MB over the 400 days. Open-Meteo keeps no past ensemble forecasts, so only this archive
  can show whether the spread of a day tells a sure forecast from an unsure one, and how much the ensembles,
  which are known to be too narrow (e.g. under fog that all runs dissolve too early), must be widened at an
  installation. ECMWF ENS gives irradiance every 3 hours, which Open-Meteo interpolates to hours, so its hourly
  spread is smoother than that of ICON-EPS. Not used by the forecast or the band until the backtest shows a better band with it.

## Architecture

- One integration, `noxcast`. PV generation is mandatory; load and planning are optional
  parts enabled via config subentries.
- One flat package: PV (`model.py`, `shade.py`, `solar.py`, …), load (`load.py`), battery and
  planning (`battery.py`, `plan.py`, `flows.py`), plus shared weather access, storage, backtesting
  and diagnostics.
- Functional core, imperative shell: every computation is a pure function without Home Assistant
  imports, testable on plain data. `learning.py` learns arrays, archive values, load and consumer
  models from fetched history (optionally only from selected days, for backtests);
  `forecasting.py` turns learned state, weather and today's measurements into the hourly result
  (PV, intraday correction, load, band, battery, plan). The coordinator only schedules, fetches
  (statistics, weather, states), stores and publishes. Likewise `panel.py` only adapts the
  websocket commands: it gathers the inputs and sends what `views.py` builds from them (named,
  versioned payloads, see Outputs); the steps of a forecast come from `explain.hour_steps` when it
  is made (archive snapshot, or the first forecast of today without one) and from `explain.replay` for a day archived without them.
- Stable public interface: versioned entity IDs and attribute schema.
- Contracts inside: a time series is `Series` (`const.py`: period start in UTC seconds -> value), the
  sum of all arrays has the key `TOTAL`. Learned state carries `LEARNED_VERSION`: it is only a cache of
  the history, so another version is relearned at startup instead of migrated.
- Boundaries as tests (`tests/test_boundaries.py`): the core does not import Home Assistant; load,
  battery and plan see PV only as a series. `tests/test_network.py`: only `sources.py` reaches the network, no
  unknown address, package or action of another integration.
- Transparent storage: learned parameters as readable, versioned files; diagnostic export.
- Backtesting harness (`backtest.py`): replay history and test on unlearned days, see below. Every
  model change must prove itself there; users see how good the forecast is for their system.
- Special cases: east-west roofs, vertical and bifacial modules, several arrays on one
  inverter, daylight saving time.

### PV backtest

The accuracy view otherwise shows only the error of the forecast as it was issued, with the model of
that time. `backtest.py` answers two further questions with the same pure functions as production:

- **Replay:** the current learned model on the weather archived with each complete day-ahead forecast
  (`explain.archived_weather` + `explain.replay`, the normal forecast path, nothing scaled on top),
  against what was forecast then and what happened. With today's knowledge, would those days have been
  forecast better? The weather error stays in, so a short period with a one-sided weather error can
  favour a model that happens to lean the same way.
- **Hold-out:** learn on even (local) days and test on odd ones, and vice versa, on the measured satellite
  irradiance, so the weather forecast error does not hide the model error. Every day is evaluated twice
  by models from the same amount of data: unlearned (hold-out) and learned (in-sample). The gap
  shows what the model memorises, such as pseudo-shade cells from too few clear hours.
- **Baseline:** in both, the same model without the learned shading map (cells and facade), as the load
  backtest compares with a 7-day mean: this is what the map contributes.

Metrics per array and in total, relative to the actual energy: daily energy error, hourly absolute error
and bias, plus the mean hourly error in Wh and the number of days and hours. All compared models use the
same hours: those learning uses (`usable_samples`: validity, full battery, exclusions) with light, in the replay
also without the archive's `curtailed` flag. Both cap the model at the fixed output limits as the forecast does
(`curtailment.cap_group`): learning keeps the hours at a limit as lower bounds, so their measured value is the cut
output, and an uncapped model would be scored against the cut, which favours one that learned it as shade. Too little data (replay: 7 days; hold-out: 14 days and 60 hours in
each half; or no satellite irradiance) gives an explicit `not_enough_data` with the reason, not a number.

**Scorecard (#247):** the overall hold-out error hardly moves when a change acts where little energy is: steady
hours are at a few percent already, and low winter sun carries a small share of the year. So each array's hold-out
also carries a fixed `scorecard`: hold-out and in-sample with the same metrics on fixed subsets of its hours, the
sun position taken at the middle of the hour. `all`; `low_sun` (elevation below 20°); `winter` (the four darkest
local months, by hemisphere); `morning` and `afternoon` (sun east or west of the meridian, both at 10–30°
elevation, so the two sides compare at equal elevation); `above_clear` (actual above 1.05 × the clear-sky output of
the hold-out model, the band's bound: hours where that bound cuts real output); `steady` (calm sky,
`model.steady_hours`); and `near_limit` once a power limit is known (`run(..., near_limit=)`).

The coordinator starts it after the nightly learning as a background task in the executor, on the
history that run fetched and on copies of the learned state and the archive. It writes nothing to
either; a failure is logged and the last result stays. It does not run after a manual relearn. The
hold-out learns twice on half the data, so it takes about twice a learning run: cheap enough
for every night. The result is a few numbers per array
under the additive key `pv_backtest` of the main store, so it survives a restart; `noxcast/backtest`
sends it to the accuracy view. No entities or attributes.

**Rule for model changes:** a change of the model must show before its PR that it is better on
unlearned days. `prototype/backtest.py` runs the same functions on exported data and prints the metrics
as JSON; run it from both checkouts on the same files and put the hold-out, in-sample and baseline
numbers per array into the PR, and the scorecard table (`--scorecard`) from both. Better in-sample with a worse
hold-out is overfitting and does not count.

**5-minute data (#130):** `backtest.fine_holdout` asks whether the 5-minute archive makes a better model. It
learns per half of the archive's days from hours and from 5-minute means (`learning.fine_history`), and tests
all of them hourly on the other half with measured irradiance, as a forecast is used. The archive holds means
only, so a period counts as steady by its two neighbours; the satellite's hour keeps its clearness. Only
`prototype/backtest.py --fine` runs it, since it learns from about twelve times the samples, and nothing
switches on until it shows a gain. The sun returns to the archive's first positions at the end of February 2027;
before that the hours tested are mostly positions only half of the data has seen. The download of the
diagnostics shows how far the archive reaches (`fine_archive`).

### Closed low cloud

Forecasts for dull days were too high for several users. The weather models are the larger part of it: against measured
irradiance at 26 DWD stations the day-ahead mean of ICON and ECMWF IFS was within about 5 % from March to October 2026,
but 18 % too high in November and 15 % in December. (Looking only at days that turned out dull always shows too much,
also in the unbiased summer: that is selection, not a fault.)

The excess sits under low cloud. `lowcloud.py` lowers the forecast irradiance of an hour with more than 60 % forecast low
cloud towards 30 % of the clear sky, in proportion to the cover: not at all at 60 %, half the way at 80 %, all the way at
100 %, while the sun stays below 28° at noon
(1 November to 9 February at 47.6° N, mid October to end of February at 53.5° N). It acts on the clouds, only downwards, on the mean
of the models and on each model in the archive. The archive keeps the source's values (`reported`) next to the satellite's.

Checked with the released code on the 12 UTC runs of the day before (Open-Meteo single-runs API) at 13 DWD stations;
daily error and bias of the irradiance:

| Weather, period | days | without | with |
|---|---|---|---|
| Mean, November and December 2026 | 60 | 32.4 % / +18.5 % | 27.6 % / +7.9 % |
| Mean, September and October 2026 | 61 | 10.8 % / +0.1 % | 10.9 % / -0.2 % |
| IFS alone, January to March 2026 | 45 | 19.9 % / +11.3 % | 19.7 % / +8.0 % |

- **Why only under a low sun:** from March to October the models were about right for the same cloud cover, and the rule
  made the hours it touched a quarter to a half too dark.
- **Why gradual:** until 0.17.0b3 the rule applied in full from 80 % low cloud. The measured light has no step there: it falls
  steadily from 49 % of the clear sky at 60 to 70 % low cloud to 27 % above 95 % (27 stations). The step made the forecast
  jump when a new run moved hours across it. From the 12 UTC to the 18 UTC run of the same evening (13 stations, November and
  December 2026) the sum of the next day changes on average by 6.8 % of a mean day without the rule, 9.1 % with the step and
  8.6 % with the gradual rule; changes of more than 40 % happen on 0.3, 3.1 and 1.5 % of the days. The daily error stays the
  same at the 13 stations and falls from 23.5 to 23.0 % at 14 northern ones (12 better). Ranges of 70 to 90 % and 75 to 85 %
  did no better and damped less; 60 to 100 % was picked on these data.
- **Direct and diffuse light:** they mix like the irradiance, the deck letting through diffuse light only. In the lowered hours
  the direct share came out at 37, 26, 15 and 3 % for 60 to 70, 70 to 80, 80 to 90 and above 90 % low cloud, measured were 30,
  26, 19 and 13 %. On a plane tilted by 35° (the same 13 stations, the plane's yield computed from measured global and diffuse
  light) the daily error is 40.2 % to the south and 24.6 % to the north, against 40.4 and 24.3 % with the step. Deriving the
  split from the lowered irradiance instead (Erbs) gave 39.2 and 26.3 %: too little direct light, which to the south only
  offsets the excess of the other hours.
- **Limits:** one early winter, Germany only, day-ahead only (the table's stations all south of 51.5° N); older ICON runs are not available, so January to March rests
  on IFS alone. The 30 % was fixed beforehand from one installation at a threshold of 90 %. The range of cloud cover was chosen on
  November and December and was no worse in January and February. The days after tomorrow use the same rule unchecked.
- **Sharper variants:** a limit falling steadily from 50 or 70 % low cloud to 22 or 25 % of the clear sky, applied in full instead of mixed with
  the reported value, gained another 1 to 2 points in November and
  December and lost 2 to 3 in February. Regressions fitted on November raised the error of September and October from 11 to 15 %
  and more.
- **A limit learned from the last weeks** was worse than the fixed one (29.7 against 29.1 %, at the 90 % threshold) with
  the satellite as reference, since the satellite itself reads too bright under thick cloud. With ground measurements,
  which an installation does not have, it gained half a point.
- **Other places:** at 14 stations between 51.9 and 54.7° N, which had no part in choosing the 30 % and the season, the error of November
  and December fell from 26.2 to 23.0 %; all 14 gained. Of all 27 stations one clearly lost
  (Nürburg-Barweiler, 23.0 to 28.2 %): 41 % of the clear-sky irradiance came through the deck there, against 24 to 39 % elsewhere.
- **Check for the place** (`lowcloud.judge`): every learning run takes the archived day-ahead forecasts of the dark season,
  whether the rule was on or not, and compares the daily irradiance with and without it against the satellite. From 45
  days on, the rule is switched off when it does worse in 90 % of the resamples (blocks of five days), and on again below
  50 %. A day counts half after a year, as in learning, so the winter that runs outweighs the last one, which still
  counts when it begins. Replayed night by night at the 27 stations, only Nürburg-Barweiler was switched off, from the first verdict on.
  The satellite reads too bright under thick cloud, so it judges only on or off; it is too coarse for a limit of its own
  per place. One losing station is thin evidence for the 90 %.
- **Weather regimes:** factors per class of low cloud and forecast clearness, learned from the last 20 or 40 days, did 1 to 3
  points worse than the rule. What remains of the error does not last from one day to the next, so a recognised
  regime says nothing about tomorrow.
- The model comparison does not use the rule: the previous-runs archive has no low cloud cover.

### Weather model comparison

The archive holds only the models that were configured, so it cannot say whether another model would
have served better, and trying models out takes weeks per choice under changing weather. Open-Meteo's
previous-runs archive keeps what each model forecast earlier for every hour: `_previous_day1` is the
forecast made 24 hours before (most models from January 2024). `hindcast.py` runs today's learned model
on a year of those forecasts for every offered model, and on the hourly mean of every pair
(`model.mean_weather`, the same averaging as the live forecast, not a mean of the PV results), and scores
them against the measured output on the same hours: those learning uses with light, in which every
compared model has a forecast. Fixed power limits cap every model's output as they cap the
published forecast: against clipped measurements an uncapped model looks too bright, which favoured models that
are too dull. A model missing more than 10 % of them (regional models outside their area, a short archive) is
listed as skipped instead of shrinking the comparison.

- **Lead time:** the issued forecast for a day is made the evening before, so its hours lie up to a day ahead;
  `previous_day1` has 24. The errors are therefore somewhat higher than in the archive; as all models have the
  same lead, their order should hardly change (high-resolution models may gain at shorter lead).
- **Recommendation:** with dozens of combinations one is always best on the days it is picked on. For each
  half of the days (even, odd) the best combination is picked on the other half and compared with the
  current choice on the held-out half; a change is recommended only when it wins there in at least 95 % of
  2000 bootstrap resamples of the days, in both directions. On synthetic models that differ by chance this
  keeps the current choice. Nothing is changed automatically; the panel names where the models are set.
- **Requests:** started only by an administrator in the panel, never on a schedule. One request per model
  (about 26 Open-Meteo call units for a year with four variables), 5 s apart, about 300 units for all
  offered models, against 10,000 a day for free use and roughly 100 to 200 a day for the forecast (48 requests)
  and the nightly learning (the temperature archive over two years alone is about 50 units). A refusal for the
  request limit (HTTP 429 or a reason naming the limit) stops the run at once; a model Open-Meteo refuses
  for itself (4xx) is skipped with the reason. Only a usable result is stored (`model_compare` in the main
  store) and starts a waiting time of 7 days; a failed run can be repeated at once.
- **Cost:** the sun path of each hour is computed once for all combinations (`model.sun_paths`); a year
  with 11 models (66 combinations) and two arrays takes about half a minute on a desktop CPU.

## Load forecast and surplus (planned)

Status: step 1 built (base-load profile, consumers with fixed / flexible timing and a power or energy
sensor, running programs until their remaining time ends, correction k,
load sensors for the rest of today and tomorrow, backtest) and step 2 (battery subentries, simulation
until tomorrow's charge start, surplus and battery sensors) and step 3 (flexible consumers: run profile
learned from history or configured, best window today and tomorrow, PV share if started now) and
the kinds of step 4 (fixed consumers as profile, program with learned start rates, runs per day and
run curve, or session with on-probability and remaining hours by time of day; the backtest reports
the bias next to the absolute error) and step 5 (regulated consumers against the outside
temperature), day types from an entity and step 6 as suggestions of recurring device runs. Today the day card computes a simple version in the browser
(7-day mean per hour, battery simulation until tomorrow's charge start); it only exists while a
dashboard is open, so automations cannot use it. The model below moves into the integration and
the card only reads its sensors.

Two user types share the planning problem with different objectives:

- **Tight on PV:** the battery must not be full before production ends; flexible consumers should
  absorb the peak. Plan with P50 / P90.
- **Plenty of PV:** avoid running consumers in weak periods to avoid grid draw. Plan with P10.

### Consumers: kind and timing

Every consumer is described by its behaviour, not by the device. Two independent properties:

**Kind** (how it draws power):

| Kind | Examples | Shape | While on | While off |
|---|---|---|---|---|
| Base load | fridge, router, standby, light | continuous, varies by hour | – | profile × k |
| Program | washer, dryer, dishwasher | one run with an end, energy per run roughly fixed | remaining energy (from remaining time, otherwise the learned run duration) | – (see timing) |
| Session | PC, TV, console | on, then open-ended, fluctuating power | current power until the learned end, conditioned on the start time | learned on-probability per hour × typical power |
| Regulated | air conditioning, heat pump, heating rod | power follows an outside quantity | current power, damped | learned relation to the temperature forecast |

**Timing** (when it runs):

- `fixed`: runs regardless of surplus (dishwasher after dinner, PCs). Part of the load forecast.
- `flexible`: runs when it makes sense; the forecast is used to choose that moment (the washer
  usually has no plan of its own). Not part of the load forecast unless it is running; an output
  of the planning instead.
- `surplus_only` (later): only runs on surplus (heating rod with surplus control). Consumes the
  surplus after the forecast, never predicted as load.

A session's end is learned, not assumed: in one household PCs stay on until bedtime, in another
they run for two hours. The model learns the expected remaining duration given the time of day
the session is observed ("on at 14:00, median 9 h left").

### Learning

- **Base load** = total house load minus all configured consumers, per hour the mean of the last 5 workdays
  and the last 2 weekend days (`load.learn_base_profile`, `BASE_DAYS`; 3 days of any other state of the
  day-type entity); the floor of the sustained load alike,
  else a load that is in the new profile already would be added a second time. Until 0.16 the median of six
  weeks: it ignored spikes, but the base load is skewed (cooking, lights, everything without a sensor), so its
  energy was missing, and it took three weeks to follow a season or a habit. Tested 2027-01-02 on the
  maintainer's house load (206 days, June to December, with correction and sustained load): the error of the rest
  of the day at 6, 12 and 18 h falls from 1.65 to 1.42 kWh, from September to 20 December from 1.16 to 0.90 kWh; with
  the air conditioner subtracted from 1.19 to 0.97 kWh. A mean of the last 7 or 5 days regardless of the type was up
  to about 0.25 kWh better still (without the sustained load), but drops the day types, which other households and the day-type entity need. Single
  weekdays and a median that weighs recent days more gained little or nothing certain. The price: one odd day
  shows in the profile for a week, an odd weekend day for two weekends, and the first week after holidays still
  expects their load. Consumers of the kind profile keep the median of six weeks; they were not tested.
  Past runs of flexible consumers are removed as well, otherwise they would reappear as "midday
  load" and the forecast would anticipate the very surplus they used.
- **Short-term correction k:** ratio of the cleaned base load of the last 4 h to the profile of
  the same hours, clamped (0.35 to 1.3), decaying towards 1 with the distance to the target hour
  (half-life about 1.4 h). Proven in a template prototype: a running large consumer no longer
  inflates the rest of the day, and a low night does not scale down the midday.
- **Sustained load:** events lift the hourly mean, not the hourly minimum. When the median of
  the base-load floor (hourly minimum, consumers subtracted) of the last 3 h – 4 h from 14:00 on,
  so an afternoon of cooking does not count – exceeds its learned profile by more than
  max(150 W, 30 %), the difference is added flat to every remaining hour and k is computed on top
  of it. Recomputed with every update. Backtest on a summer with a split air conditioner
  (108 days, no temperature input): remaining-day error at 12:00 on air-conditioning days
  4.7 → 3.1 kWh, other days unchanged.
- **Program:** energy per run, duration and power curve over the run (so the heating phase of a
  washer lands at the start). For `fixed` programs also the start-time distribution and runs per
  day (median and maximum, so a third run is not predicted after two). Built as an expected value:
  each hour carries its start rate (starts per day in that local hour and day type) times the run
  curve; per day the expected starts are capped at the most runs seen on one day minus the runs
  already done today. The expected value is deliberately not the median: a dishwasher on one evening
  in three has a median of zero, which minimises the absolute error of a single day but leaves its
  energy out of every battery simulation. The backtest therefore reports the bias as well.
- **Session:** on-probability per hour, typical power, remaining duration by time of day. While on,
  the current power counts for the median remaining hours seen at that time of day; afterwards and
  while off, on-probability times typical power.
- **Regulated:** power against temperature as a hinge (threshold plus slope); dropped when no
  relation is visible. Built on daily values: daily energy against the daily mean air temperature
  from the temperature archive over a year (the relation needs the seasons), heating below or
  cooling above a threshold, whichever fits better (R² at least 0.3, 14 days). The forecast takes
  the day's mean forecast temperature and spreads the energy by the consumer's mean hourly shape; a
  running consumer starts at its current power and fades into the model within a few hours.
- **Day types:** weekday / weekend by default; optionally any sensor as key (presence, holiday
  switch), profiles are then learned per state. Built: the entity's state at local noon is the
  day type of that date (from the recorder history; today from the current state, later days by
  weekday). On / off map to workday / weekend, so the Workday binary sensor turns holidays into
  weekends; other states (an input_select "home office") become day types of their own, for the
  base profile, profiles, programs and sessions alike. Later: day types from the data itself, with the
  morning load deciding which type today is.
- **Changed settings:** what is learned from the same sensors also depends on each consumer's timing and kind and on the
  day-type entity. They are stored with the learned load; where they differ at a start, the load alone is learned again
  in the background (`_async_relearn_load`, seconds, temperature from the local archive copy) and the learned state serves
  until then, except the backtest, which judged another forecast.
- Outlier days (guests, outage, holiday without a sensor) are not left out; in the base load's mean of the last days
  they show until newer days replace them. Tested with the median of six weeks and not pursued (December 2026, one household, 203 days):
  leaving out days whose mean base load is below half or above twice a usual day of the same day type gave no gain
  (remaining-day error 2.32 kWh without, 2.40 with, 2.31 for low days only) and hurt where a new level begins: the
  first days of the air-conditioning season look like outliers until they are the majority (June 5.8 → 6.2 kWh).

### Forecast and battery simulation

```
load(h) = base_profile[day type, h] × k(h)
        + Σ fixed programs   (running: remaining energy; otherwise learned starts, capped)
        + Σ sessions         (on: current power until learned end; off: probability × power)
        + Σ regulated        (temperature forecast)
        + Σ running flexible programs (remaining energy only)
```

The battery is simulated in quarter hours from now until tomorrow's charge start (first hour with PV
above load), not until midnight, so "battery empty at" is part of the result. The PV of each hour is split by the
shape of the 15-minute forecast, the load evenly (its profiles are hourly); the results are summed back per hour
(`battery.simulate_quarters`), the level is kept per quarter:

- Limits per battery (`max_soc` / `min_soc`, number or entity, plus an optional reserve in percent
  points above `min_soc` where discharging stops in practice, e.g. a feed-in stop rule), capacity per battery.
- Learned capacity (`battery.learn_capacity`): with a battery power sensor, each night the last 120 days of hourly
  level and power give per charging run a = C / η_charge and per discharging run b = C × η_discharge (energy per
  unit of level, runs of at least 15 percent points). With both ways equally efficient, C = √(a·b) and the round
  trip η = b / a, from the medians of at least three runs each way; a round trip outside 50–102 % means the sensor
  measures something else and nothing is learned. The learned capacity replaces the entered one (an aged battery
  holds less than its label), the learned round trip only the default efficiency. A learned value belongs to the
  capacity and sensors it was learned with: after a change only runs since then count, and the entered capacity
  holds until they suffice. A night with too few runs keeps the last learned value, which may rest on older runs.
- Charge and discharge power limits: above them surplus is fed in or drawn from the grid although
  the battery still has room or charge.
- Output limit of the inverter (balcony systems, e.g. 800 W or 1600 W with several phases), optionally
  with the PV array behind the same inverter: PV and battery together deliver at most the limit. Per
  hour the battery may deliver the limit minus the array's PV, and PV above the limit can only charge
  the battery (or is curtailed), even while the house draws from the grid. Per hour although the simulation runs in
  quarters: with the clear-sky course within the hour, limits per quarter would move at most 0.3 % of a day's PV
  (1 to 10 kWp, limits from 800 W to 6 kW, three seasons). The batteries of one system are one
  storage; the caps of its subsystems add up per hour. One battery per array, so no PV counts twice.
- Feed-in: surplus without room goes into the grid up to the household's feed-in limit (none under zero
  export, compared with the hour's mean power); the rest is curtailed, as is PV above an output limit. Systems with
  an own deviation (always or never feed in) count by their share of the hour's PV after the output limits; what they
  feed in anyway counts against the household's limit.
- Round-trip efficiency by coupling: DC-coupled batteries lose little (default about 95 %),
  AC-coupled ones more (about 90 %); configurable. Inverter losses are already inside the
  measured PV and house load and are not counted again.

**Several storage systems.** "All batteries are one storage" only holds where energy flows freely between them:
within one system (its subsystems behind a shared output, which mostly balance). Separate systems, each a top-level
system with its own output to the house, are simulated each on its own and together against the one house load
(`battery.simulate_units`), hour by hour:

1. The PV of systems without a battery covers the load first; it cannot be stored.
2. A system with *fixed power* delivers it whatever the house draws, from its PV first, then from its battery; what
   exceeds the load leaves the house.
3. The PV of the other systems covers the rest of the load, in proportion to each one's PV (none can hold its PV
   back while the house draws).
4. What is still missing is shared evenly by their batteries, each up to what it can deliver in the hour (energy
   above its lower limit, discharge power, its output cap); what one cannot give, the others take over (water
   filling). Most systems that each follow the house load settle near an even split; one that reacts faster takes
   more. That is why the Installation tab shows it as simplified.
5. Each system charges from its own PV what it does not deliver, PV above its output cap included. Only a battery at
   the house grid (AC, charges from the household) takes what the others send out, evenly over several of them.
6. What then still leaves the house follows the feed-in rule; the systems' shares of it follow what each sent out.

A system's simulation counts as "lost" the surplus its own battery cannot take; the whole counts what leaves the
house, as the single storage did, so planning consumers sees the same surplus. The whole's full, empty and first
loss are the earliest system's: one full system already loses its surplus, however much room the others have. Its
level is all batteries weighted by capacity. With one system (or batteries without a system) the single storage runs
as before, except where it would be wrong (`battery.on_its_own`): a system that charges only from its own PV while
other arrays deliver too, and one with fixed power, are simulated the same way as several.

**Battery plan.** Noxcast does not control a battery, but an automation that does (night charging on a dynamic
tariff, a discharge pause in cheap hours) can tell it what it will do: an entity per battery whose attribute `plan`
lists windows (`battery.parse_plan`; start and end with time zone, `hold` or `charge`, for `charge` an optional power
and target). In a `hold` window the battery delivers nothing: PV still covers the load, the rest comes from the grid,
PV surplus still charges. In a `charge` window it charges at the window's power (default: its charge power), PV
surplus first and the grid filling up, until the window ends, the target or the upper limit; it delivers nothing in
the window, and a target below the level charges and discharges nothing. A window that covers part of a quarter
counts for that part. Separate systems each follow their own plan; a paused battery's share of the load goes to the
others, as when it is empty. Batteries of one storage follow one plan: different plan entities there leave it out
(repair). A plan that cannot be read, overlapping windows included, is left out as a whole and reported, rather than
guessed at. A changed plan is computed again within seconds on the last forecast, without fetching the weather.

There are two forecasts. Everything that existed before stays without plan: an automation that decides on the forecast
must not see its own decision in it (forecast: empty in the morning → it plans a charge → the forecast with the charge
says enough → it cancels the charge). The plan runs the same simulations a second time (`day_simulation` "plan"),
which give the entities with plan, the card's line and windows, and the *Battery & surplus* tab (its what-if mirrors
the windows). Planning flexible consumers stays without plan. Grid charging counts with the battery's round trip as
from PV; an AC-coupled path loses a few percent more, which is not modelled until it can be measured.

### Planning flexible consumers

The forecast gives the surplus without flexible consumers. Each flexible consumer has a run
profile (energy, duration, power curve: learned from its sensor or entered by hand / from a
template). Planning places runs into that surplus. With a battery, surplus that would charge it is not
free: the battery simulation runs with and without the run over the 48-hour outlook, and the PV share is the part
of the run that needs neither grid energy nor energy the battery would still hold at the end; surplus that would
be lost breaks ties:

- best start window today, with its PV share ("11:00–12:30, 95 % from PV");
- PV share if started now (for a notification or a smart start);
- whether today is worth it or tomorrow is clearly better.

Several flexible consumers are placed one after the other by a configured priority, so washer
and dryer are not both offered the same midday hour.

### Without own sensors

The model degrades in steps; each step works on its own and every sensor adds precision.

0. **House load only** (or grid + PV + battery): one profile from the total load (mean per hour
   and day type) with k. Flexible planning still works with run profiles entered by hand.
   A running device only shows as higher actual load, which k carries for the next hours.
1. **Events from the total load** (later, optional): steps above a threshold that hold for a while
   and fall again are clustered by power, duration and energy. They are removed from the base
   profile, offered as suggestions ("device ~2.1 kW, ~1.5 h") to become a run profile, and a live
   step that matches a cluster counts as a weak "running". Equally strong devices cannot be told
   apart; sessions are too small and noisy and stay in the base load. Built so far as
   suggestions only: from the 5-minute house load of the last ten days (minus configured
   consumers), steps of at least 500 W above a moving baseline (a low quantile of the surrounding
   six hours) that hold for 15 minutes, allowing 5-minute pauses, are grouped by power (±25 %) and
   duration (±50 %); groups with three runs or more are listed with power, duration, energy and
   usual start time. Removing them from the base profile and live matching are not done yet.
2. **Individual sensors:** each configured consumer leaves the base load and brings its own
   behaviour; a day-type sensor splits the profiles.

### Outputs

- Surplus today: total, into the battery, lost without intervention, lost after the plan.
- Lost from (time), highest state of charge and when, battery empty at, remaining load today.
- Per flexible consumer: best window, PV share now, PV share in the best window.
- Attributes with the contribution of every term and the data basis ("base load from total load,
  3 consumers separated, day type weekday, 28 days of data"). With little data the result is a
  band ("lost 0.4–1.2 kWh") instead of a falsely precise number.
- Entity IDs and attributes follow the versioned public interface; they are fixed before the
  first release of this part.

### Verification

- Backtest from the recorder: for every hour of past weeks, forecast with the knowledge of that
  moment and compare with what happened (error of the remaining load, of the lost surplus, hit
  rate of the warning level).
- Parallel run against an existing template solution; switch over only when Noxcast is measurably
  better.

### Order

1. Base-load profile with consumer configuration and backtest.
2. Battery simulation and sensors; the card reads them.
3. Flexible planning.
4. Sessions, fixed programs with learned starts, day types from a sensor (built).
5. Temperature (regulated consumers, built).
6. Event detection without sensors (built as suggestions: `events.py`, shown in the load panel).

The generation part must provide uncertainty bands, 15-minute values and intraday updates for
this.

## Prototype findings (one installation, Oct 2026)

- Shading maps derived from ten months of hourly data show clear, physically consistent
  patterns (morning shading at low sun elevation on a balcony array, an obstacle to the east
  for a roof array).
- Excluding curtailment hours changed results noticeably only for affected months; the
  90th-percentile approach is robust against occasional curtailment.
- First day-ahead comparison: physics + shading map + DWD irradiance was within 3 % of the
  daily actual on an overcast day; an existing ML-based integration overestimated by 84 %.
  One day is anecdotal; systematic backtesting is the next step.

## Roadmap (agreed next steps)

Done: temperature loss, the satellite filter and sky view, the geometry check, batteries and then the system model
(household -> system -> subsystem, with the Installation tab), power limits per sensor and per system (forecast cap,
lower bounds in learning, suggestion from flat maxima, shared per phase, a three-phase device with a third on each), curtailment per system (full battery, charge power, load
following without battery, the household feed-in limit), the accuracy archive of 400 days and the backtest
scorecard. Also done: the explanations and outputs (#251: diagnostics without personal data, outputs for EVCC /
Predbat / EMHASS, the state of charge for 48 h, 15-minute steps, the shading map's certainty, what the nightly
learning changed, the deviation of a day split into weather, shade, limit and model), the battery forecast per
independent system with fixed power, the feed-in split and limits per phase (#250), the system swap, the snow
filter and the load forecast steps 1 to 6.

Open, with a GitHub issue:

1. **Finer data** (#130): 5-minute statistics for the shading map (stage 2), the hold-out of the clear-period
   proofs and the cap on broken-cloud days (E6), from the end of February 2027 when the archive covers the sun
   positions again.
2. **Low-sun error** (#341): C1, C2 and C3 were falsified on real data (#249) and the cause is still open; the
   remaining candidate is a sensor lag per array, measured from the same 5-minute archive.

Open, without an issue yet:

- System swap: an array that moves to another system, and a change of wiring (see System swap).
- Load: events found in the total load are not yet removed from the base profile or matched live;
  `surplus_only` consumers and day types from the data itself are not built.
- Per-module sensors as shade evidence.
- Light model ideas for the hindcast: C5 and C8 (C6 is built, C7 is not pursued).

Parked until there is data: balancing between batteries of one system (E5, needs an installation that has it), the
extra loss of grid charging through an AC path (until it can be measured), and the snow filter's thresholds
(unfitted physics, checked on installations with real winters).
