# Changelog

All notable changes to Noxcast are documented in this file. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). While the version is 0.x, a minor version can contain
breaking changes.

## Unreleased

## [0.17.0b5] - 2027-01-02

### Changed
- Battery forecast with a hybrid inverter (or another device that charges its battery from its own PV only) next to a
  second inverter without a battery: the battery no longer charges from the second inverter's PV. It gets full later and
  more surplus is fed in, as in reality. A system with PV arrays and fixed power delivers that power in the forecast
  also when it is the only one with a battery. Separate systems with a battery each were computed this way already.
- Load forecast: the base load is now learned as the mean of the last 5 workdays and the last 2 weekend days per hour,
  no longer as the median of six weeks. The median left out most of what does not happen at the same hour every day,
  such as cooking, and followed a new habit or season only after about three weeks. On the maintainer's house load
  (206 days) the error for the rest of the day falls by 14 %. An unusual workday now shows in the forecast for
  about a week, an unusual weekend day for up to two weekends, and the first days after a holiday still expect its load.
  Consumers of their own are learned as before. The load is learned again in the background right after the update. *Load*
  tab and attribute `profile_days`: they count the days in this profile, usually 7.
- Load forecast: the backtest (*Load* tab, attribute `backtest`) leaves flexible consumers out of the measured load too.
  The forecast never holds them, because they are planned into the surplus, so every kWh of a wallbox counted as an error
  of the forecast. With flexible consumers the error and the bias are usually smaller now. The comparison with the 7-day
  mean uses the same load and the same cases for both.

### Fixed
- *Battery full at* and *Battery empty at* were up to a quarter of an hour too early when the charge or discharge power
  was the limit.
- *Battery & surplus*, what-if: a capacity of 0 kWh shows the day without a battery instead of a broken chart.
- Long weather outage: the load, battery, surplus and planning sensors and *start now* become unavailable when the forecast
  behind them is too old, as the PV sensors were meant to. Open-Meteo's last answer still stands in for 24 hours, and the
  last forecast made with it for 6 hours more. The PV sensors did not become unavailable either when every update kept
  failing; they do now.
- Weather model comparison: it counts with your power limits now. Until now models that forecast too little sun looked
  better than they are where the inverter cuts the PV. The result stored before is
  dropped; if you set a limit and chose your models by the comparison, run it again.
- Learning leaves out an hour with a full battery behind an inverter's output limit when the battery's power sensor has no
  value for it. Such hours, for example from before the sensor existed, counted as uncut and could lower the learned
  efficiency or look like shade.
- After a restart of Home Assistant the battery and surplus sensors are there seconds after the battery's level can be
  read, no longer only with the next update (up to 30 minutes).
- The planning entities of a flexible consumer that was deleted or is no longer flexible are removed, also those left
  behind earlier. If it becomes flexible again, they are created anew, without names you gave them.
- Replacing a device: a new sensor can be chosen for one old sensor only. Choosing it twice would have counted its power
  twice, and the swap could not be undone.
- *Day* tab: paging quickly through the days no longer shows an earlier day's answer under the newer date.
- An incomplete answer of the weather archive no longer deletes hours that are already stored.
- *Load rest of today*: the attributes `base` and `consumers` count only what is left of the running hour, as the value
  does, so they add up to it. `hourly` still holds the running hour as a whole.
- A consumer changed between fixed and flexible or to another kind, and a changed day-type entity, are learned again at
  once. Until now the learned run of a consumer that became flexible, the model of a temperature-controlled one and the
  backtest waited for the nightly learning run.

## [0.17.0b4] - 2027-01-02

### Changed
- The rule for low cloud in the dark season (0.17.0b2) now sets in gradually: nothing changes up to 60 % low cloud, and
  from there to 100 % the irradiance is lowered more and more, down to 30 % of the clear sky. Until now it applied in full
  from 80 %, so *Expected today* and *Forecast tomorrow* could jump when new weather data moved a few hours across that
  limit. In a test at 13 weather stations, large jumps of the day's irradiance from one weather run to the next became half
  as frequent. The forecast is about as accurate as before, slightly better in the north of Germany. The verdict in
  *Diagnostics* starts anew: until the next nightly learning run the rule is on, also where it was switched off, and that
  run judges it as if for the first time.

### Fixed
- Rule for closed low cloud: *Diagnostics* also says when a rule that was switched off comes on again (below 50 %). If you
  switch the satellite off, the last verdict holds, so a rule that was already off stays off; the notes for 0.17.0b3 said
  it always stays on. (This update resets the verdict once, see above.)

## [0.17.0b3] - 2027-01-01

### Added
- Noxcast checks by itself whether the rule for closed low cloud (0.17.0b2) helps at your place. The nightly learning run
  compares the archived forecasts with and without the rule against the satellite and switches the rule off where it
  clearly does harm, and on again when that is gone. The first verdict needs 45 days of the dark season; until then,
  and without the satellite, the rule stays on. *Diagnostics* in the panel, which administrators see, shows the state
  and both errors.

## [0.17.0b2] - 2027-01-01

### Changed
- Dull days are no longer forecast quite as bright. When the weather models expect a closed deck of low cloud (80 % and
  more) in the dark season, Noxcast now counts with at most 30 % of the clear-sky irradiance, because the models report
  too much light there. In Germany this applies from mid or end of October to February, longer in the north. At 13
  stations of the German weather service the daily error of the irradiance in November and December 2026, the months the
  rule was set on, falls from 32 to 28 %; for January to March hardly anything changes. The day view names the hours
  concerned.

## [0.17.0b1] - 2027-01-01

### Breaking
- *Forecast today* is now the forecast from the evening before: the last *Forecast tomorrow* before midnight, unchanged
  all day. It used to follow the weather until 06:00 and was fixed then, while past days were compared with the forecast
  from the evening before, so the deviation of a day changed at midnight. If an automation reads *Forecast today* to plan
  the day, switch it to *Expected today* or *Expected remaining today*, which always use the latest weather. The entity
  IDs stay the same; the attribute `fixed_at` now says when that forecast was made, normally shortly before midnight.

### Changed
- Day view, cards and overview compare today with the forecast from the evening before, as they do for past days. What
  newer weather data and the nightly learning run changed since is a step of its own in the day view (*Newer data*). An
  array without such a forecast, just added or in a new installation, keeps its first forecast of the day.
- The weather card with `pv_today: forecast` shows the forecast from the evening before as today's yield, like the sensor
  *Forecast today*.

### Fixed
- When the weather source could not be reached for more than a day, the day view and the overview had no running forecast
  for the hours before its first answer on the new day.
- Day view: the weather strip no longer shows "Clearness NaN %" in an hour at the edge of the day.

### Removed
- *Prediction and reality* in the *Battery & surplus* tab. It compared the morning's times for full and empty with the
  measured level, but could not tell whether the weather, the load or the battery caused a miss. What *Battery full at*
  and *Battery empty at* showed in the morning is in the history of these sensors in Home Assistant.

## [0.16.0] - 2027-01-01

All changes since 0.15.1: the pre-releases 0.16.0b1 and 0.16.0b2 (their single steps are listed below). Arrays with a
single power sensor learn shade better, and the energy dashboard shows the forecast of past days too.

### Added
- The energy dashboard of Home Assistant shows the forecast line for past days too, as far back as Noxcast has archived
  forecasts (up to 400 days). Past days show the forecast from the evening before, today and the coming days the current
  one. So the line of a day can change after midnight.

### Changed
- PV arrays with a single power sensor learn shade better where a shadow edge passes over the modules, such as that of a
  house corner or a tree. Such hours were mostly left out because their power varies like under passing clouds, and the
  forecast stayed too high there. Tested on one installation with the shade of houses: the daily error of a roof fell
  from about 11 to 9–10 %, that of a balcony stayed at about 6 %. How much it helps with trees is still open. In return,
  a cut tree shows somewhat more slowly at such shadow edges. Shade at low sun (below 20°, in Central Europe all day in
  midwinter) is learned as before. It needs the *Satellite filter for clear hours* and takes effect with the next nightly
  learning run. Arrays with several power sensors stay as they are (#480).

### Fixed
- An API key entered under *Weather and learning sources* is no longer sent to both the temperature and the satellite
  archive. Each archive has its own key now, sent only there. An existing key moves to the archive whose address you
  changed. If you changed both addresses or neither, both archives keep it: if they belong to different providers,
  remove the key where it does not belong, and renew it if the other provider should not know it. Without a key nothing
  changes.

## [0.16.0b2] - 2027-01-01

### Added
- The energy dashboard of Home Assistant shows the forecast line for past days too, as far back as Noxcast has archived
  forecasts (up to 400 days). Past days show the forecast from the evening before, today and the coming days the current
  one. So the line of a day can change after midnight.

### Fixed
- An API key entered under *Weather and learning sources* is no longer sent to both the temperature and the satellite
  archive. Each archive has its own key now, sent only there. An existing key moves to the archive whose address you
  changed. If you changed both addresses or neither, both archives keep it: if they belong to different providers,
  remove the key where it does not belong. Without a key nothing changes.

## [0.16.0b1] - 2026-12-28

### Changed
- PV arrays with a single power sensor learn shade better where a shadow edge passes over the modules, such as that of a
  house corner or a tree. Such hours were mostly left out because their power varies like under passing clouds, and the
  forecast stayed too high there. Tested on one installation with the shade of houses: the daily error of a roof fell
  from about 11 to about 9 %, that of a balcony stayed at about 6 %. How much it helps with trees is still open. Shade at
  low sun (below 20°, in Central Europe all day in midwinter) is learned as before. It needs the *Satellite filter for
  clear hours* and takes effect with the next nightly learning run. Arrays with several power sensors stay as they are
  (#480).

## [0.15.1] - 2026-12-28

### Fixed
- The nightly learning run is no longer skipped because a weather archive fails to answer once. After a server error, a
  timeout or a lost connection it asks up to twice more, 30 to 60 seconds apart. A learning run can therefore take a few
  minutes longer during an outage (#476).
- An outage of the temperature archive no longer leaves gaps in the snowfall of past hours. Gaps from earlier
  versions that are older than two weeks are not filled.

## [0.15.0] - 2026-12-27

All changes since 0.14.0: the pre-releases 0.15.0b1 and 0.15.0b2 (their single steps are listed below). Noxcast can be
set up for several sites in one Home Assistant, and *Learned* shows what each array has reached and what is still
missing until its efficiency is reliable.

### Added
- Several sites in one Home Assistant, such as a home and a holiday home: add Noxcast once more and give the new site its
  name and location. Each site has its own weather, household, systems, batteries, learned values, entities and repairs.
  The panel then offers a choice of the site, the cards have the setting *Site*, and the services
  `noxcast.exclude_period` and `noxcast.relearn` can be limited to one. With a single site none of this shows. Before
  going back to an older version, remove the further sites: it would compute them for the Home Assistant location.

### Changed
- While the efficiency of an array is still provisional, *Learned* shows what is reached and what is still missing:
  days, hours and clear hours, each with its own bar. The number of clear hours is new; it appears after the first
  learning run following the update. If no clear hours can be added, the page says why: the satellite filter is off,
  its archive does not answer, satellite values are missing or the sun is too low. How far the shading map has grown
  has its own bar.
- *Learn again now* is called *Start a learning run now* and has moved to the end of the page. The text next to it says
  what it does: it evaluates the stored history again, just as every night, and deletes nothing.

## [0.15.0b2] - 2026-12-27

### Changed
- While the efficiency of an array is still provisional, *Learned* shows what is reached and what is still missing:
  days, hours and clear hours, each with its own bar. The number of clear hours is new; it appears after the first
  learning run following the update. If no clear hours can be added, the page says why: the satellite filter is off,
  its archive does not answer, satellite values are missing or the sun is too low. How far the shading map has grown
  has its own bar.
- *Learn again now* is called *Start a learning run now* and has moved to the end of the page. The text next to it says
  what it does: it evaluates the stored history again, just as every night, and deletes nothing.

## [0.15.0b1] - 2026-12-24

### Added
- Several sites in one Home Assistant, such as a home and a holiday home: add Noxcast once more and give the new site its
  name and location. Each site has its own weather, household, systems, batteries, learned values, entities and repairs.
  The panel then offers a choice of the site, the cards have the setting *Site*, and the services
  `noxcast.exclude_period` and `noxcast.relearn` can be limited to one. With a single site nothing changes. Before
  going back to an older version, remove the further sites: it would compute them for the Home Assistant location.

## [0.14.0] - 2026-12-23

What Noxcast shows as measured is now always measured, also when a sensor fails: the forecast no longer fills gaps, the
sensors that still work keep counting, and the array with missing measurements is named.

### Changed
- *Expected today* (entities, overview, card and day page) counts past hours only as measured: an hour without a
  measurement counts as zero, no longer with its forecast. The forecast fills only the hours still ahead. After a
  sensor outage the value is therefore lower than before, and the deviation on the day page includes the outage. Only
  the hour that just ended keeps its forecast for up to 15 minutes, until Home Assistant has its statistics, and all
  past hours keep it if the statistics cannot be read at all.
- When measurements of an array are missing today, overview, card and day page name the array.

### Fixed
- Overview: the chart of today drew the forecast as *Actual* in hours without a measurement, while *So far* stayed
  empty. Now only what was measured is drawn and counted as actual, also when a sensor fails: *So far* and the curve
  both show the sum of the sensors that have values. The comparison with the morning forecast takes only the arrays
  measured completely, so a failed sensor does not read as a dull day, and names the compared energy if it is less
  than *So far*.
- Card: *Actual* no longer shows "–" when only one array has no measurements, and the curve no longer bridges hours
  that were not measured. After production, the percentage takes only the arrays measured completely.
- Day page: hours without a measurement are no longer drawn as measured, the running hour is drawn pale as expected,
  and *Actual so far*, the steps of an hour and the energy paths of today count the sensors that have values.

## [0.13.0] - 2026-12-22

All changes since 0.12.0: the pre-releases 0.12.1b1 and 0.13.0b1 (their single steps are listed below). The card can
show the coming night with planned grid charging and discharge pauses, and the clear-sky line of card and overview no
longer includes the learned shade.

### Added
- Card: the time range *Day and the coming night* (`range: day_night`) runs on through the coming night until
  tomorrow's production starts, so planned grid charging and discharge pauses of the night and the level they lead to
  are in view. Today's PV stays the main part of the chart.

### Changed
- Card and overview: the clear-sky line, the top of the card's scale and the overview's clear-sky figures are now
  clear sky without the learned shade. Before, they included the shade, so on a morning in shade the hatched shade
  loss of the card could rise above the line. Now the gap from the line to the hatching is the clouds and the hatching
  is the shade. The weather card's bar stays the share of clear sky with shade, so a cloudless day still fills it.

### Fixed
- Card: the values of house-load peaks above the scale no longer overlap each other, the moon of the night or the card
  edge; a value without room stays in the tooltip.

## [0.13.0b1] - 2026-12-20

### Added
- Card: the time range *Day and the coming night* (`range: day_night`) runs on through the coming night until
  tomorrow's production starts, so planned grid charging and discharge pauses of the night and the level they lead to
  are in view. Today's PV stays the main part of the chart.

## [0.12.1b1] - 2026-12-20

### Changed
- Card and overview: the clear-sky line, the top of the card's scale and the overview's clear-sky figures are now
  clear sky without the learned shade. Before, they included the shade, so on a morning in shade the hatched shade
  loss of the card could rise above the line. Now the gap from the line to the hatching is the clouds and the hatching
  is the shade. The weather card's bar stays the share of clear sky with shade, so a cloudless day still fills it.

### Fixed
- Card: the values of house-load peaks above the scale no longer overlap each other, the moon of the night or the card
  edge; a value without room stays in the tooltip.

## [0.12.0] - 2026-12-18

### Added
- Card: the option *Scale of the chart* (`y_axis`) sets the top of the day chart: today's clear-sky output (new
  default), the installed peak power (as before) or the day's highest PV value. Clear sky shows as a dotted line, as
  in the overview, and can be hidden with *Clear sky as a line* (`show_clear`).

### Changed
- Card: the day chart no longer ends at the installed peak power but at today's clear-sky output, so low winter days
  are readable. To keep the old scale, set *Scale of the chart* to *Peak power of the system* (`y_axis: peak`).

### Fixed
- An hour without light no longer counts as an hour with a full battery. When an automation lowered the battery's
  charge limit at night, forecast accuracy marked that day as "Battery full" and left it out of the check of the
  P10–P90 range, although nothing could be curtailed in the dark. Days archived before are read the same way.

## [0.11.0] - 2026-12-18

All changes since 0.10.0: the pre-releases 0.11.0b1 to 0.11.0b4 (their single steps are listed below). The battery
forecast can count with an automation's plan of grid charging and discharge pauses, the forecast takes snow on the
modules into account from the first snowfall on, and the accuracy view marks days whose actual value the sun did not
decide. Every array relearns once at the first start after the update.

### Added
- Battery plan: an automation that charges the battery from the grid (e.g. at night on a dynamic tariff) or holds it
  from discharging in cheap hours can tell Noxcast so. Select an entity under the battery's *Plan* whose attribute
  `plan` lists the windows (`start`, `end`, `mode` `charge` or `hold`, for `charge` optionally `power_w` and
  `target_soc`). Noxcast still controls nothing: it shows the state of charge to expect with the plan in the card
  (windows as bands, the level without plan dotted beside it), in the *Battery & surplus* tab and in three new
  entities, *Battery lowest level with plan (48 h)*, *Planned grid charging (48 h)* and *Battery empty at (with
  plan)*. All existing battery entities stay without the plan, so an automation that decides on them does not see its
  own charge. A plan that cannot be read is left out and reported under Repairs.
- The battery review keeps each day's plan and compares the measured level with the prediction with plan.
- An array that has seen snow but not yet learned how fast snow slides off it says so on its page, and the breakdown
  of a day with snow forecast or still lying names such arrays: their forecast uses the standard value for glass
  modules until two snowfalls with satellite values show the array clearing. An installation without snow sees
  neither note.
- Forecast accuracy marks days with snow on the modules, days on which the system delivered almost nothing (a sensor
  outage or a very dark day) and days with hours at a full battery. Next to the daily error over all days it shows
  the daily error without the snow and no-output days and without the full-battery hours, whenever a day in the
  period is marked. The daily error itself still counts every day.

### Changed
- The forecast takes snow on the modules into account from the first snowfall on, no longer only on arrays that
  have learned it: after a day with at least 1 cm of snow the modules count as covered, and the snow slides off
  hour by hour once it is warm enough, by the model of Marion et al. that pvlib and other forecasts use; a thaw
  melts what is left. Snow of the past seven days counts, not only of yesterday. Where the weather has no snow lying
  on the ground, the modules count as free. What an array learns from snowfalls it cleared from is how fast snow
  slides off it; until then the standard value for glass modules applies. A snowfall that a thaw ended, often
  overnight, counts too when the array delivers as free modules in the first bright hour after it, so arrays with
  few bright hours, such as roofs facing north, can learn it as well. The learned state is relearned once at the
  first start.

## [0.11.0b4] - 2026-12-18

### Added
- Forecast accuracy marks days with snow on the modules, days on which the system delivered almost nothing (a sensor
  outage or a very dark day) and days with hours at a full battery. Next to the daily error over all days it shows
  the daily error without the snow and no-output days and without the full-battery hours, whenever a day in the
  period is marked. The daily error itself still counts every day.

## [0.11.0b3] - 2026-12-14

### Changed
- The forecast takes snow on the modules into account from the first snowfall on, no longer only on arrays that
  have learned it: after a day with at least 1 cm of snow the modules count as covered, and the snow slides off
  hour by hour once it is warm enough, by the model of Marion et al. that pvlib and other forecasts use; a thaw
  melts what is left. Snow of the past seven days counts, not only of yesterday. Where the
  weather has no snow lying on the ground, the modules count as free. What an array learns from snowfalls it
  cleared from is now how fast snow slides off it; until then the standard value for glass modules applies. The
  learned state is relearned once at the first start.

## [0.11.0b2] - 2026-12-14

### Added
- An array that has seen snow but not yet learned how snow lies on it says so on its page: the forecast takes snow
  into account only after two snowfalls with satellite values from which the array visibly cleared, and until then
  leaves it out. The breakdown of a day with snow forecast or still lying names the arrays whose forecast leaves
  snow out for this reason. An installation without snow sees neither note.

### Changed
- Snow is learned also from a snowfall that a thaw ended, often overnight, when the array delivers as free modules
  in the first bright hour after it. Arrays with few bright hours, such as roofs facing north, could hardly learn
  snow before.

## [0.11.0b1] - 2026-12-14

### Added
- Battery plan: an automation that charges the battery from the grid (e.g. at night on a dynamic tariff) or holds it
  from discharging in cheap hours can tell Noxcast so. Select an entity under the battery's *Plan* whose attribute
  `plan` lists the windows (`start`, `end`, `mode` `charge` or `hold`, for `charge` optionally `power_w` and
  `target_soc`). Noxcast still controls nothing: it shows the state of charge to expect with the plan in the card
  (windows as bands, the level without plan dotted beside it), in the *Battery & surplus* tab and in three new
  entities, *Battery lowest level with plan (48 h)*, *Planned grid charging (48 h)* and *Battery empty at (with
  plan)*. All existing battery entities stay without the plan, so an automation that decides on them does not see its
  own charge. A plan that cannot be read is left out and reported under Repairs.
- The battery review keeps each day's plan and compares the measured level with the prediction with plan.

## [0.10.0] - 2026-12-13

All changes since 0.9.0: the pre-releases 0.9.1b1 and 0.10.0b1 to 0.10.0b5 (their single steps are listed in
[CHANGELOG.md](https://github.com/TelosNox/noxcast/blob/main/CHANGELOG.md)). Learning tells PV that a system held
back or a full battery cut better apart from shade: a full battery, a system that follows the house load or a feed-in
limit, a battery limit that changed over time and gaps in the grid sensor are judged hour by hour. The satellite
filter is on for every installation, clear 5-minute periods prove cells of the shading map free, and the day view's
groups get real charts. Where the satellite filter was off, every array learns once more from its history right
after the update; elsewhere what was learned stays.

### Breaking
- The satellite filter is on by default, and the update switches it on for every existing installation, also where
  it was switched off on purpose. Without it, learning estimates the efficiency from all hours, where bright cloud
  edges lift it: on the installation Noxcast is developed on, the daily error of the forecast more than doubled
  without it. With it, Noxcast also learns sky view, direction factor and temperature coefficient, and splits the
  forecast error into weather and model. Where it was off, every array learns once more from its history right
  after the update, as when the option is switched by hand; this takes a few minutes, and the forecast uses typical
  values until then. Learning now also needs the satellite archive (satellite-api.open-meteo.com): when it cannot be
  reached, the nightly learning run is skipped for up to three nights, then goes on without it. **What to do:** if
  you had switched the filter off because the satellite archive cannot be reached from your installation, or because
  satellite and installation agree poorly, switch it off again in the options. *Learned* now points out when the
  satellite agreement is below 0.8, the one case where switching it off is worth a try. Without the filter, the
  efficiency stays provisional and is not reported as a configuration error.

### Added
- A repair asks for the grid power sensor where a system may hold PV back without it being visible otherwise: it
  follows the house load or zero export without a battery, or follows the feed-in limit. Without the sensor, the hours
  in which it held PV back may be learned as shade.
- A repair says when the grid power sensor has given no long-term statistics for days (no state class, excluded from
  the recorder, or stopped): learning then cannot tell when a system held PV back or a full battery cut it, and
  those hours count only as "at least this much" or stay out.

### Changed
- A full battery no longer takes hours out of learning where the rest of the PV could go out. With *Full power*,
  free feed-in and no output limit, a hybrid inverter keeps feeding in when its battery is full, so these hours, often
  the brightest ones, now count again. Under zero export, *Never feeds in* or *Self-consumption* an hour stays out
  only when the household stopped importing, under a feed-in limit only when the export reached it (both need the
  grid sensor), and at an output limit it counts as "at least this much" (this needs the power sensor of every
  battery below it). Without these sensors every hour with a full battery stays out as before. The *Installation*
  tab shows "exact" for a battery with nothing after it.
- The description of the feed-in rule says where a limit belongs: the household's rule holds at the grid
  connection, so the house's own use does not count against it; a limit set fixed in the inverter (for example 60 %
  of the modules) goes in as the output limit of its system.
- The groups in the panel's day view get real charts instead of thin lines: hour axis and scale, the reference
  forecast dashed, a click on an hour chooses it as in the main chart. *All* shows all groups on one scale; choosing
  a group shows it large with its own scale and its shade and reflection times. The choice also sets the waterfall
  below, which now spans the full width.
- The forecast archive also keeps the forecast low cloud cover of each hour, for a later check of the dull days that
  come out far darker than forecast. Forecasts and learning do not change.

### Fixed
- A system with *Full power* that follows the household's zero export, without the deviation *Feeds the rest in
  anyway*, holds its output at the house load. Learning now treats it like *Self-consumption*: without a battery,
  hours in which the household stopped importing count as "at least this much" (with the grid sensor); with one,
  hours in which the battery charged at its maximum power count so, and full hours are judged by the grid import.
  Before, such held-back hours could be learned as shade.
- With the grid sensor, an hour without a grid value (a gap in its statistics, or before it was recorded) now counts
  as "at least this much" for a system that follows the load without a battery. Under a feed-in limit it counts so
  in learning only where the PV of the arrays could have reached the limit; below that the export cannot have, and
  the hour stays exact (a battery that discharges into the grid is not counted). Before, such hours were learned as
  exact, and PV held back in them could be learned as shade. The hour table names them *no grid value*.
- A battery whose upper limit comes from an entity (for example a charge limit an automation lowers to 80 % in
  summer) was judged full by today's limit for the whole history. Hours in which it was full at an earlier, lower
  limit and curtailed PV could be learned as shade. Noxcast now records each change of that limit, starting from the
  states the recorder still holds, and judges each past hour by the limit that held then, also today's hours in the
  correction during the day. Hours before the oldest known value go by that value. The diagnostics list the
  recorded limits.
- The shading map could show shade where the panels measured full sun: cells that the sun crosses just before a
  shadow edge were darkened from their neighbours, because hours with a shadow edge are not used for learning. Clear
  5-minute periods now prove such cells free: where a clear period measured more direct light than the map lets
  through, learning raises the cell to what was measured. It needs a quarter of the cell's clear periods, at least
  two, to agree, and never darkens a cell this way. Where recent periods or hours show a cell darker than before (a
  grown tree, a new awning), only the light of the last two months counts. The shadows the measurements confirm stay.
  It uses the 5-minute values Noxcast has kept since its installation, so it takes effect as clear periods come in.
- An efficiency above 105 % is reported as a configuration error, with a repair issue and the *Check* badge, only
  once learning has at least 14 days, 100 hours and 50 clear hours checked against the satellite. Before that, few
  and cloudy days can lift the learned efficiency above 100 % although peak power and orientation are right: the
  panel now marks such an efficiency as provisional and explains the value without asking to check the
  configuration. The learning status names the clear hours as part of what makes the efficiency reliable.
- A weather archive that cannot be fetched no longer stops learning for good. The history of the temperature and
  satellite archives is fetched in pieces of 120 days and what arrived is kept, so a slow connection that timed out
  on two years in one request now fills the copy over a few nights. If an archive gives nothing for three nights in
  a row (learning again by hand in between does not count), learning goes on with what the local copy holds, or
  without the archive if it holds nothing yet, instead of keeping the old learned values forever. The diagnostics
  show the archive's error and up to which day learning used it.
- With a battery, flexible consumers showed a PV share in the evening without any PV: a run started at 19:44 showed
  10 to 17 % as *PV share now* and *Best window today*, and the best window always began at the next quarter hour.
  Both now count the run in the quarter hours it really runs, so without PV the share is 0 %.
- Between midnight and the nightly learning run (01:30), the previous day showed 0 kWh measured in the day view.
  It now keeps the values measured during the day until the nightly run replaces them.
- The data quality view warned that statistics were only partly there for sensors added in the last 30 days, for
  example "only 41 %" for a sensor running since 12 days. Their share now counts from the sensor's first hour, so a
  new sensor with all its hours shows 100 %.

## [0.10.0b5] - 2026-12-12

### Added
- A repair says when the grid power sensor has given no long-term statistics for days (no state class, excluded from
  the recorder, or stopped): learning then cannot tell when a system held PV back or a full battery cut it, and
  those hours count only as "at least this much" or stay out.
- A repair asks for the grid power sensor where a system may hold PV back without it being visible otherwise: it
  follows the house load or zero export without a battery, or follows the feed-in limit. Without the sensor, the hours
  in which it held PV back may be learned as shade.

### Changed
- The description of the feed-in rule says where a limit belongs: the household's rule holds at the grid
  connection, so the house's own use does not count against it; a limit set fixed in the inverter (for example 60 %
  of the modules) goes in as the output limit of its system.

### Fixed
- With a battery, flexible consumers showed a PV share in the evening without any PV: a run started at 19:44 showed
  10 to 17 % as *PV share now* and *Best window today*, and the best window always began at the next quarter hour.
  Both now count the run in the quarter hours it really runs, so without PV the share is 0 %.
- A battery whose upper limit comes from an entity (for example a charge limit an automation lowers to 80 % in
  summer) was judged full by today's limit for the whole history. Hours in which it was full at an earlier, lower
  limit and curtailed PV could be learned as shade. Noxcast now records each change of that limit, starting from the
  states the recorder still holds, and judges each past hour by the limit that held then, also today's hours in the
  correction during the day. Hours before the oldest known value go by that value. The diagnostics list the
  recorded limits.
- With the grid sensor, an hour without a grid value (a gap in its statistics, or before it was recorded) now counts
  as "at least this much" for a system that follows the load without a battery, as it already did for a full
  battery. Under a feed-in limit it counts so in learning only where the PV of the arrays could have reached the
  limit; below that the export cannot have, and the hour stays exact (a battery that discharges into the grid is
  not counted). Before, such hours were learned as exact, and PV held back in them could be
  learned as shade. The hour table names them *no grid value*.

## [0.10.0b4] - 2026-12-06

### Changed
- A full battery no longer takes hours out of learning where the rest of the PV could go out. With *Full power*,
  free feed-in and no output limit, a hybrid inverter keeps feeding in when its battery is full, so these hours, often
  the brightest ones, now count again. Under zero export, *Never feeds in* or *Self-consumption* an hour stays out
  only when the household stopped importing, under a feed-in limit only when the export reached it (both need the
  grid sensor), and at an output limit it counts as "at least this much" (this needs the power sensor of every
  battery below it). Without these sensors every hour with a full battery
  stays out as before. The *Installation* tab shows "exact" for a battery with nothing after it.

### Fixed
- A system with *Full power* that follows the household's zero export, without the deviation *Feeds the rest in
  anyway*, holds its output at the house load. Learning now treats it like *Self-consumption*: without a battery,
  hours in which the household stopped importing count as "at least this much" (with the grid sensor); with one,
  hours in which the battery charged at its maximum power count so, and full hours are judged by the grid import. Before, such held-back hours could be learned as shade.

## [0.10.0b3] - 2026-12-05

### Fixed
- Between midnight and the nightly learning run (01:30), the previous day showed 0 kWh measured in the day view.
  It now keeps the values measured during the day until the nightly run replaces them.
- The shading map could show shade where the panels measured full sun: cells that the sun crosses just before a
  shadow edge were darkened from their neighbours, because hours with a shadow edge are not used for learning. Clear
  5-minute periods now prove such cells free: where a clear period measured more direct light than the map lets
  through, learning raises the cell to what was measured. It needs a quarter of the cell's clear periods, at least
  two, to agree, and never darkens a cell this way. Where recent periods or hours show a cell darker than before (a
  grown tree, a new awning), only the light of the last two months counts. The shadows the measurements confirm stay.
  It uses the 5-minute values Noxcast has kept since its installation, so it takes effect as clear periods come in.

## [0.10.0b2] - 2026-11-29

### Added
- *Learned* points out when the satellite agrees poorly with an array (satellite agreement below 0.8), the one case
  where switching the satellite filter off is worth a try.

### Changed
- The satellite filter is on by default, and the update switches it on for every existing installation, also where
  it was switched off on purpose. Without it, learning estimates the efficiency from all hours, where bright cloud
  edges lift it: on the installation Noxcast is developed on, the daily error of the forecast more than doubled
  without it. With it, Noxcast also learns sky view, direction factor and temperature coefficient, and splits the
  forecast error into weather and model. Switch it off again only if *Learned* says that
  satellite and installation agree poorly (satellite agreement sensor below 0.8). Where it was off, every array
  learns once more from its history right after the update, as when the option is switched by hand; this takes a
  few minutes, and the forecast uses typical values until then. Learning now also needs the satellite archive
  (satellite-api.open-meteo.com): when it cannot be reached, that night's learning run is skipped and the previous
  learned values stay.

### Fixed
- An efficiency above 105 % is reported as a configuration error, with a repair issue and the *Check* badge, only
  once learning has at least 14 days, 100 hours and 50 clear hours checked against the satellite. Before that, few
  and cloudy days can lift the learned efficiency above 100 % although peak power and orientation are right: the
  panel now marks such an efficiency as provisional and explains the value without asking to check the
  configuration. The learning status names the clear hours as part of what makes the efficiency reliable.
  Without the satellite filter in the options, the efficiency stays provisional and is no longer reported as a
  configuration error.
- A weather archive that cannot be fetched no longer stops learning for good. The history of the temperature and
  satellite archives is fetched in pieces of 120 days and what arrived is kept, so a slow connection that timed out
  on two years in one request now fills the copy over a few nights. If an archive gives nothing for three nights in
  a row (learning again by hand in between does not count), learning goes on with what the local copy holds, or
  without the archive if it holds nothing yet, instead of keeping the old learned values forever. The diagnostics
  show the archive's error and up to which day learning used it.

## [0.10.0b1] - 2026-11-28

### Changed
- The groups in the panel's day view get real charts instead of thin lines: hour axis and scale, the reference
  forecast dashed, a click on an hour chooses it as in the main chart. *All* shows all groups on one
  scale; choosing a group shows it large with its own scale and its shade and reflection times. The choice also sets
  the waterfall below, which now spans the full width.

## [0.9.1b1] - 2026-11-27

### Changed
- The forecast archive also keeps the forecast low cloud cover of each hour. It allows a later check whether a closed
  low cloud deck marks the dull days that come out far darker than forecast. Forecasts and learning do not change.

## [0.9.0] - 2026-11-26

All changes since 0.8.0: the pre-releases 0.9.0b1 and 0.9.0b2 (their single steps are listed in
[CHANGELOG.md](https://github.com/TelosNox/noxcast/blob/main/CHANGELOG.md)). The day card takes on the look of the
sidebar panel. Nothing changes in learning or stored data.

### Changed
- The day card takes on the look of the sidebar panel: stronger colours with one hue per role (PV glows from orange
  to sun yellow, battery green, grid cyan, home violet in its figure and icon), soft gradients in the chart, a dotted
  scale and the numbers of the day as labelled figures with the actual in the Noxcast gradient. The house load is
  drawn quietly, as a thin, translucent violet line with only a hint of colour where it is above PV, so the PV
  forecast and yield stay in front. The gradient frame stays with `look: noxcast`.

## [0.9.0b2] - 2026-11-26

### Changed
- The day card draws the house load more quietly: a thin, translucent violet line and only a hint of colour where the
  load is above PV, so the PV forecast and yield stay in front.

## [0.9.0b1] - 2026-11-26

### Changed
- The day card takes on the look of the sidebar panel: stronger colours with one hue per role (PV glows from orange
  to sun yellow, battery green, grid cyan, home violet in its figure, icon and load line), soft gradients in the
  chart, a dotted scale and the numbers of the day as labelled figures with the actual in the Noxcast gradient. The
  gradient frame stays with `look: noxcast`.

## [0.8.0] - 2026-11-26

All changes since 0.7.0: the pre-releases 0.8.0b1, 0.8.0b2 and 0.8.0b3 (their single steps are listed in
[CHANGELOG.md](https://github.com/TelosNox/noxcast/blob/main/CHANGELOG.md)). Snow and the battery's real capacity
are learned, the battery forecast runs in quarter hours, a past day explains why it deviated, balcony systems without
a house meter get a fixed base load, and the sidebar panel starts simple. From the next nightly learning run on,
learning changes for installations with a three-phase device under an output limit per phase, and batteries with a
power sensor use their learned capacity.

### Added
- Snow in the forecast, only where learned: an array that cleared from at least two snowfalls in its history
  (with the satellite archive) has shown how long snow lies on it and what it still delivers. When the weather
  forecasts snow (or it fell the evening before), its forecast follows that until it thaws; the hour's waterfall
  shows the *Snow* step and the *Learned* tab what was learned. Arrays without such a history forecast as before.
- Batteries with a power sensor learn every night the capacity and round-trip efficiency they show from their
  level and power of the last 120 days. The forecast uses the learned capacity instead of the entered one (an aged
  battery holds less than its label); an entered efficiency stays. After a change of the battery's capacity or
  sensors only runs since then count. The *Battery & surplus* tab shows both.
- Balcony systems without a meter for the whole house: the household setting *Fixed base load* (W) stands in for
  the house load sensor. The battery forecast, the surplus sensors and the planner of flexible consumers then work
  with this load in every hour, plus a consumer with its own sensor while it runs. A flexible consumer's run (power
  and length) is learned from its own sensor where none is entered, and its *Start now* switch exists as with a house
  load. A measured house load wins and is learned as before; the load forecast sensors carry the entered value in
  `fixed_w`.
- The *Day* tab explains for a past day (and each of its hours) why the actual value differed from the forecast, in
  parts that add up to the difference: *Weather measured* (the model on the satellite irradiance against the
  forecast), *Shade missed* (hours behind learned shade), *Limited* (hours with a full battery, a charge ceiling or
  a fixed power limit) and *Model* (the rest). Hours without satellite values stay *Not split*. It needs the
  satellite filter, and works for past days already in the archive.
- Three blueprints for notifications on your phone, to import from the README: *Battery full early* (in the
  morning, when surplus will be lost today), *Battery empty tonight* (in the evening, with the time) and *Good time
  to start* (when *Start now* of a flexible consumer turns on, once a day). Noxcast still controls nothing.
- For tariff and charge planners: the total forecast sensors with a range (*Expected today*, *Expected remaining
  today*, *Forecast tomorrow*, *Forecast day after*) carry `hourly_p10` and `hourly_p90`, the range of each hour from
  the running hour on. *Battery lowest level (48 h)* carries `grid_hourly` and `fed_in_hourly`: per hour of the
  48-hour outlook the energy expected from and into the grid. The Predbat example in the README now fills
  `pv_estimate10` / `pv_estimate90` from them.
- New sensor *Grid energy until charge start* (with batteries): the energy the battery is expected not to cover
  until the PV takes over again, and in `missing_soc` the percent points of charge that would cover it, for
  planning a cheap charge from the grid.

### Changed
- The battery forecast runs in quarter hours: within each hour the PV follows its 15-minute forecast, so a
  battery that gets full at 11:40 is full then, not spread over the hour, and the battery's level is drawn per
  quarter hour. *Battery full at*, *Battery empty at*, the lost surplus and the windows of flexible consumers shift a
  little. Results stay per hour. *As planned* on the *Battery & surplus* page computes the same way, so its times for
  full and empty match the card and the overview.
- A *three-phase* device under an output limit that holds per phase now counts at the phase limits: it feeds a third
  of its output into each phase, so it shares each phase's limit with the devices on that phase, and devices that
  are all three-phase share three times the limit. Without a battery this caps the PV forecast, and learning counts
  hours in which a phase reached its limit as "at least this much" instead of learning the cut as shade; with a
  battery the battery forecast bounds a three-phase device by three times the limit. Until now such a device was
  left out of the phase limits. A device without a phase still is; the *Installation* tab shows that as
  simplified. From the next nightly learning run on, learning changes for such installations.
- The sidebar panel starts simple: *Overview*, *Day*, *Battery & surplus* and *Installation*. The new *Details*
  switch in its header shows *Learned*, *Forecast accuracy*, *Load* and *Diagnostics* again; each browser remembers
  it, and a link from the overview into one of those tabs switches it on.
- Every chart draws its lines as the same smooth curve that never overshoots a value: also the battery chart, the
  groups on the day page, the hourly course of the forecast accuracy, the load profile, the efficiency per month and
  the hours of a learning check. PV curves on the overview, the day page and the battery chart rise from zero where
  production begins, as on the dashboard card, so the same day has the same shape everywhere. The battery chart
  shows PV and load as curves through the hourly means instead of steps. An hour without a measured value in the
  hourly course of the forecast accuracy breaks the line there instead of drawing it down to zero.

### Fixed
- *Surplus rest of today* also exists without a battery, as long as the house load is set up: the PV above the
  load for the rest of today, with what of it goes into the grid (`fed_in`) and what the feed-in rule curtails
  (`curtailed`). Until now a household with a large PV but no battery got no surplus forecast at all.
- With a battery, *Best window*, *PV share now* and *Start now* of flexible consumers count what a run takes from
  the battery. Until now every watt of PV above the load counted as free, also the part that would have charged the
  battery, so a run at noon could show 90 % from PV and still cost grid energy in the night. Now the battery
  simulation runs with and without the run: a run on a day the battery does not get full shows the energy it takes
  from the night, and a run before the battery gets full anyway (also early in the morning, from the battery) counts
  as free. Tomorrow's window now also prefers the hours in which surplus would be lost, as today's does.
- The day card's *Actual* value counts measured energy only. It no longer shows energy before the modules deliver
  any, and no longer drops when an hour ends: the running hour counted part of its forecast until now. The value
  follows Noxcast's half-hourly update, and shows – while no measurement is available.
- The day card's solid area up to now shows measured power only. It no longer rises before the modules deliver
  anything: its last point was the running hour's expected value; it now ends at the measured part of that hour.
- The dashboard card draws the running hour of the house load with Noxcast's forecast for that hour, as the battery
  forecast uses it, instead of the momentary power, which lifted the whole hour while a kettle was on. Without a
  load forecast it still shows the momentary power.

## [0.8.0b3] - 2026-11-25

### Added
- Balcony systems without a meter for the whole house: the household setting *Fixed base load* (W) stands in for
  the house load sensor. The battery forecast, the surplus sensors and the planner of flexible consumers then work
  with this load in every hour, plus a consumer with its own sensor while it runs. A flexible consumer's run (power
  and length) is learned from its own sensor where none is entered, and its *Start now* switch exists as with a house
  load. A measured house load wins and is learned as before; the load forecast sensors carry the entered value in
  `fixed_w`.

### Changed
- The sidebar panel starts simple: *Overview*, *Day*, *Battery & surplus* and *Installation*. The new *Details*
  switch in its header shows *Learned*, *Forecast accuracy*, *Load* and *Diagnostics* again; each browser remembers
  it, and a link from the overview into one of those tabs switches it on.
- Every chart draws its lines as the same smooth curve that never overshoots a value: also the battery chart, the
  groups on the day page, the hourly course of the forecast accuracy, the load profile, the efficiency per month and
  the hours of a learning check. PV curves on the overview, the day page and the battery chart rise from zero where
  production begins, as on the dashboard card, so the same day has the same shape everywhere. The battery chart
  shows PV and load as curves through the hourly means instead of steps. An hour without a measured value in the hourly course of the forecast
  accuracy breaks the line there instead of drawing it down to zero.

### Fixed
- *As planned* on the *Battery & surplus* page now matches the battery forecast of the card and the overview: the
  what-if runs in quarter hours with the PV course within each hour, as the forecast does, instead of whole hours.
  Its times for full and empty could differ by up to an hour before.
- The dashboard card draws the running hour of the house load with Noxcast's forecast for that hour, as the battery
  forecast uses it, instead of the momentary power, which lifted the whole hour while a kettle was on. Without a
  load forecast it still shows the momentary power.

## [0.8.0b2] - 2026-11-25

### Fixed
- The day card's *Actual* value counts measured energy only. It no longer shows energy before the modules deliver
  any, and no longer drops when an hour ends: the running hour counted part of its forecast until now. The value
  follows Noxcast's half-hourly update, and shows – while no measurement is available.
- The day card's solid area up to now shows measured power only. It no longer rises before the modules deliver
  anything: its last point was the running hour's expected value; it now ends at the measured part of that hour.

## [0.8.0b1] - 2026-11-24

### Added
- Snow in the forecast, only where learned: an array that cleared from at least two snowfalls in its history
  (with the satellite archive) has shown how long snow lies on it and what it still delivers. When the weather
  forecasts snow (or it fell the evening before), its forecast follows that until it thaws; the hour's waterfall shows the *Snow* step and the
  *Learned* tab what was learned. Arrays without such a history forecast as before.
- Batteries with a power sensor learn every night the capacity and round-trip efficiency they show from their
  level and power of the last 120 days. The forecast uses the learned capacity instead of the entered one (an aged
  battery holds less than its label); an entered efficiency stays. After a change of the battery's capacity or
  sensors only runs since then count. The *Battery & surplus* tab shows both.
- Three blueprints for notifications on your phone, to import from the README: *Battery full early* (in the
  morning, when surplus will be lost today), *Battery empty tonight* (in the evening, with the time) and *Good time
  to start* (when *Start now* of a flexible consumer turns on, once a day). Noxcast still controls nothing.
- For tariff and charge planners: the total forecast sensors with a range (*Expected today*, *Expected remaining
  today*, *Forecast tomorrow*, *Forecast day after*) carry `hourly_p10` and `hourly_p90`, the range of each hour from
  the running hour on. *Battery lowest level (48 h)* carries `grid_hourly` and `fed_in_hourly`: per hour of the
  48-hour outlook the energy expected from and into the grid. The Predbat example in the README now fills
  `pv_estimate10` / `pv_estimate90` from them.
- New sensor *Grid energy until charge start* (with batteries): the energy the battery is expected not to cover
  until the PV takes over again, and in `missing_soc` the percent points of charge that would cover it, for
  planning a cheap charge from the grid.
- The *Day* tab explains for a past day (and each of its hours) why the actual value differed from the forecast, in
  parts that add up to the difference: *Weather measured* (the model on the satellite irradiance against the
  forecast), *Shade missed* (hours behind learned shade), *Limited* (hours with a full battery, a charge ceiling or
  a fixed power limit) and *Model* (the rest). Hours without satellite values stay *Not split*. It needs the
  satellite filter, and works for past days already in the archive.

### Changed
- The battery forecast runs in quarter hours: within each hour the PV follows its 15-minute forecast, so a
  battery that gets full at 11:40 is full then, not spread over the hour, and the battery's level is drawn per
  quarter hour. *Battery full at*, *Battery empty at*, the lost surplus and the windows of flexible consumers shift a
  little. Results stay per hour.
- A *three-phase* device under an output limit that holds per phase now counts at the phase limits: it feeds a third
  of its output into each phase, so it shares each phase's limit with the devices on that phase, and devices that
  are all three-phase share three times the limit. Without a battery this caps the PV forecast, and learning counts
  hours in which a phase reached its limit as "at least this much" instead of learning the cut as shade; with a
  battery the battery forecast bounds a three-phase device by three times the limit. Until now such a device was
  left out of the phase limits. A device without a phase still is; the *Installation* tab shows that as
  simplified. From the next nightly learning run on, learning changes for such installations.

### Fixed
- *Surplus rest of today* also exists without a battery, as long as the house load is set up: the PV above the
  load for the rest of today, with what of it goes into the grid (`fed_in`) and what the feed-in rule curtails
  (`curtailed`). Until now a household with a large PV but no battery got no surplus forecast at all.
- With a battery, *Best window*, *PV share now* and *Start now* of flexible consumers count what a run takes from
  the battery. Until now every watt of PV above the load counted as free, also the part that would have charged the
  battery, so a run at noon could show 90 % from PV and still cost grid energy in the night. Now the battery
  simulation runs with and without the run: a run on a day the battery does not get full shows the energy it takes
  from the night, and a run before the battery gets full anyway (also early in the morning, from the battery) counts
  as free. Tomorrow's window now also prefers the hours in which surplus would be lost, as today's does.

## [0.7.0] - 2026-11-24

All changes since 0.6.0: the pre-releases 0.7.0b1 and 0.7.0b2 (their single steps are listed in
[CHANGELOG.md](https://github.com/TelosNox/noxcast/blob/main/CHANGELOG.md)). A system's device can be swapped while
keeping what the modules learned, the battery forecast runs per system, and *Learned* shows what each nightly run
changed and how sure each shading cell is. From the next nightly learning run on, each battery counts as full 3
percent points below its upper limit, and *Fixed power* bounds the forecast and learning like an output limit.

### Added
- *Swap device* in the *Installation* tab: when a system's device is replaced by a new one on the same modules, the
  assistant suggests the new device's sensor for each one and swaps them in one step. Noxcast keeps the old device's
  hours, so the shading map and what else belongs to the modules stay learned, and learns the new device's
  efficiency as a ratio to the old one. The newest swap can be undone while the old statistics still exist. Do not
  delete the old statistics under *Developer tools → Statistics* before the swap is saved. The swap sits as a small
  link at the bottom of a system's details, *Device replaced? Set up the swap …*, which first explains when it fits.
  Modules that are added, moved or wired differently are not a swap but a changed PV array (*Change*); the README
  lists when to use which.
- *Learned* shows per array what the last nightly learning run changed: a card with hours, efficiency and the other
  values before and after, how many shading cells got darker or lighter, the largest of them with their hours, and
  per month what a clear day yields with the old and the new state. A layer *Change* colours the shading map by how
  each cell moved. It fills after the next nightly learning run.
- *Forecast accuracy* shows how often the actual value fell below, inside or above the published P10–P90 range,
  per weather class, for whole days and single hours, next to the target of 1 in 10 below and above. So far this was
  only in the diagnostics download.
- The battery forecast simulates separate systems each on its own: each charges from its own PV, so a full balcony
  battery loses its surplus even while the house battery still has room, and a battery at the house grid charges
  from what the others send out. They share the consumption evenly, each up to its discharge power, and a system
  with *fixed power* delivers it whatever the house draws. *Battery full at* and *Battery empty at* show the earliest
  system, and the `systems` attribute of these sensors and of *Battery highest level* lists each system; the
  *Battery & surplus* tab shows them per system, and its what-if computes the same way, with a capacity slider per
  system. *Battery highest level* itself stays the highest level of all batteries together. With several systems the times
  and the lost surplus can differ from before; batteries of one system stay one storage as before.
- The shading map under *Learned* has a layer *Certainty*: per cell whether its value is sure, fairly sure, unsure
  or derived, and on click how many hours it rests on, where it comes from and how far those hours scatter. It fills
  after the next nightly learning run.

### Changed
- *Battery considered full at* is no longer a setting of the household. Each battery counts as full from its own
  *Counts as full from* below its upper limit, 3 percent points by default: at an upper limit of 100 % from 97 %
  instead of 95 %, at 97 % from 94 %. Many batteries stop charging a little below their set limit, and how far
  differs by system, so the margin can be set per battery. A value you had changed for the household is carried over
  to each battery (at most 20 points), so that it counts as full where it did before; a battery whose upper limit
  comes from an entity gets the default margin.
- *Fixed power* now counts, so forecasts of such systems can get lower: it caps the PV forecast of a system without a battery like an output limit, and learning
  counts the hours at it as "at least this much" instead of learning them as shade. With a battery, hours at the
  fixed power while the battery is full or charges at its maximum are treated the same way. The *Installation* tab
  shows the setting as computed (with a battery as simplified).

## [0.7.0b2] - 2026-11-23

### Added
- *Swap device* in the *Installation* tab: when a system's device is replaced by a new one on the same modules, the
  assistant suggests the new device's sensor for each one and swaps them in one step. Noxcast keeps the old device's
  hours, so the shading map and what else belongs to the modules stay learned, and learns the new device's
  efficiency as a ratio to the old one. The newest swap can be undone while the old statistics still exist. Do not
  delete the old statistics under *Developer tools → Statistics* before the swap is saved.
  Modules that are added, moved or wired differently are not a swap but a changed PV array (*Change*); the README
  lists when to use which.

## [0.7.0b1] - 2026-11-22

### Added
- *Learned* shows per array what the last nightly learning run changed: a card with hours, efficiency and the other
  values before and after, how many shading cells got darker or lighter, the largest of them with their hours, and
  per month what a clear day yields with the old and the new state. A layer *Change* colours the shading map by how
  each cell moved. It fills after the next nightly learning run.
- *Forecast accuracy* shows how often the actual value fell below, inside or above the published P10–P90 range,
  per weather class, for whole days and single hours, next to the target of 1 in 10 below and above. So far this was
  only in the diagnostics download.
- The battery forecast simulates separate systems each on its own: each charges from its own PV, so a full balcony
  battery loses its surplus even while the house battery still has room, and a battery at the house grid charges
  from what the others send out. They share the consumption evenly, each up to its discharge power, and a system
  with *fixed power* delivers it whatever the house draws. *Battery full at* and *Battery empty at* show the earliest
  system, and the `systems` attribute of these sensors and of *Battery highest level* lists each system; the
  *Battery & surplus* tab shows them per system, and its what-if computes the same way, with a capacity slider per
  system. *Battery highest level* itself stays the highest level of all batteries together. With several systems the times
  and the lost surplus can differ from before; batteries of one system stay one storage as before.
- The shading map under *Learned* has a layer *Certainty*: per cell whether its value is sure, fairly sure, unsure
  or derived, and on click how many hours it rests on, where it comes from and how far those hours scatter. It fills
  after the next nightly learning run.

### Changed
- *Battery considered full at* is no longer a setting of the household. Each battery counts as full from its own
  *Counts as full from* below its upper limit, 3 percent points by default: at an upper limit of 100 % from 97 %
  instead of 95 %, at 97 % from 94 %. Many batteries stop charging a little below their set limit, and how far
  differs by system, so the margin can be set per battery. A value you had changed for the household is carried over
  to each battery (at most 20 points), so that it counts as full where it did before; a battery whose upper limit
  comes from an entity gets the default margin.
- *Fixed power* now counts, so forecasts of such systems can get lower: it caps the PV forecast of a system without a battery like an output limit, and learning
  counts the hours at it as "at least this much" instead of learning them as shade. With a battery, hours at the
  fixed power while the battery is full or charges at its maximum are treated the same way. The *Installation* tab
  shows the setting as computed (with a battery as simplified).

## [0.6.0] - 2026-11-22

All changes since 0.5.0: the pre-releases 0.6.0b1 to 0.6.0b3 (their single steps are listed in
[CHANGELOG.md](https://github.com/TelosNox/noxcast/blob/main/CHANGELOG.md)). Systems, PV arrays and batteries can now
be changed, added and removed in the *Installation* tab. From the next nightly learning run on, learning changes for systems with an output limit, per phase or with a
battery, and the P10–P90 range of a day gets wider where it was too narrow.

### Added
- New sensor *Battery lowest level (48 h)*: the battery forecast now also runs for the next 48 hours, past
  tomorrow's charge start, as far as the PV forecast reaches. Its attribute `hourly` holds the expected level at
  every full hour in %, for tariff and charge planners.
- The forecast sensors carry the forecast also in 15-minute steps (attribute `quarter_hourly`, kWh per step), for
  planners with 15-minute tariffs. The four steps add up to the hourly value and stay under a power limit. The
  weather forecast comes in hours, so each step gets its hour's cloudiness and follows the course of the sun within
  the hour. The README templates for Predbat and
  EMHASS use them.
- The README shows how to feed the forecast to EVCC, Predbat and EMHASS.
- An output limit that holds per phase now counts (*Limit holds per phase*, e.g. EcoFlow Stream in three-phase
  mode): the devices on one phase share its limit, a device alone on a phase gets the whole limit. Without a battery
  it caps the PV forecast of each phase, and learning counts the hours in which a phase reached it as "at least this
  much"; with a battery, hours in which a phase's output reached it count the same, and the battery forecast shares
  the limit only with the devices on the same phase. Until now such a limit was not used at all. A three-phase
  device, or one without a phase, is left out of the phase limits; the *Installation* tab shows this as simplified.
- The array check flags a power sensor that showed power while the sun was down in the last 60 days: it measures more
  than PV, usually the output of an inverter with a battery, and so counts battery energy, even energy charged from
  the grid, as sun in the actual value and in learning. The array gets the *Check* badge and a notice under Repairs.
  The description of the power sensors now says that they should measure PV only.
- The installation diagram (*Installation* tab and the forms of systems, PV arrays and batteries) shows every setting
  where it acts: each array's orientation as a compass needle with tilt, direction and peak power, its power sensors,
  a power limit per sensor on the line from the array, each battery as a box of its own with its capacity and where it
  charges from, a system's output limit and its deviation from the feed-in rule on its output, a subsystem's phase,
  the house load and grid sensors, and the feed-in rule between house and grid. Tapping a battery shows its settings.
- Systems, PV arrays, batteries and the household can be changed in the *Installation* tab: *Change* opens the same
  form as the configuration dialog beside the diagram, the diagram shows each change before it is saved, and *Save*
  checks and stores it as the dialog does. A change made elsewhere in the meantime is not overwritten; the tab then
  reloads it. Administrators only.
- Parts can be added and removed in the *Installation* tab: dashed boxes in the diagram add a PV array, a battery, a
  subsystem or a system where one fits, with the same form as the configuration dialog, and the new part is drawn in
  the diagram before it is saved. A new system's template is picked on a picture of the four templates. *Remove*
  first names what goes with the part and shows the diagram without it; nothing is removed before you confirm.
  Administrators only.
- The first setup ends with a link to the *Installation* tab, which opens with a *+ System* box and a short hint for
  an installation without systems. The system dialogs point to the tab as well.
- The diagnostics download contains the learned range and how often the actual value fell inside the range that
  was published, per weather class.
- The Noxcast panel notices when Noxcast was updated while it was open, also across a restart of Home Assistant,
  and offers *Reload*. Until now such a page went on with the old interface, so that for example the "+" boxes
  and the *Change* button of the *Installation* tab were missing or did nothing until the page was reloaded by hand.

### Changed
- Nightly learning and the backtest need about a third less computing time: during a run, the sun's path through an
  hour is computed once instead of again in every step. The results stay the same; the run holds up to about 18 MB
  more memory while it lasts.
- The P10–P90 range of a day is wider where it was too narrow. It is learned from the past days of the same weather,
  and with few such days it now reaches their largest deviations instead of cutting them off. Replayed over a year
  of day-ahead forecasts on one installation, the actual value of a day fell inside the range on 73 % of the days
  instead of 66 % (target 80 %), with a better balance of width and misses. The hourly range hardly changes. So that
  a single bad day cannot widen it, the range now also leaves out what learning leaves out: days without output,
  hours under snow and excluded periods. The next learning run applies it.
- The installation diagram in the *Installation* tab grows with the width of the page, up to half as large again,
  so boxes and text stay readable on a wide screen. On a phone it keeps a readable size and scrolls sideways.
- The data basis in the panel names a full battery just "battery full": the separate "battery full (household)" reason
  never applied any more, since a full battery is detected per system. The hour table and its CSV
  download no longer have the state of charge column, which stayed empty.

### Fixed
- A system with a battery and an output limit no longer teaches the cut at its limit as shade. When the PV
  less what the battery charges reached the output limit, the hour counts as "at least this much" in learning,
  however much the battery took, and the intraday correction no longer reads it as clouds. Before, only a full
  battery or one charging at its maximum power marked such hours. This needs the battery's *Charge / discharge
  power* sensor; the next learning run applies it to the whole history.
- The backtest on *Unlearned days, measured weather* (*Forecast accuracy*) now caps the model at the fixed output limits, as the forecast
  and the replay do. Learning counts the hours at a limit as "at least this much", so the measured value there is the
  cut output; scored uncapped, a correct model came out far worse than one that had learned the cut as shade. This
  mattered most for a limit shared by several devices, such as one per phase.

## [0.6.0b3] - 2026-11-22

### Added
- The Noxcast panel notices when Noxcast was updated while it was open, also across a restart of Home Assistant,
  and offers *Reload*. Until now such a page went on with the old interface, so that for example the "+" boxes
  and the *Change* button of the *Installation* tab were missing or did nothing until the page was reloaded by hand.

### Changed
- The installation diagram in the *Installation* tab grows with the width of the page, up to half as large again,
  so boxes and text stay readable on a wide screen. On a phone it keeps a readable size and scrolls sideways.
- The data basis in the panel names a full battery just "battery full": the separate "battery full (household)" reason
  never applied any more, since a full battery is detected per system. The hour table and its CSV
  download no longer have the state of charge column, which stayed empty.

## [0.6.0b2] - 2026-11-22

### Added
- An output limit that holds per phase now counts (*Limit holds per phase*, e.g. EcoFlow Stream in three-phase
  mode): the devices on one phase share its limit, a device alone on a phase gets the whole limit. Without a battery
  it caps the PV forecast of each phase, and learning counts the hours in which a phase reached it as "at least this
  much"; with a battery, hours in which a phase's output reached it count the same, and the battery forecast shares
  the limit only with the devices on the same phase. Until now such a limit was not used at all. A three-phase
  device, or one without a phase, is left out of the phase limits; the *Installation* tab shows this as simplified.
- The array check flags a power sensor that showed power while the sun was down in the last 60 days: it measures more
  than PV, usually the output of an inverter with a battery, and so counts battery energy, even energy charged from
  the grid, as sun in the actual value and in learning. The array gets the *Check* badge and a notice under Repairs.
  The description of the power sensors now says that they should measure PV only.
- The installation diagram (*Installation* tab and the forms of systems, PV arrays and batteries) shows every setting
  where it acts: each array's orientation as a compass needle with tilt, direction and peak power, its power sensors,
  a power limit per sensor on the line from the array, each battery as a box of its own with its capacity and where it
  charges from, a system's output limit and its deviation from the feed-in rule on its output, a subsystem's phase,
  the house load and grid sensors, and the feed-in rule between house and grid. Tapping a battery shows its settings.
- Systems, PV arrays, batteries and the household can be changed in the *Installation* tab: *Change* opens the same
  form as the configuration dialog beside the diagram, the diagram shows each change before it is saved, and *Save*
  checks and stores it as the dialog does. A change made elsewhere in the meantime is not overwritten; the tab then
  reloads it. Administrators only.
- Parts can be added and removed in the *Installation* tab: dashed boxes in the diagram add a PV array, a battery, a
  subsystem or a system where one fits, with the same form as the configuration dialog, and the new part is drawn in
  the diagram before it is saved. A new system's template is picked on a picture of the four templates. *Remove*
  first names what goes with the part and shows the diagram without it; nothing is removed before you confirm.
  Administrators only.
- The first setup ends with a link to the *Installation* tab, which opens with a *+ System* box and a short hint for
  an installation without systems. The system dialogs point to the tab as well.
- The diagnostics download contains the learned range and how often the actual value fell inside the range that
  was published, per weather class.

### Changed
- The P10–P90 range of a day is wider where it was too narrow. It is learned from the past days of the same weather,
  and with few such days it now reaches their largest deviations instead of cutting them off. Replayed over a year
  of day-ahead forecasts on one installation, the actual value of a day fell inside the range on 73 % of the days
  instead of 66 % (target 80 %), with a better balance of width and misses. The hourly range hardly changes. So that
  a single bad day cannot widen it, the range now also leaves out what learning leaves out: days without output,
  hours under snow and excluded periods. The next learning run applies it.

### Fixed
- The backtest on *Unlearned days, measured weather* (*Forecast accuracy*) now caps the model at the fixed output limits, as the forecast
  and the replay do. Learning counts the hours at a limit as "at least this much", so the measured value there is the
  cut output; scored uncapped, a correct model came out far worse than one that had learned the cut as shade. This
  mattered most for a limit shared by several devices, such as one per phase.

## [0.6.0b1] - 2026-11-21

### Added
- New sensor *Battery lowest level (48 h)*: the battery forecast now also runs for the next 48 hours, past
  tomorrow's charge start, as far as the PV forecast reaches. Its attribute `hourly` holds the expected level at
  every full hour in %, for tariff and charge planners.
- The forecast sensors carry the forecast also in 15-minute steps (attribute `quarter_hourly`, kWh per step), for
  planners with 15-minute tariffs. The four steps add up to the hourly value and stay under a power limit. The
  weather forecast comes in hours, so each step gets its hour's cloudiness and follows the course of the sun within
  the hour. The README templates for Predbat and
  EMHASS use them.
- The README shows how to feed the forecast to EVCC, Predbat and EMHASS.

### Changed
- Nightly learning and the backtest need about a third less computing time: during a run, the sun's path through an
  hour is computed once instead of again in every step. The results stay the same; the run holds up to about 18 MB
  more memory while it lasts.

### Fixed
- A system with a battery and an output limit no longer teaches the cut at its limit as shade. When the PV
  less what the battery charges reached the output limit, the hour counts as "at least this much" in learning,
  however much the battery took, and the intraday correction no longer reads it as clouds. Before, only a full
  battery or one charging at its maximum power marked such hours. This needs the battery's *Charge / discharge
  power* sensor; the next learning run applies it to the whole history.

## [0.5.0] - 2026-11-19

All changes since 0.4.0: the pre-releases 0.5.0b1 to 0.5.0b8 (their single steps are listed in
[CHANGELOG.md](https://github.com/TelosNox/noxcast/blob/main/CHANGELOG.md)) and, since then, the wording of the
geometry check. The installation is now entered as systems, and the update converts the configuration on its first
start. After the update, check the Repairs notices and the new *Installation* tab, which shows per setting how far
Noxcast computes it. Learning changes for most installations from the first nightly learning run on, since it now
leaves out only the hours a limit or a full battery really affected.

### Breaking
- The main entry no longer has its own list of battery state-of-charge sensors. A battery counts only where it is
  entered with its system, and then only for the PV arrays it can curtail. The update drops each sensor that such a
  battery already has; for any other, a repair asks you to enter its battery with its system and the PV arrays it
  charges. Until you do, hours in which that battery was full count in learning. Arrays that a battery cannot
  curtail now also learn from the hours in which it was full.
- Regulation and the deviation from the feed-in rule are set on the system only, and its subsystems follow it.
  Subsystems are devices one control coordinates (EcoFlow Stream, for example), so they cannot choose differently.
  The update moves a subsystem's value to its system where the system had none and its subsystems agreed, and drops
  it from the subsystems otherwise. If a subsystem was set differently from its system, it is a device that control
  does not regulate: make it a system of its own (*Belongs to* empty), or it now follows its system, also in what
  learning leaves out.

### Added
- Systems: a new entry *System* describes how modules and batteries reach the house, from the templates *Inverter
  without battery*, *PV with battery in one device*, *Battery at the house grid* and *Coupled systems* (e.g.
  EcoFlow Stream). A system holds its PV arrays and at most one battery, or subsystems that share its output limit.
  Each system is one entry with everything inside it; opening it shows a menu with each part, and removing a part
  asks first and names what goes with it; deleting a system deletes everything inside it, with what was learned for
  its PV arrays. A system's template can be changed and keeps the values the new template does not set. The
  configuration forms explain the building blocks with small drawings,
  and the README has a new section *How it fits together* with examples of common installations.
- A new panel tab *Installation* draws the installation as a flow diagram: PV arrays, systems with their batteries
  and limits, house and grid, with a dot per part for whether Noxcast computes its settings exactly, simplified or
  not yet. Tapping a part shows its settings, and *Belongs to* moves a PV array, a battery or a system to another
  system. The forms show the same diagram on top.
- The household's *Feed-in rule* can limit the feed-in to a value in W or to a share of the PV peak power. With the
  *Grid power* sensor in the main entry, hours in which the export reached the limit count as "at least this much"
  in learning, and the correction of today's forecast does not read them as clouds.
- The output limit of a system without battery caps the forecast, also when several PV arrays share it (east and
  west on one inverter): their sum stays below the limit in every 10-minute step, and each array gives up its share
  of what lies above. Forecast sensors, band, battery forecast and day view follow. Hours at the limit count as "at
  least this much" in learning, and entering or changing the limit relearns the system's PV arrays. Subsystems with batteries behind
  a shared limit deliver together at most that limit in the battery forecast.
- When the PV arrays of a system without battery together stay flat at a maximum on sunny days, Noxcast suggests
  that value as the system's output limit under Repairs: *Set output limit*, *Other value* or *There is no limit*.
- The battery forecast splits the surplus that does not fit into the battery into what goes into the grid and what
  is curtailed. It feeds in up to the household's feed-in limit, nothing under zero export, and follows a system's
  own deviation by that system's share of the PV; PV above an output limit is curtailed. The sensors *Surplus rest of
  today* and *Surplus lost today* have the new attributes `fed_in` and `curtailed`, and the overview and *Battery &
  surplus* show the split. The value of *Surplus lost today* stays all surplus without room.
- *Learned* → *Data basis* shows per array what the daylight hours were used for (used, capped, battery full, snow,
  no output, excluded), weighted by the energy a clear sky would have given, overall and per month, and points at
  anomalies with their most telling day: "battery full" although the array delivered what the model expects, output
  clearly above the learned model under a calm clear sky, days without output under a bright sky, bright days far
  below the model, and snow periods that only the 7-day limit ended. A calendar of the last year colours each day by
  output against the model; a day stays pale when its deviation lies within what the satellite's error and the
  array's ordinary day-to-day noise explain, and the page says whether there is enough data for the days shown.
  Admins click a day to see its hours and an hour to see the model's steps from clear sky to the result.
- *Hours as CSV* (for admins) exports every measured daylight hour of an array with whether learning used it,
  counted it only as "at least this much" (status `lower_bound`) or left it out, and every reason; with the satellite archive also the model
  on the measured irradiance, split into its steps. The diagnostics download holds the same table for every array.
- The *Day* view explains the whole day, per array or for all together, from clear sky to the forecast and on to the
  actual value; today it goes on over newer weather, today's correction and the measured hours to the expectation.
  Under *Groups* each array shows its actual value so far today.

### Changed
- A full battery leaves hours out of learning only for the PV arrays it can curtail: those of its own system and of
  subsystems that cover the house load together with it or share an output limit. Under zero export a battery no
  longer counts for PV it is not coupled with. Several devices with a battery each under one system count an hour as
  capped only when no battery takes more. A battery whose upper limit comes from an entity counts as full from that
  limit.
- A battery charging at its maximum power, where the rest cannot go out, makes the hour count as "at least this
  much" in learning, and the correction of today's forecast does not read it as clouds. Noxcast reads the charge
  power from 5-minute means, so a single spike of the sensor no longer counts. Where another battery's charge power
  is not configured, such an hour is left out.
- A system with the regulation *Self-consumption* and no battery delivers only what the house draws. With the *Grid
  power* sensor, hours in which the household imported little or nothing count as "at least this much" in learning
  instead of weak sun.
- The update turns the configuration into systems on its first start: every PV array gets a system of its own, a
  battery with a PV array behind its inverter becomes *PV with battery in one device*, an AC battery *Battery at the
  house grid*, and two or more batteries become subsystems of a system *Batteries* that balance each other, as
  simulated before. *Surplus is fed into the grid* becomes the household's *Feed-in rule* (*Free* or *Zero export*);
  a system at *Full power* under zero export gets *Feeds the rest in anyway*, since such an inverter cannot hold the
  export at zero, so the day card now shows its feed-in. Forecasts, learning history and entities stay. A DC battery
  without a PV array gets a Repairs notice.
- A system follows the household's *Feed-in rule* unless it has a *Deviation from the feed-in rule*: *Feeds the rest
  in anyway* or *Never feeds in*. Its regulation is *Full power*, *Self-consumption* or *Fixed power*.
- The battery form no longer has *Coupling* and *Shared inverter*: where the battery sits and the output limit are set
  on its system. A battery added without a system gets one of its own at the house grid (default efficiency 90 %).
- Learning keeps its own copy of the temperature, snowfall and satellite archives and fetches only the new hours and
  the last two weeks each night; changing the archive URL, satellite model or location fetches the whole history
  again. If the temperature or satellite archive cannot be reached, the learning run is
  skipped and the previous learned values stay; the overview shows the failed run, and *Relearn* reports an error.
- The waterfall of today no longer shows a *Latest forecast* bar.
- The geometry check no longer shows a "Confidence" of low, medium or high, which read like a verdict on the
  configured tilt and azimuth. It shows the "Hint of a deviation": none, weak or clear, with how much the best fit
  lowers the spread.
- The diagnostics download no longer contains sensor IDs or the addresses of your own weather or archive services,
  so it can be posted in an issue.

### Fixed
- Days on which a PV array delivered almost nothing (an inverter that was off, modules under snow) and hours with snow
  on the modules no longer count in learning as shade; the snow filter needs *Air temperature from archive* (on by
  default). Snowfall in air warmer than 3 °C no longer counts as snow. The
  snow thresholds are physical assumptions not yet checked on installations with snowy winters; if the list in
  *Does the configuration fit?* looks wrong for yours, please report it.
- A short peak at a *Power limit*, as at the edge of a cloud, no longer turns the whole hour into "at least this
  much" for learning.
- A temperature coefficient from the datasheet is always shown and used as entered. A failed answer of the
  temperature archive no longer makes learning set it to 0 %/K.
- The shade area in the day card keeps the shape of the shadow once the hours have passed.
- The overview no longer lists the remaining or elapsed time of an idle appliance as a note.

## [0.5.0b8] - 2026-11-18

### Changed

- Learning keeps its own copy of the temperature, snowfall and satellite archives and fetches only the new hours and
  the last two weeks each night instead of the whole history. Changing the archive URL, satellite model or location
  fetches the whole history again.
- If the temperature or satellite archive cannot be reached, the learning run is skipped and the previous learned
  values stay; the overview shows the failed run, and the action *Relearn* reports an error. Only the very first
  learning run of a new installation goes ahead without the archive. Before, Noxcast learned without that archive, which set the
  temperature coefficient to 0 %/K, raised the efficiency and could flag the geometry after a single failed night.

### Fixed

- A temperature coefficient from the datasheet is always shown and used as entered. Before, it showed 0 %/K after a
  learning run without temperature history.

## [0.5.0b7] - 2026-11-17

### Breaking

- The main entry no longer has its own list of battery state-of-charge sensors. A battery counts only where it is
  entered with its system, and then only for the PV arrays it can curtail. The update drops each sensor that such a
  battery already has; for any other, a repair asks you to enter its battery with its system and the PV arrays it
  charges. Until you do, hours in which that battery was full count in learning again. Learning may change slightly
  after the update: arrays that battery cannot curtail now also learn from the hours in which it was full.

### Added

- The battery forecast splits the surplus that does not fit into the battery into what goes into the grid and what
  is curtailed. It feeds in up to the household's feed-in limit, nothing under zero export, and follows a system's own
  deviation (always or never feeds in) by that system's share of the PV; PV above an output limit is curtailed. The
  sensors *Surplus rest of today* and *Surplus lost today* have the new attributes `fed_in` and `curtailed`, the
  overview shows the split below the lost surplus, and *Battery & surplus* shows it for the plan and the what-if
  variant. The value of *Surplus lost today* stays all surplus without room. The limit is compared with the hour's
  mean power, so short peaks above it are not counted as curtailed.

### Changed

- The *Installation* tab marks a feed-in limit as counted (simplified) where a battery is set up, since the battery
  forecast now feeds in up to it.

### Fixed

- *Data basis* no longer warns that an array delivered clearly more than the learned model allows under a clear sky
  when this happens only under broken cloud. A module with the sun beside or behind it then gets light from sunlit
  clouds, which is real and no configuration error; on a balcony this reached 1.8 times the bound. The check now
  counts only hours under a calm sky, where a wrong peak power, sensor unit or orientation still shows.

## [0.5.0b6] - 2026-11-17

### Fixed

- Several devices with a battery each under one system no longer count an hour as *capped* or *battery full* as
  soon as one of the batteries is full or charges at full power. Their PV is curtailed only when its own battery takes
  no more and the other batteries take nothing more either, or when the device's output limit keeps the rest from
  reaching them. A battery whose charge power is at least what its own modules can deliver (from the input limits)
  no longer caps them by charging at full power. Today's hours follow the new rule at once; learning keeps more
  bright hours from the next nightly learning run. Where another battery's charge power is not configured, such an
  hour is left out of learning, since that battery may have been charging at full power.

## [0.5.0b5] - 2026-11-16

### Added

- *Data basis* says whether there is enough data for the days shown: with the satellite archive, the nightly
  backtest compares the hourly error on days the model has not learned with that on learned days. More than 10 % above
  apart, there are still too few days per sun position, and strong days in the calendar may come from missing data;
  otherwise they do not.

### Changed

- The calendar of the *Data basis* shows a day pale when its deviation from the model stays within the usual range:
  what the satellite's error under that day's sky (under clouds often a quarter, under a clear sky a few percent)
  and the array's ordinary day-to-day model noise cause together. The tooltip names the range of the day. Only
  strong colours now point at the model or the configuration. The pale days appear after the next nightly learning
  run.
- The waterfall of today no longer shows a *Latest forecast* bar after *Newer weather*; the chain goes straight on to
  the correction, the measured hours and the expectation (or the actual value of a past hour).
- *Data basis* calls the hours in which the PV could not deliver everything *capped* instead of *lower bound*: at a
  power limit, with the battery charging at full power or with PV held back. The CSV export keeps its status
  `lower_bound`.

### Fixed

- A short peak at a *Power limit*, as at the edge of a cloud, no longer turns the whole hour into "at least this
  much" for learning. On changeable days such hours counted for shade and efficiency only as "at least". An hour
  now stays as measured when its mean shows that the limit cannot have cut much: well below the limit, and close
  to what the modules give unshaded under the satellite sky. Learning may change from the next nightly run on.
- Snowfall in air warmer than 3 °C no longer counts as snow on the modules. The weather archive sometimes books a
  shower as snow at 7-8 °C, and learning then left out the following hours, up to the next morning, although the
  modules were free.

## [0.5.0b4] - 2026-11-15

### Added
- *Learned* → *Data basis* shows per array what the daylight hours were used for (used, lower bound, battery full,
  snow, no output, excluded), weighted by the energy a clear sky would have given, overall and per month. It points
  at anomalies with their most telling day: "battery full" although the array delivered what the model expects,
  clearly more often than in the hours learning used (the threshold or the system assignment may be wrong), clearly
  above the learned model's clear-sky output (orientation, peak power or sensor unit), days without output under a
  bright sky and without snow (an outage), bright days below 70 % of the model that no filter explains, and snow
  periods that only the limit of 7 days after the last snowfall ended, although there were bright hours in which
  the array never delivered what free modules deliver (if no snow lay that long, Noxcast does not see this array
  free again, for example under shade, and learning loses a week after every snowfall). The CSV
  export gains the column `bound_w`, that clear-sky output without the shading map. Renewed by every nightly
  learning run; it does not change learning or the forecast.
- *Data basis* gains a calendar of the last year: one cell per day, coloured by output against the model, or hatched
  in the colour of the reason when most of the day was left out, with a dot for single "battery full" hours. Admins
  click a day to see its hours (measured, model and the clear-sky bound, left-out hours shaded) and an hour to see the model's
  steps from clear sky to the result.
- *Learned* → *Does the configuration fit?* exports every measured daylight hour of an array as CSV (*Hours as
  CSV*, for admins): whether learning used it, counted it only as a lower bound (power limit, battery charging at full
  power, PV held back) or left it out, with every reason (battery full, snow, no output, excluded period, before
  commissioning), the measurement, the clear-sky power, temperature, snowfall and the household's state of charge.
  With the satellite archive switched on in the options it also holds the model on the measured irradiance, split
  into clear sky, clouds, shade, reflection, direction and heat. With it you can check whether the filters fit your installation, or attach it to an issue. The
  diagnostics download holds the same table for every array (instead of only the hours learning used).
- The household's feed-in limit now counts in learning, in W as well as in % of the PV peak power (the peak power
  of all PV arrays with their further orientations). With the *Grid power* sensor in the main entry, hours in which
  the household's export reached the limit (within 5 %, at least 100 W) count as "at least this much", since the PV
  may have been held back; the correction of today's forecast does not read them as clouds, and the backtest and
  the detection of inverter limits leave them out. A system with its own deviation from the feed-in rule is not
  affected. The *Installation* tab shows the limit in W, also for a share in %, or that the grid power sensor is
  needed. Learning may change for such installations from the next nightly run on. The battery forecast does not
  split the surplus at the limit yet.
- The *Day* view explains the whole day, per array or for all together: until an hour is chosen in the chart, its
  waterfall sums the steps of all hours, from clear sky to the forecast and on to the actual value. Today it goes on
  over newer weather, today's correction and the measured hours to the expectation, and below it says how much is
  measured so far and how much is still expected. Clicking the chosen hour again, or *Whole day*, goes back to the
  day. Under *Groups* each array shows its actual value so far today.

### Changed
- The diagnostics download no longer contains sensor IDs (each sensor gets an alias such as `sensor.entity_1`,
  the same throughout the file) or the addresses of your own weather or archive services, so it can be posted in an
  issue. Open-Meteo addresses stay, without their query.
- The menu of a system says what each item does: ✎ changes something that exists, + adds, − removes, with a
  short description under the general items. Removing a part asks first and names what goes with it; until then
  nothing is removed.
- The deviation from the feed-in rule in a system's settings says where the household's rule is set: on the
  integration page with ⋮ → *Reconfigure*.

### Fixed
- The overview no longer lists the remaining or elapsed time of an appliance that is not running as a note: such
  sensors are "unknown" while the appliance is idle. A sensor that is unavailable or missing is still listed.
- Days on which a PV array delivered almost nothing (at most 2 % of a clear day) no longer count in learning:
  an inverter that was off, modules fully under snow or a day too dark for the inverter to start. Before, learning
  read such a day as shade and a darker sky, unless you excluded it by hand. *Learned* → the array → *Does the
  configuration fit?* lists how many days were left out and the last one. Learning may change from the next
  nightly run on.
- Snow on the modules no longer counts as shade in learning. With *Air temperature from archive* (on by default),
  Noxcast also fetches the snowfall at your location, and after a snowfall of at least 1 cm it leaves the hours out
  until the array delivers again, it has thawed or a week has passed. The same place in the panel lists those days.
  The thresholds are physical assumptions not yet checked on installations with snowy winters; if the list looks
  wrong for yours, please report it.
- A single reading of the battery power sensor above the *Max charge power* (a few seconds are enough, common with
  sensors computed from several others) made the whole hour count as "the battery charged at its maximum", so
  learning read the PV of that hour only as "at least this much". Shade that falls in such hours could vanish from
  the map. Noxcast now reads the charge power from means: it keeps 5-minute means of the battery power sensors from
  now on, and an hour counts when one of them reaches 95 % of the maximum; older hours count from an hourly mean of
  85 %, and between 70 and 85 % they are left out. The correction of today's forecast reads the same 5-minute means,
  so a spike no longer hides an hour from it either. Learning may change from the next nightly run on.
- A system with the regulation *Self-consumption* and no battery delivers only what the house draws, so on days
  with a low load it held PV back, and learning read that as weak sun: efficiency and shade came out too low. With
  the *Grid power* sensor in the main entry, hours in which the household imported little or nothing at times
  (below 100 W) now count as "at least this much" in learning, the correction of today's forecast does not read
  them as clouds, and the backtest leaves them out. The *Installation* tab shows this per system, or that the grid
  power sensor is needed. Learning may change for such systems from the next nightly run on.

## [0.5.0b3] - 2026-11-14

### Added
- The configuration forms explain the building blocks with small drawings: how household, systems, subsystems,
  PV arrays and batteries nest, the four templates, the three regulations, the chain of limits and what a PV array
  is. Each form shows the drawings that fit its settings. The README has the same drawings and a new section *How
  it fits together* with examples of common installations.
- The household's feed-in rule can also limit the feed-in to a share of the PV peak power (e.g. 60 %). It is
  stored and counts in a later version, like the limit in W.
- The output limit of a system without battery now caps the forecast also when several PV arrays share it, such
  as east and west on one inverter: their sum stays below the limit in every 10-minute step, and each array gives
  up its share of what lies above. Forecast sensors, band, battery forecast and day view follow. The
  *Installation* tab shows this limit as computed exactly.
- When the PV arrays of a system without battery together stay flat at a maximum on sunny days while the learned
  clear sky would have given more, Noxcast suggests that value as the system's output limit under Repairs: *Set
  output limit*, *Other value* or *There is no limit*. The value is what the power sensors measure at the limit,
  so it also fits sensors of DC power, which show a few percent more than the inverter's AC rating. It needs the
  5-minute values Noxcast has kept since its installation and PV arrays that have been learned.

### Changed
- **Breaking:** Regulation and the deviation from the feed-in rule are now set on the system only, and its
  subsystems follow it. Subsystems are devices one control coordinates (EcoFlow Stream, for example), so they
  cannot choose differently. The update moves a subsystem's value to its system where the system had none and its
  subsystems agreed, and drops it from the subsystems otherwise. If a subsystem was set differently from its
  system, it is a device that control does not regulate: make it a system of its own (*Belongs to* empty), or it
  now follows its system, also in what learning leaves out. The *Installation* tab shows the system's values on
  its subsystems.
- *When the battery is full* is replaced by an optional *Deviation from the feed-in rule* on the
  system. A system follows the household's feed-in rule unless it deviates: *Feeds the rest in anyway* or *Never
  feeds in*. The update turns the old setting into a deviation where it disagreed with the household's rule, and
  gives a system at *Full power* a *Feeds the rest in anyway* under zero export, since such an inverter cannot hold
  the export at zero; so everything computes as before, and the day card now shows feed-in for such a household.
  Check the *Installation* tab: it shows per system which rule it follows.
- The regulation options are named *Full power*, *Self-consumption* and *Fixed power*, and the household setting
  is the *Feed-in rule* with *Zero export* as one of its options.
- Rare settings sit in sections that open where they hold a value: the household's feed-in limit, and a
  system's fixed power, deviation from the feed-in rule and phases.
- Each system is one entry with its PV arrays, battery and subsystems inside. Opening it shows a menu with
  everything in it, and each item opens the form you know. The list of entries shows only the systems, so it is
  clear what belongs together. The update moves existing PV arrays, batteries and subsystems into their systems;
  their devices, entities, history and what was learned stay. Deleting a system now deletes what is inside it
  as well, with what was learned for its PV arrays.
- The template *Summarize only* is gone. The update turns its subsystems into systems of their own, with the
  behaviour they had, and removes the empty group; a group with an output limit or balancing batteries becomes
  *Coupled systems*. Their PV arrays keep their entities, history and what was learned.

### Fixed
- The household's zero export no longer makes a battery count for PV it is not coupled with. Learning left out
  the hours of every PV array whenever a battery at the house grid was full, although an inverter that holds the
  export at zero does not know that battery and curtails the same with it or without; and it counted hours in
  which a battery charged at its maximum as "at least this much" also in a system at *Full power*, whose
  rest goes out. What counts now follows from the systems alone: the battery of the PV array's own system, and
  those of subsystems that follow the house load together or share an output limit. Learning may use more hours
  from the next nightly run on. A system with the regulation *Self-consumption* and no battery is still not checked for
  the hours it held back (the *Installation* tab says "not used yet"). The household setting *Battery state of
  charge* still counts for every array.

## [0.5.0b2] - 2026-11-14

The second pre-release of 0.5.0: the *Installation* tab shows the installation as a flow diagram, and parts
can be moved to another system there. Learning is unchanged from 0.5.0b1.

### Added
- In the *Installation* tab, *Belongs to* moves a PV array, a battery or a system to another system without opening
  its form. The same rules apply as in the forms, and Noxcast reloads afterwards.

### Changed
- The *Installation* tab draws the installation as a flow diagram: PV arrays, systems with their batteries and limits,
  house and grid, with a dot per part for how far Noxcast computes its settings. Tapping a part shows its settings.
  The forms for systems, PV arrays and batteries show the same diagram on top.

## [0.5.0b1] - 2026-11-14

The first pre-release of 0.5.0. The update converts the configuration into systems and changes which hours learning
uses, so it runs through a nightly learning run before 0.5.0. After the update, check the Repairs notices and the new
*Installation* tab, which shows per setting how far it counts.

### Added
- Systems: a new entry *System* describes how modules and batteries reach the house: an inverter, a device with PV
  and battery, a battery at the house grid, devices that coordinate (e.g. EcoFlow Stream), or several systems summed
  up for the overview. Templates fill in the settings (output limit, per phase, regulation, when the battery is full,
  where the battery charges from, batteries balancing each other); a system can hold subsystems that share its
  limit. Every PV array and every battery belongs to a system, chosen in its own form.
- A new panel tab *Installation* shows the installation as entered (household, systems, subsystems, PV arrays,
  batteries) and per setting whether Noxcast computes it exactly, simplified or not yet. Settings that do not count
  yet are stored and count in later versions without new input.
- The household's feed-in can be limited to a value in W, besides free and none. The limit is stored now and counts
  in a later version.
- A Repairs notice asks which PV arrays charge a battery when the update could not tell (see below).
- The output limit of a system without a battery counts: hours at it are "at least this much" in learning, and it
  caps the PV forecast of a system with one PV array (with several, the forecast is not capped yet).
- Subsystems with batteries that share their system's output limit (e.g. EcoFlow Stream Ultra and AC Pro behind
  800 W) deliver together at most that limit in the battery forecast.
- A battery charging at its maximum power may hold PV back where the rest cannot go out (the system covers the house
  load, an output limit holds, or zero export): learning counts those hours as "at least this much", and the
  correction of today's forecast does not read them as clouds. It needs the battery power sensor and the maximum
  charge power, and applies from the next learning run (`noxcast.relearn` applies it at once).

### Changed
- A full battery leaves hours out of learning only for the PV arrays it can curtail: those of its own system, of
  subsystems that cover the house load together with it, and of subsystems without a battery under a shared output
  limit; with zero export a battery at the house grid counts for every array. An array elsewhere keeps learning from
  those hours, and an array whose system battery is entered now leaves its full hours out even without the sensors
  in the main entry. A battery whose upper limit comes from an entity counts as full from that limit. The battery
  state of charge sensors in the main entry still count for every array; remove them there once all batteries are
  entered with their systems, then run `noxcast.relearn`.
- Entering or changing the output limit of a system without a battery relearns its PV arrays from the history.
- Migrated automatically, nothing to do in most cases: the configuration becomes systems on the
  first start. Every PV array gets a system of its own; a battery with a PV array behind its inverter becomes a
  system *PV with battery in one device* with that array and its output limit; an AC battery a system *Battery at
  the house grid*; two or more batteries become subsystems of a system *Batteries* that balance each other, as they
  were simulated before. *Surplus is fed into the grid* becomes the feed-in *free* or *none*. Forecasts, learning
  and entities stay as they were. A DC battery without a PV array gets a Repairs notice: choose its system in the
  PV arrays behind it, or change it to *Battery at the house grid*.
- The battery form no longer has *Coupling* and *Shared inverter*: where the battery sits and the output limit are
  set on its system. A battery added without a system gets one of its own at the house grid (default efficiency
  90 %, as AC before); choose *PV with battery in one device* for a battery before the output (95 %).
- A system's template can be changed; the output limit and the other values the new template does not set are
  kept.

### Fixed
- The shade area in the day card keeps the shape of the shadow once the hours have passed. It could swell into a
  hump or shrink where a shaded hour produced more or less than forecast, although that mostly showed how well the
  shadow edge was learned, not the weather. The loss to shade now follows how bright the day was as a whole.

## [0.4.0] - 2026-11-13

All changes since 0.3.1: the pre-release 0.4.0b1 (its single steps are listed in
[CHANGELOG.md](https://github.com/TelosNox/noxcast/blob/main/CHANGELOG.md)) and, since then, the battery level in
the day card, a full battery just below its upper limit and the limit step in the day view. Nothing needs to be done
after the update; arrays without a power limit learn as before.

### Added
- Noxcast suggests a power limit when the measurements show one: if every power sensor of a PV array stays flat at
  or near its maximum on several days while the sun would have changed the power, and never goes above it, a Repairs notice
  asks whether to set that maximum as the array's *Power limit* (*Set limit*, *Other value*, *There is no limit*).
  Nothing changes until you answer; "There is no limit" stops the notice until the level moves.
- PV arrays can have a power limit (*Power limit* in the array's settings): when an MPPT input or a micro-inverter
  lets through less than the modules deliver, the forecast, *Expected today*, the P10–P90 range and the battery
  forecast are capped at it. The cap comes last, so the correction during the day and the range still see the
  clouds. An hour that reaches the limit only for part of the time loses only that part. The forecast sensors show
  `limit_w` and `limited_wh` (energy above the limit), and the forecast archive marks hours at the limit.
- The forecast archive keeps, for each hour of tomorrow, how far the runs of the weather ensembles (ICON-EPS,
  ECMWF ENS) spread. Noxcast does not use it yet: after a few weeks it shows whether the range of a forecast
  can tell sure days from unsure ones better than now. One more request to Open-Meteo every 3 hours.
- The forecast archive also keeps, for each day from now on, the published P10–P90 range, the split of the
  irradiance into direct and diffuse for each weather model, and the intraday correction applied each hour. Nothing
  uses them yet: they allow seasonal checks of the range and the corrections and a fair comparison of weather
  sources later.

### Changed
- Arrays with a power limit learn efficiency and shade correctly from hours at the limit: such an hour counts as
  "at least this much" instead of as the real output, which made the efficiency too low and midday look shaded.
  Sun positions where most clear hours were at the limit show no shade on the panel's map and the shading image,
  marked *at the power limit*. With a limit far below what the modules deliver, the efficiency comes from low sun
  and may be a few percent off; where even those hours do not show it, the typical 90 % is used and the panel says
  so. Setting or changing a limit relearns the array at once. The diagnostics' hour table gets an `at_limit` column.
  Arrays without a limit learn exactly as before.
- Panel, Overview: *So far* and the badge at the top (*As forecast*, *Sunnier* or *Duller than forecast*) compare
  the measured hours with the morning forecast. Before, they compared with the latest forecast, which follows the
  measured hours during the day, so a day far below the morning forecast could still show *As forecast*.
- The forecast archive keeps 400 days instead of 120, and the *Day* page goes back as far. The range (P10–P90) and
  the *Forecast accuracy* page still use the last 120 days, so nothing changes there. The archive grows to about
  9 MB over a year with two arrays.
- The day card shows a full battery in the battery level instead of as boxes: ahead, the simulated line and a soft
  tint below it turn amber in the hours in which the battery is full and surplus is lost, from the moment it is
  full; hours in which that happens only with more sun (PV at P90) are hatched. Surplus above a battery's charge
  power while it still has room is not marked. Hovering an hour shows how much is lost. Past hours and the "almost full"
  marking are no longer shown. The legend says *full, surplus lost* and *full with more sun*.

### Fixed
- The shade loss in the day card no longer shows a peak above what the sun can deliver: in a shaded hour that
  produced a little more diffuse light than forecast, the loss was scaled up with it. The output without shade that the
  card draws now stays below the unshaded clear-sky output.
- The correction of today's forecast from the measured hours no longer reads PV cut by a full battery as clouds.
  Before, a battery that was full at noon lowered the expected PV for the rest of the day. An hour in which a
  battery reached *Battery considered full at* now only counts when it was sunnier than forecast;
  if every recent hour was cut and duller than forecast, today's forecast stays as it is. This needs *Battery state
  of charge sensors* in the settings.
- A battery that stops charging just below its upper limit now counts as full: while there is surplus, a battery
  within 2 percentage points of its limit takes nothing more in the battery forecast, so *Full at*, the day card's
  warning and the panel's *Battery & surplus* show the surplus as lost from now on instead of expecting it to fit the
  last percent. With several batteries this applies to each one on its own.
- Panel, Day: for an array with a power limit, *How the hour comes about* and the energy flow end with the step
  *Limit* at the capped forecast. Before, the steps ended at the value without the limit, above the forecast in the
  chart.

## [0.4.0b1] - 2026-11-13

The first pre-release of 0.4.0. Arrays with a power limit learn differently, so it runs through a nightly learning
run before 0.4.0. Nothing needs to be done after the update; arrays without a power limit learn as before.

### Added
- Noxcast suggests a power limit when the measurements show one: if every power sensor of a PV array stays flat at
  or near its maximum on several days while the sun would have changed the power, and never goes above it, a Repairs notice
  asks whether to set that maximum as the array's *Power limit* (*Set limit*, *Other value*, *There is no limit*).
  Nothing changes until you answer; "There is no limit" stops the notice until the level moves.
- PV arrays can have a power limit (*Power limit* in the array's settings): when an MPPT input or a micro-inverter
  lets through less than the modules deliver, the forecast, *Expected today*, the P10–P90 range and the battery
  forecast are capped at it. The cap comes last, so the correction during the day and the range still see the
  clouds. An hour that reaches the limit only for part of the time loses only that part. The forecast sensors show
  `limit_w` and `limited_wh` (energy above the limit), and the forecast archive marks hours at the limit.
- The forecast archive keeps, for each hour of tomorrow, how far the runs of the weather ensembles (ICON-EPS,
  ECMWF ENS) spread. Noxcast does not use it yet: after a few weeks it shows whether the range of a forecast
  can tell sure days from unsure ones better than now. One more request to Open-Meteo every 3 hours.
- The forecast archive also keeps, for each day from now on, the published P10–P90 range, the split of the
  irradiance into direct and diffuse for each weather model, and the intraday correction applied each hour. Nothing
  uses them yet: they allow seasonal checks of the range and the corrections and a fair comparison of weather
  sources later.

### Changed
- Arrays with a power limit learn efficiency and shade correctly from hours at the limit: such an hour counts as
  "at least this much" instead of as the real output, which made the efficiency too low and midday look shaded.
  Sun positions where most clear hours were at the limit show no shade on the panel's map and the shading image,
  marked *at the power limit*. With a limit far below what the modules deliver, the efficiency comes from low sun
  and may be a few percent off; where even those hours do not show it, the typical 90 % is used and the panel says
  so. Setting or changing a limit relearns the array at once. The diagnostics' hour table gets an `at_limit` column.
  Arrays without a limit learn exactly as before.
- Panel, Overview: *So far* and the badge at the top (*As forecast*, *Sunnier* or *Duller than forecast*) compare
  the measured hours with the morning forecast. Before, they compared with the latest forecast, which follows the
  measured hours during the day, so a day far below the morning forecast could still show *As forecast*.
- The forecast archive keeps 400 days instead of 120, and the *Day* page goes back as far. The range (P10–P90) and
  the *Forecast accuracy* page still use the last 120 days, so nothing changes there. The archive grows to about
  9 MB over a year with two arrays.

### Fixed
- The shade loss in the day card no longer shows a peak above what the sun can deliver: in a shaded hour that
  produced a little more diffuse light than forecast, the loss was scaled up with it. The output without shade that the
  card draws now stays below the unshaded clear-sky output.
- The correction of today's forecast from the measured hours no longer reads PV cut by a full battery as clouds.
  Before, a battery that was full at noon lowered the expected PV for the rest of the day. An hour in which a
  battery reached *Battery considered full at* now only counts when it was sunnier than forecast;
  if every recent hour was cut and duller than forecast, today's forecast stays as it is. This needs *Battery state
  of charge sensors* in the settings.

## [0.3.1] - 2026-11-09

All changes since 0.3.0, tested in the pre-release 0.3.1b1 (its single steps are listed in
[CHANGELOG.md](https://github.com/TelosNox/noxcast/blob/main/CHANGELOG.md)). Nothing needs to be done after the
update.

### Changed
- Panel, Overview: the chart of today looks like the one on the *Day* page: measured hours as a solid area, the
  expectation for the rest of the day pale, smooth curves, the forecast dashed and clear sky as a dotted upper
  bound.
- Panel, Overview: *Expected today* and *Rest of today* show two decimals, *So far* one like the other forecasts;
  *So far* says until which full hour it counts, which is why it and *Rest of today* do not add up to *Expected
  today* during the current hour.
- Panel, Overview: *Power now* is shown in W below 1 kW and in kW with two decimals above.
- Panel, Day: the day's main value and the main value of each group show two decimals; forecasts, ranges and the
  energy flow keep one. The scale of the chart is in kW.
- Dashboard card: the large actual value of today shows two decimals, and power in kW two decimals.

### Fixed
- Consumer planning no longer recommends a window without surplus, such as tomorrow at midnight in winter. When no
  start gets at least 5 % of the run from surplus, *Best window today* and *Best window tomorrow* are unknown, and
  the Overview shows *No surplus* instead of *Better wait* when there is none now either.
- *Forecast today* of an array added after 6:00 followed every new weather forecast until midnight, and the total
  with it. It is now fixed at the array's first update; `fixed_at` shows that time, for the total the latest fix.
- Panel, Overview: the actual curve no longer runs out of the chart on the left, and the top scale value is no
  longer cut off; the scale now sits inside the right edge, without the zero, as on the dashboard card.
- Panel, Overview: the line under *Power now* shows the expected power of this hour, the value the chart draws,
  instead of the morning forecast.

## [0.3.1b1] - 2026-11-08

The first pre-release of 0.3.1. It stores when an array added during the day was fixed, so it runs through a
nightly learning run before 0.3.1.

### Changed
- Panel, Overview: *Expected today*, *So far* and *Rest of today* show two decimals; *So far* says until which full
  hour it counts, which is why it and *Rest of today* do not add up to *Expected today* during the current hour.
- Panel, Overview: *Power now* is shown in W below 1 kW, as on the dashboard card, and in kW with two decimals
  above; the dashboard card also shows kW with two decimals now.

### Fixed
- *Forecast today* of an array added after 6:00 followed every new weather forecast until midnight, and the total
  with it. It is now fixed at the array's first update; `fixed_at` shows that time, for the total the latest fix.
- Panel, Overview: the actual curve no longer runs out of the chart on the left, and the top scale value is no
  longer cut off; the scale now sits inside the right edge, without the zero, as on the dashboard card.
- Panel, Overview: the line under *Power now* shows the expected power of this hour, the value the chart draws,
  instead of the morning forecast.

## [0.3.0] - 2026-11-08

All changes since 0.2.0, tested in the pre-releases 0.3.0b1 to 0.3.0b3 (their single steps are listed in
[CHANGELOG.md](https://github.com/TelosNox/noxcast/blob/main/CHANGELOG.md)). The first learning run after the update relearns
the geometry check and, with the satellite filter, the efficiency; nothing needs to be done.

### Added
- Panel: a new start tab *Overview* (*Übersicht*) with what is due today and in the days ahead: today expected, so
  far against its forecast, rest of today and PV power now with the day's course; for flexible consumers whether to
  start now and the best windows; the battery's state of charge, full and empty times and lost surplus; the next
  days; yesterday's forecast against actual and the error of the last 14 days; a status line with sensors that
  report no values. Each part links to the tab that explains it. Live values update in place without reloading the
  page.
- Panel, Diagnostics: shows the installed Noxcast version.

### Changed
- Panel: *Learned* is no longer the start tab; inside an array the way back reads "All arrays".
- Day view, groups: each group's course now shows, like the chart above, which part is measured (strong) and which
  is still forecast (faint), with a line at the current time.
- Forecast accuracy, "Weather or model?": the daily bars now show the weather and model part in kWh instead of as a
  share of that day's actual yield. A dark day with little yield no longer shows a huge model part for a few hundred
  Wh. The help text explains that the model part also contains the satellite's measurement errors (e.g. in fog), so
  a single day says little about the model.
- Day view: the deviation from the day-ahead forecast (today: the 6 am forecast) is no longer green when more came
  than forecast and red when less came. Its colour now shows how large the miss is, measured against what the array
  would give under a clear sky: no colour below 10 %, yellow from 10 %, red from 25 %. A +90 % on a dark November
  day with a few hundred Wh therefore stays calm, and a big miss in either direction stands out. The tooltip gives
  the miss in kWh.

### Fixed
- Learned values: the sky view shows "not learned yet" instead of 100 % while there are too few overcast hours to
  learn it (the forecast keeps assuming a free sky until then). The learned sensor has a new attribute
  `sky_view_learned`. Arrays learned before this version show the old value until the next nightly learning run.
- Satellite filter: the efficiency is learned only from hours whose sun position the shading map has learned as
  free. Before, positions the map did not know yet counted as unshaded, so soft shade there (trees) pulled the
  efficiency down and the direction factor up to its limit. The geometry check, with or without the satellite
  filter, also keeps away from shaded cells and needs free hours on both sides of the modules' direction, so
  "Check geometry" no longer appears just because trees shade one side. Takes effect with the next learning run.
- A forecast update during a learning run no longer interferes with the forecast archive. Before, this could
  rarely make the backtest or the saving of the archive fail, for example with a manual relearn around midnight.

## [0.3.0b3] - 2026-11-07

The third pre-release of 0.3.0. The sections below list what changed since 0.3.0b2.

### Changed
- Forecast accuracy, "Weather or model?": the daily bars now show the weather and model part in kWh instead of as a
  share of that day's actual yield. A dark day with little yield no longer shows a huge model part for a few hundred
  Wh. The help text explains that the model part also contains the satellite's measurement errors (e.g. in fog), so
  a single day says little about the model.
- Day view: the deviation from the day-ahead forecast (today: the 6 am forecast) is no longer green when more came
  than forecast and red when less came. Its colour now shows how large the miss is, measured against what the array
  would give under a clear sky: no colour below 10 %, yellow from 10 %, red from 25 %. A +90 % on a dark November
  day with a few hundred Wh therefore stays calm, and a big miss in either direction stands out. The tooltip gives
  the miss in kWh.

## [0.3.0b2] - 2026-11-07

The second pre-release of 0.3.0. The sections below list what changed since 0.3.0b1.

### Fixed
- A forecast update during a learning run no longer interferes with the forecast archive. Before, this could
  rarely make the backtest or the saving of the archive fail, for example with a manual relearn around midnight.

## [0.3.0b1] - 2026-11-07

The first pre-release of 0.3.0. It changes how the efficiency is learned, so it runs through a nightly learning run
before 0.3.0.

### Added
- Panel: a new start tab *Overview* (*Übersicht*) with what is due today and in the days ahead: today expected, so
  far against its forecast, rest of today and PV power now with the day's course; for flexible consumers whether to
  start now and the best windows; the battery's state of charge, full and empty times and lost surplus; the next days; yesterday's
  forecast against actual and the error of the last 14 days; a status line with sensors that report no values. Each
  part links to the tab that explains it. Live values update in place without reloading the page.
- Panel, Diagnostics: shows the installed Noxcast version.

### Changed
- Panel: *Learned* is no longer the start tab; inside an array the way back reads "All arrays".
- Day view, groups: each group's course now shows, like the chart above, which part is measured (strong) and which
  is still forecast (faint), with a line at the current time.

### Fixed
- Learned values: the sky view shows "not learned yet" instead of 100 % while there are too few overcast hours to
  learn it (the forecast keeps assuming a free sky until then). The learned sensor has a new attribute
  `sky_view_learned`. Arrays learned before this version show the old value until the next nightly learning run.
- Satellite filter: the efficiency is learned only from hours whose sun position the shading map has learned as
  free. Before, positions the map did not know yet counted as unshaded, so soft shade there (trees) pulled the
  efficiency down and the direction factor up to its limit. The geometry check also keeps away from shaded cells
  and needs free hours on both sides of the modules' direction, so "Check geometry" no longer appears just
  because trees shade one side. Takes effect with the next learning run.

## [0.2.0] - 2026-11-07

All changes since 0.1.0, tested in the pre-releases 0.2.0b1 to 0.2.0b4 (their single steps are listed in
[CHANGELOG.md](https://github.com/TelosNox/noxcast/blob/main/CHANGELOG.md)). One change needs action: see Breaking.

### Breaking
- "Forecast remaining today" is now "Expected remaining today" ("Erwartung Rest heute" in German), with a new entity
  ID such as `sensor.noxcast_expected_remaining_today` (in German `sensor.noxcast_erwartung_rest_heute`), per array
  as well. It has always been the rest of "Expected today", recomputed with every update, not the rest of the
  forecast fixed at 6 am. The old sensors (`sensor.noxcast_forecast_remaining_today`, in German
  `sensor.noxcast_prognose_rest_heute`) are removed with their customisations; replace their entity IDs in
  automations and dashboards. Their recorded history stays under the old ID until the recorder purges it.

### Added
- "Compare weather models" in the forecast accuracy view: on request, Noxcast fetches what every offered weather
  model forecast one day ahead over the past year, runs it through your learned model and compares each model and
  each averaged pair with what your arrays produced. It ranks them by daily error, shows where they differ (by
  weather and by month) and recommends a change only when it holds on days that were not used to pick it. Nothing
  is changed automatically. A run asks Open-Meteo once per model with pauses, stops at once if Open-Meteo reports
  its request limit, and after a successful run the next one is possible after 7 days.

### Changed
- The weather card shows today the same yield as the sensor "Expected today" (measured so far plus the corrected
  rest of the day) instead of a running weather forecast that appeared nowhere else. The new card option
  `pv_today: forecast` shows the morning forecast instead, as the sensor "Forecast today" does.
- "How the hour comes about" in the day view now explains the forecast the chart compares with: today the
  6 am forecast, for past days the day-ahead forecast. Before, it recomputed the hour with the latest weather and
  model, so its "Forecast" matched no line in the chart. Today it continues with what newer weather changed
  ("Newer weather", "Latest forecast"), today's correction and the actual value. The values are in Wh, the energy of
  that hour. The derivation is stored from this version on: days archived before are recomputed with today's model
  and marked "Today's model".
- The small charts under "Groups" in the day view cover the same daylight hours as the main chart instead of the
  whole day, share one scale so their heights compare, and show the group's own forecast (6 am today, day-ahead for
  past days) as a dashed line.
- The weather source chips in the accuracy view name the models of the issued forecast ("Issued (ICON + ECMWF
  IFS)" instead of "Main source") and say when the models were changed within the period. With a single model its
  chip includes the days it made the forecast alone. The "Open-Meteo" chip of days archived next to a weather
  entity is now "Open-Meteo (earlier comparison)".
- The archive keeps which weather models each day's forecast came from.
- An Open-Meteo refusal shows its reason in the log (for example that the daily request limit is exceeded), not
  only the HTTP status.
- When a Noxcast page gets no answer while loading its data, for example while Noxcast relearns after its settings
  changed, it explains that Noxcast is not answering and that the page tries again, instead of showing just
  "timeout".
- The consumer form and the README say which properties the power, energy and time sensors need.

### Fixed
- A consumer with an energy counter that is unknown between runs (common for the program energy of washers and
  dishwashers) no longer takes those hours out of learning the base load. Hours without a value now count as no
  consumption of that device. Such a device was learned from its run hours only and forecast too high; expect its
  forecast to drop after the next learning run. If a meter that keeps counting is unavailable for a while, those
  hours count as no consumption too, so what the device used meanwhile counts as base load, and the meter's catch-up
  lands in the next hour.
- With an energy sensor and an elapsed time, the power of a running program is now right for a meter that keeps
  counting too, not only for a counter that starts at 0 with each program.
- The forecast error sensor no longer blocks Home Assistant for about a second at start and on every update
  ("Updating state ... took 0.9 seconds" in the log). Its figures are now computed in the background at start and
  after the nightly learning run, which is when new actual values arrive.
- When Open-Meteo is busy (often "503 Service Unavailable" on the full and half hour), Noxcast keeps its stored
  weather of the last 24 hours and tries again one to three minutes later instead of waiting for the next update.
  The log shows one warning per outage, only when the retry fails too, and a note when Open-Meteo answers again.
- The learning status in the panel no longer flickers during a run: only its text, the stages and the button change
  until the run is done.
- The weather card updates only the outside values when the temperature or humidity sensor reports, instead of
  rebuilding the whole card.
- After a Home Assistant restart the weather card shows the PV yield per day again as soon as Noxcast has computed
  it. Before, it showed the days without PV until the next refresh 15 minutes later, or until the page was reloaded.
- A browser tab that stays open across a Home Assistant restart no longer logs "the name "noxcast-panel" has already
  been used" (or the same for a card). It keeps the loaded panel and cards until the page is reloaded.

### Removed
- The weather models ICON Global, ICON-EU and ICON-D2, which Open-Meteo discontinues on 30 November 2026. Where
  one of them was selected, ICON (`icon_seamless`) takes its place automatically.

## [0.2.0b4] - 2026-11-07

The fourth pre-release of 0.2.0. The sections below list what changed since 0.2.0b3.

### Changed
- When a Noxcast page gets no answer while loading its data, for example while Noxcast relearns after its settings
  changed, it explains that Noxcast is not answering and that the page tries again, instead of showing just
  "timeout".
- The consumer form and the README say which properties the power, energy and time sensors need.

### Fixed
- A consumer with an energy counter that is unknown between runs (common for the program energy of washers and
  dishwashers) no longer takes those hours out of learning the base load. Hours without a value now count as no
  consumption of that device. Such a device was learned from its run hours only and forecast too high; expect its
  forecast to drop after the next learning run. If a meter that keeps counting is unavailable for a while, those
  hours count as no consumption too, so what the device used meanwhile counts as base load, and the meter's catch-up
  lands in the next hour.
- With an energy sensor and an elapsed time, the power of a running program is now right for a meter that keeps
  counting too, not only for a counter that starts at 0 with each program.

## [0.2.0b3] - 2026-11-07

The third pre-release of 0.2.0. The section below lists what changed since 0.2.0b2.

### Fixed
- The forecast error sensor no longer blocks Home Assistant for about a second at start and on every update
  ("Updating state ... took 0.9 seconds" in the log). Its figures are now computed in the background at start and
  after the nightly learning run, which is when new actual values arrive.
- When Open-Meteo is busy (often "503 Service Unavailable" on the full and half hour), Noxcast keeps its stored
  weather of the last 24 hours and tries again one to three minutes later instead of waiting for the next update. The log shows one warning per outage, only when the
  retry fails too, and a note when Open-Meteo answers again.

## [0.2.0b2] - 2026-11-06

The second pre-release of 0.2.0. The section below lists what changed since 0.2.0b1.

### Fixed
- The learning status in the panel no longer flickers during a run: only its text, the stages and the button change
  until the run is done.
- The forecast accuracy view no longer flickers while a weather model comparison is going: only its progress and
  button change until the result is there.
- The weather card updates only the outside values when the temperature or humidity sensor reports, instead of
  rebuilding the whole card.

## [0.2.0b1] - 2026-11-06

The first pre-release of 0.2.0. The sections below list what changed since 0.1.0.

### Added
- "Compare weather models" in the forecast accuracy view: on request, Noxcast fetches what every offered weather
  model forecast one day ahead over the past year, runs it through your learned model and compares each model and
  each averaged pair with what your arrays produced. It ranks them by daily error, shows where they differ (by
  weather and by month) and recommends a change only when it holds on days that were not used to pick it. Nothing
  is changed automatically. A run asks Open-Meteo once per model with pauses, stops at once if Open-Meteo reports
  its request limit, and after a successful run the next one is possible after 7 days.

### Changed
- The weather card shows today the same yield as the sensor "Expected today" (measured so far plus the corrected
  rest of the day) instead of a running weather forecast that appeared nowhere else. The new card option
  `pv_today: forecast` shows the morning forecast instead, as the sensor "Forecast today" does.
- The weather source chips in the accuracy view name the models of the issued forecast ("Issued (ICON + ECMWF
  IFS)" instead of "Main source") and say when the models were changed within the period. With a single model its
  chip includes the days it made the forecast alone. The "Open-Meteo" chip of days archived next to a weather
  entity is now "Open-Meteo (earlier comparison)".
- The archive keeps which weather models each day's forecast came from.
- An Open-Meteo refusal shows its reason in the log (for example that the daily request limit is exceeded), not
  only the HTTP status.
- "How the hour comes about" in the day view now explains the forecast the chart compares with: today the
  6 am forecast, for past days the day-ahead forecast. Before, it recomputed the hour with the latest weather and
  model, so its "Forecast" matched no line in the chart. Today it continues with what newer weather changed
  ("Newer weather", "Latest forecast"), today's correction and the actual value. The values are in Wh, the energy of
  that hour. The derivation is stored from this version on: days archived before are recomputed with today's model
  and marked "Today's model".
- The small charts under "Groups" in the day view cover the same daylight hours as the main chart instead of the
  whole day, share one scale so their heights compare, and show the group's own forecast (6 am today, day-ahead for
  past days) as a dashed line.
- **Breaking:** "Forecast remaining today" is now "Expected remaining today" ("Erwartung Rest heute" in German),
  with a new entity ID such as `sensor.noxcast_expected_remaining_today` (in German
  `sensor.noxcast_erwartung_rest_heute`), per array as well. It has always been the rest of "Expected today",
  recomputed with every update, not the rest of the forecast fixed at 6 am. The old sensors
  (`sensor.noxcast_forecast_remaining_today`, in German `sensor.noxcast_prognose_rest_heute`) are removed with
  their customisations; replace their entity IDs in automations and dashboards. Their recorded history stays under
  the old ID until the recorder purges it.

### Removed
- The weather models ICON Global, ICON-EU and ICON-D2, which Open-Meteo discontinues on 30 November 2026. Where
  one of them was selected, ICON (`icon_seamless`) takes its place automatically.

## [0.1.0] - 2026-11-05

The first stable release. It contains everything from the pre-releases 0.1.0b1 to 0.1.0b5, listed in
[CHANGELOG.md](https://github.com/TelosNox/noxcast/blob/main/CHANGELOG.md): a PV forecast per array and in total for
up to 7 days with a P10–P90 band, nightly learning of efficiency, shade, reflection and temperature loss from your own
history, a day-ahead accuracy archive, and optionally a house load forecast, a battery simulation and the best time for
flexible consumers, shown in a sidebar panel, a day card and a weather card. Changes since 0.1.0b5:

### Fixed
- "Prediction and reality" in Battery & surplus compares when the battery is empty for the night: from when it
  stays at its lower limit until it charges again. Before, a battery that was empty in the morning showed "empty" in
  the morning in prediction and actual, so the evening was never compared. Days on which the battery stayed at its
  lower limit all day are marked "not charged". A new figure shows how often the prediction got the night right:
  empty, lasts the night, or not charged. Predictions stored before this version get no empty comparison.
- While a learning run started with "Learn again now" is going, the panel no longer rebuilds the whole page every
  few seconds. Only the learning status updates; the rest is redrawn once when the run is done.
  If Home Assistant restarts during the run, the status picks up again instead of staying on "running".

## [0.1.0b5] - 2026-11-05

The last pre-release before the first stable version 0.1.0. The sections below list what changed since 0.1.0b4.

### Added
- Forecast sensors for 3 to 6 days ahead, per array and in total, as far as the configured forecast days reach. They
  are disabled at first: enable the ones you need under the Noxcast device. They have no P10–P90, since that band is
  learned from day-ahead forecasts.
- "Learned" starts with a learning status: when the last run was and how long it took, when the next one runs, and per
  PV array how far learning has come (efficiency still provisional, shading map still filling over the year, or
  learned), with the numbers behind it. Administrators can start a new learning run there and see when it is done.
- Noxcast reports problems under Settings → System → Repairs: no PV array added yet, configured sensors that no longer
  exist, no weather forecast for more than a day, and PV arrays whose measurements do not fit their configuration.
  Each report disappears once the problem is solved. Before, these were visible only in the panel's diagnostics.
- The panel tells how to add the first PV array instead of only saying that none is learned yet.
- Noxcast has its own icon: a sun on its daily arc under a night sky, shown under Devices & services and in
  HACS.
- Batteries of balcony systems can have the output limit of their inverter (e.g. 800 W, or 1600 W with several
  phases) and the PV array on the same inverter. The battery forecast then lets the battery deliver only what is
  left under the limit next to its PV, and PV above the limit charges the battery even while the house draws from
  the grid. Before, the forecast emptied such a battery faster than it can.
- The README is available in German as well: [README.de.md](README.de.md).

### Changed
- The sidebar panel shows the Load and Battery tabs only when a house load sensor or a battery is set up.
- On a phone, the panel's sections sit in a row of their own below the menu, each with its icon and a short name,
  so every section can be told apart without trying them.
- Shorter forms. A PV array asks for its mounting (free behind, on the roof, in the roof) instead of a cell heating in
  K; the date, the temperature coefficient and an own heating value are under "Advanced". A consumer is set up in two
  steps, and the second shows only the fields of its timing. A battery shows name, sensor, capacity and coupling; limits,
  power and a shared inverter are in sections. Existing entries keep their values.

### Fixed
- The weather entity's daily forecast shows the full week everywhere. West of UTC (e.g. in the Americas), and
  east of it in the first hours after local midnight, the last day was missing.
- Reconfiguring Noxcast (Settings → Devices & services → Noxcast → Reconfigure) reloads it once instead of twice and
  keeps working with Home Assistant 2026.12, which refuses the double reload. Home Assistant 2026.6 to 2026.11 log a
  warning about it.
- The weather card no longer stays on "No weather from Noxcast yet" after Home Assistant restarts. It asks again
  until Noxcast is up and picks the weather up again after a reconnect, without reloading the page.
- The day card no longer shows an empty day after Home Assistant restarts. While Noxcast is still starting it asks again
  within seconds instead of waiting for its next regular refresh, and then loads the house load, battery and weather
  of the day as well.
- Without a house load sensor, the day card no longer draws a battery forecast that only ever charges. It shows the
  measured state of charge and no estimate ahead, because the battery's discharge is not known.
- Without a grid sensor, "Where the energy went" on the day card calls the export "Grid (rest)" instead of "Grid". It is
  not measured but what is left of the balance, so it also contains what a battery without state of charge or an
  unmeasured consumer took.
- Diagnosis shows sensor states without needless decimals ("0 W" instead of "0.0 W").

## [0.1.0b4] - 2026-11-04

### Added
- Per flexible consumer, the best window today and tomorrow as sensors with the start time, and a binary sensor
  "Start now" that turns on while starting now gets at least a set PV share (default 70 %, per consumer) and nearly as
  much as the best window still to come today. Automations can use them as triggers directly, without templates.
- Diagnostics: each excluded period has an "Include again" button. It takes the period back into learning, and
  Noxcast learns again in the background. Before, a period excluded by mistake could not be undone.

### Changed
- The panorama under "Learned" is now the view a camera on the module would see, and you can swivel it: drag to look
  left, right, up and down, zoom with the mouse wheel or two fingers, and go back to the module's direction with one
  button. As on a photo, straight edges stay straight, so house walls, corners and roof edges look as they do on site.
  An obstacle just above the lowest sun of the year is continued, paler, down to the horizon, since houses stand on the
  ground. The edge of the module's own plane is now exact, and a triangle on the horizon marks where the module faces.
  The explanation beside the picture says what can be measured and what cannot.

### Fixed
- Saving a consumer or a battery confirmed "PV array saved".
- German texts call a PV array "PV-Gruppe" throughout; "Fläche" now only means one orientation within it.
- The weather card is named in English in the card picker when Home Assistant is set to English.

## [0.1.0b3] - 2026-11-04

### Added
- A "Panorama" view next to "Map" and "Year grid" under "Learned": the view from the module, direction across and height
  up at the same scale as the eye sees them. It shows the obstacles learned from the measurements, the horizon line
  where measurements are still missing, the module's own plane (roof, wall, railing) and the sun paths of June,
  March/September and December, so the learned shade can be compared with the real surroundings. If the edge of the own
  plane looks clearly different on site, tilt or azimuth are configured wrong.

## [0.1.0b2] - 2026-11-03

### Added
- The diagnostics download contains, per PV array, the hours learning used: measured power, clear-sky power, the
  satellite's clearness, temperature, shade and what each hour says about the efficiency. This shows where an
  implausible efficiency comes from. The download takes a few seconds longer, since it fetches the history again.
- Each array under "Learned" shows whether its configuration fits the measurements: the highest hourly power against
  the configured peak power, the efficiency per sun direction next to the one per month, and plain hints when the peak
  power, the sensor, the azimuth or the tilt look wrong. Such an array gets a "Check" badge, and the diagnostics tab
  lists it. Shown after the next learning run.

## [0.1.0b1] - 2026-11-02

### Added

- PV forecast per array and in total for up to 7 days, hourly, with a P10–P90 band, from Open-Meteo weather.
- Today's forecast fixed at 06:00, the expected day from measurements plus the corrected rest, and the remaining energy.
- Nightly learning from your own history: efficiency, shading map, reflection, direction factor, sky view and
  temperature loss.
- Accuracy view from a day-ahead archive, with the forecast error split into weather and model.
- A backtest of the current model on past days and on days it did not learn from.
- Optional house load forecast, battery simulation until the next charge start, and planning for flexible consumers.
- Sidebar panel, a day card, a weather card and a weather entity for dashboards.
- `noxcast.exclude_period` and `noxcast.relearn` services for administrators.
- A diagnostics section and download showing what data Noxcast reads and how complete it is.

### Fixed

- Day section: the lanes below the chart show the full array names instead of their first six characters. A long name
  reaches into the chart; a bar behind it stays faint, so its start remains visible. The tooltip of a bar names its array.
- Diagnostics and load forecast on a phone: long entity IDs wrap instead of being cut off.
- Day card: the list behind a figure shows a long name on two lines before shortening it, and the full name in a tooltip.
