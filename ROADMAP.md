# Roadmap

The planned features below are goals, not commitments.

## Implemented

- **Navigation** — hardware buttons switch between views.
- **Sensor dashboard** — shows temperature, pressure, humidity and gas
  resistance, with 24-hour trends.
- **Countdown timer** — preset timers sound a buzzer even when another view is open.
- **Calendar** — shows ongoing and upcoming events in one agenda: local waste
  pickups and Open-Meteo warnings for precipitation, UV, air quality and pollen.
- **[Integer UI scaling](README.md#integer-ui-scaling)** — one whole-number
  setting scales bitmap text, pixel art, spacing and graphs across views.
  Each view checks at boot that its layout fits. A larger panel still
  needs its own driver and framebuffer budget.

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

- **Pimoroni Presto** — run the app on the Presto's 4" 480 × 480 panel at
  `UI_SCALE = 2`, drawn at native resolution rather than pixel-doubled. The
  port also needs the Presto's display setup and a present step, as its
  `PicoGraphics.update()` doesn't reach the panel; touch zones for the four
  button actions; the board's buzzer and I²C pins; and runtime detection of
  the board, its panel and the BME690.

- **Web configuration** — let users define timers through a web page served
  by the Pico. A one-shot timer creates one event; a recurring timer creates
  a sequence of events on a schedule, such as daily or weekly. Users could
  define their own calendar streams this way, for example a work schedule.

## Deferred

- **Electricity tariff windows** — show peak, mid and low tariff periods from
  a static weekly schedule. Unlike waste pickups, tariff windows cover the
  whole week without gaps, so they likely need a separate schedule format.
  Day-ahead spot prices from ENTSO-E or OTE are a possible later alternative.
