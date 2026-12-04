# WD10 per-receiver verification

The collector queries one enrolled transmitter spelling across all bands and receivers. The station dashboard pairs the ordinary report table with the locally cached WD10 decode table. The [handbook](../../docs/reception.md#collect-wd10-receiver-decodes) describes enrollment, polling, repair, and coverage.

## Source interpretation

Rob Robinett’s usage terms and the HamSCI references are recorded in the [roadmap](../../ROADMAP.md#wsprdaemon-per-receiver-reports). The implementation uses WD10 meter bands, reported integer Hz, and the string representation of fractional MHz. HamSCI reports that the integer Hz field can be floored and that the interpretation of the WD10 code varied historically. The parser uses code 2 for WSPR-2 from March 1, 2026 UTC and retains earlier source codes for inspection. The ten-minute upload allowance is a conservative initial policy. Provider upload latency remains unmeasured by Insights. [HamSCI’s WD10 client and field notes](https://github.com/HamSCI/wsprsonde.hamsci.org/blob/9802cb05794b25bd2bf259a7f0265a865e3bf26f/src/wsprsonde/wsprdaemon.py)

Each successful capture records the requested interval, time, total count, original row values, and multiplicity. A local identifier groups candidate revisions for review. Its uniqueness applies only to that local group. The upstream correction identity remains unconfirmed. An explicit repair publishes a new snapshot and preserves the earlier membership, including identical copies. Unknown receivers can be inspected before any device or oscillator is identified.

## Hardware-free acceptance

The disposable PostgreSQL fixture generates 43 receiver reports for AA0NT, attaches a synthetic native Pi completion derived from the pinned producer fixture, and supplies an ordinary spot from KX4AZ/T. The selected frame returns 43 WD10 decodes. Selecting KX4AZ/T returns one reporting callsign, five receiver designators, three KA9Q reports at 14,097,099 Hz, two Kiwi reports at 14,097,101 Hz, and a 2 Hz spread. Cross-source overlap for the ordinary spot remains unresolved. Receiver identities outside the five-receiver example are invented. [WD10 fixtures](../../tests/test_wd10.py)

The fixtures exercise successful empty slots, cached restart, interrupted and malformed responses, HTTP-200 ClickHouse exceptions, concurrent workers, enrollment withdrawal, duplicate and conflicting payloads, late uploads, unknown devices, and unmapped coordinates. The installed-role fixture runs publication as the packaged poller role and reads the dashboard views as the viewer. [Installed-role checks](../../tests/test_install_roles.py)

An isolated ClickHouse 25.8.33.6 instance served a synthetic `wsprdaemon.spots` table over HTTP. The production `backfill --wd10 AA0NT --once` path published the 43 rows to PostgreSQL 17 and marked the interval complete. A separate Grafana 12.3.0 instance imported the station dashboard and executed all four selectors and seven panels using viewer grants. Its selected frame returned 43 direct decodes, with five at KX4AZ/T and a 2 Hz spread. Both checks used isolated fixture services.

The full collector suite passed 104 tests on disposable PostgreSQL. The pinned Pi/Pico encoder suite passed 59 checks, and the strict Sphinx handbook build passed.

## Live AA0NT acceptance

On December 4, 2026 at 12:42:46 UTC (HTTP response date), one GET to [WD10](http://wd10.wsprdaemon.org) returned the AA0NT 20 m slot for December 1 at 20:00 UTC. WD10 returned HTTP 200 and 43 JSONEachRow records. Each record carried a window count of 43. The [complete response body](reception-evidence/wd10-aa0nt-20261201/response.ndjson) is 29,806 bytes with SHA-256 `c51e3e7ab3f47489302e4e6eb8a3b842a3ca698a660021c0101970ad694313c6`. The [response headers](reception-evidence/wd10-aa0nt-20261201/headers.txt) include the server date and query ID. Data courtesy of [WsprDaemon](http://wsprdaemon.org) and the receiving stations identified in each record.

```sql
SELECT *, count() OVER () AS insights_total, toUnixTimestamp(time) AS insights_slot,
       toString(frequency_mhz) AS insights_mhz
FROM wsprdaemon.spots
WHERE tx_sign = 'AA0NT' AND time = toDateTime('2026-12-01 20:00:00','UTC') AND band = 20
FORMAT JSONEachRow
```

The production WD10 worker replayed the saved body into disposable PostgreSQL 17. A synthetic completion derived from the pinned Pi fixture supplied the frame selector for this slot. Only the reception rows came from the live service. Grafana 12.3.0 imported the shipped station dashboard and ran its selectors and seven panels using the viewer grants. In the selected frame, the WD10 detail panel matched the full response row for row on reporting callsign (normalized to uppercase), receiver designator, integer Hz, and SNR. Each row had one copy. The raw response preserves the original spelling, including `w7wkr-k1`.

| Selected frame | Reporting callsigns | Distinct callsign/receiver pairs | WD10 decodes | Rob’s receiver count |
| --- | ---: | ---: | ---: | ---: |
| All stations | 35 | 43 | 43 | 43 |
| KX4AZ/T | 1 | 5 | 5 | 5 |

At KX4AZ/T, KA9Q_0, KA9Q_1, and KA9Q_2 reported 14,097,099 Hz, and KIWI_1 and KIWI_2 reported 14,097,101 Hz. Both counts and the 2 Hz difference between integer reports match Rob’s account. The dashboard uses the higher-precision frequency field for spread. It showed 1.8 Hz at KX4AZ/T (14,097,099.7 through 14,097,101.5 Hz) and 34.8 Hz across all reporting stations.

### KX4AZ/T dashboard screenshot

![Grafana showing AA0NT on 20 m at 20:00 UTC on December 1, 2026, with three KA9Q and two KiwiSDR decode rows for KX4AZ/T](reception-evidence/wd10-aa0nt-20261201/dashboard.png)

The dashboard credits WsprDaemon and the receiving stations beside the filters and in the receiver panel heading. The retaken screenshot shows both credits and all five receiver rows in one view. The **Reported Hz** column shows the integer frequency for each receiver. The screenshot uses the saved live response from [WsprDaemon](http://wsprdaemon.org) and receiving station KX4AZ/T.
