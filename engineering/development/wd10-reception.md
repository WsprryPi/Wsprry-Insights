# WD10 per-receiver fixture verification

The collector queries one enrolled transmitter spelling across all bands and receivers. The station dashboard pairs the ordinary report table with the locally cached WD10 decode table. The [handbook](../../docs/reception.md#collect-wd10-receiver-decodes) describes enrollment, polling, repair, and coverage.

## Source interpretation

Rob Robinett’s usage terms and the HamSCI references are recorded in the [roadmap](../../ROADMAP.md#wsprdaemon-per-receiver-reports). The implementation uses WD10 meter bands, reported integer Hz, and the string representation of fractional MHz. HamSCI reports that the integer Hz field can be floored and that the interpretation of the WD10 code varied historically. The parser uses code 2 for WSPR-2 from March 1, 2026 UTC and retains earlier source codes for inspection. The ten-minute upload allowance is a conservative initial policy. Provider upload latency remains unmeasured by Insights. [HamSCI’s WD10 client and field notes](https://github.com/HamSCI/wsprsonde.hamsci.org/blob/9802cb05794b25bd2bf259a7f0265a865e3bf26f/src/wsprsonde/wsprdaemon.py)

Each successful capture records the requested interval, time, total count, original row values, and multiplicity. A local identifier groups candidate revisions for review. Its uniqueness applies only to that local group. The upstream correction identity remains unconfirmed. An explicit repair publishes a new snapshot and preserves the earlier membership, including identical copies. Unknown receivers can be inspected before any device or oscillator is identified.

## Hardware-free acceptance

The disposable PostgreSQL fixture generates 43 receiver reports for AA0NT, attaches a synthetic native Pi completion derived from the pinned producer fixture, and supplies an ordinary spot from KX4AZ/T. The selected frame returns 43 WD10 decodes. Selecting KX4AZ/T returns one reporting callsign, five receiver designators, three KA9Q reports at 14,097,099 Hz, two Kiwi reports at 14,097,101 Hz, and a 2 Hz spread. Cross-source overlap for the ordinary spot remains unresolved. Receiver identities outside the five-receiver example are invented. [WD10 fixtures](../../tests/test_wd10.py)

The fixtures exercise successful empty slots, cached restart, interrupted and malformed responses, HTTP-200 ClickHouse exceptions, concurrent workers, enrollment withdrawal, duplicate and conflicting payloads, late uploads, unknown devices, and unmapped coordinates. The installed-role fixture runs publication as the packaged poller role and reads the dashboard views as the viewer. [Installed-role checks](../../tests/test_install_roles.py)

An isolated ClickHouse 25.8.33.6 instance served a synthetic `wsprdaemon.spots` table over HTTP. The production `backfill --wd10 AA0NT --once` path published the 43 rows to PostgreSQL 17 and marked the interval complete. A separate Grafana 12.3.0 instance imported the station dashboard and executed all four selectors and seven panels using viewer grants. Its selected frame returned 43 direct decodes, with five at KX4AZ/T and a 2 Hz spread. Both checks used isolated fixture services.

The full collector suite passed 104 tests on disposable PostgreSQL. The pinned Pi/Pico encoder suite passed 59 checks, and the strict Sphinx handbook build passed.

The public WD10 server, RF hardware, and station services were outside this verification. The remaining field check is the single-frame comparison described in the [requirements](../plans/wd10-reception.md#acceptance).
