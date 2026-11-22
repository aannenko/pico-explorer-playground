# Roadmap

The planned features below are goals, not commitments.

## Implemented

- **Navigation** — hardware buttons switch between views.
- **Sensor dashboard** — shows temperature, pressure, humidity and gas
  resistance, with 24-hour trends.
- **Countdown timer** — preset timers sound a buzzer even when another view is open.
- **Calendar** — shows ongoing and upcoming events in one agenda: local waste
  pickups and Open-Meteo warnings for precipitation, UV, air quality and pollen.

## Partially implemented

### Bus departures

The calendar does not yet show bus departures. The goal is to fetch live
Prague Integrated Transport departures directly from Golemio over HTTPS for
one configured stop, with an optional destination filter. An offline General
Transit Feed Specification (GTFS) timetable is a fallback for scheduled
departures only; it cannot report delays.

- **TLS memory:** The allocation failure was reproduced on official Pico W
  firmware. The upstream proposal to reserve TLS record buffers at startup
  for reuse across sockets is [micropython/micropython#19995](https://github.com/micropython/micropython/issues/19995).
  If the firmware adds support, verify that repeated HTTPS connections succeed
  while the display and weather streams are running.
- **API token:** Verify Golemio's certificate and hostname before sending the
  token. Reject redirects without a second request and keep the socket timeout
  in effect. The bundled HTTP client does not provide these guarantees.
- **Response size:** Parse departures in bounded pieces and retain only as many
  as fit on screen. Any replacement transport must bound status and header
  lines, close sockets on parse failures, decode chunked responses and detect
  bodies shorter than their declared `Content-Length`.

## Planned

- **Web configuration** — let users define timers through a web page served
  by the Pico. A one-shot timer creates one event; a recurring timer creates
  a sequence of events on a schedule, such as daily or weekly. Users could
  define their own calendar streams this way, for example a work schedule.

- **Integer UI scaling** — use one whole-number scale factor across views so
  bitmap text and pixel-art icons stay crisp on larger panels, including the
  planned e-ink screen. Each view should check at startup that its layout fits.
  The [scaling plan](src/docs/ui-scaling-plan.md) lists what already scales,
  what needs to change and which decisions remain open.

## Deferred

- **Electricity tariff windows** — show peak, mid and low tariff periods from
  a static weekly schedule. Unlike waste pickups, tariff windows cover the
  whole week without gaps, so they likely need a separate schedule format.
  Day-ahead spot prices from ENTSO-E or OTE are a possible later alternative.
