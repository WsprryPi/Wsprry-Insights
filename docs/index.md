# Wsprry Insights operator manual

Wsprry Insights answers two questions about a WSPR slot. Which frames did your transmitters complete, and which receiving stations reported a decode that can be attributed to one of those frames? The command-line collector combines observations from your Pi and its enrolled Picos with public reception reports from wspr.live. It stores the results in PostgreSQL so you can review a slot later.

From Grafana Home, [open the station reception map](reception.md#station-reception-map) to see where your station was heard.

Start with [Install the collector](install-collector.md) for the supervised services. To add Insights to a working Pi and follow its first completed frame, use [First station](first-station.md).

1. [Run one slot](run-one-slot.md) walks through installation, station capture, and collection.
2. [Read the report](read-the-report.md) explains match decisions and frame counts.
3. [Collection coverage](collection-coverage.md) explains how to resume a capture, recognize gaps, and refresh corrected spots.
4. [Reception history](reception.md) covers scheduled spot collection, bounded backfill, and the Grafana reception dashboard.
5. [Transmission collection and timeline](transmission.md) covers station enrollment, durable delivery, recovery, and completed-executor lanes.
6. [Link a transmission to receiver reports](combined.md) connects a physical frame to attributed reports and coverage.
7. [Frequency consensus and manual settings](frequency.md) explains apparent offsets, evidence gates, and independent evaluation.

```{toctree}
:maxdepth: 2
:caption: Operator guide
:hidden:

install-collector
first-station
run-one-slot
read-the-report
collection-coverage
reception
transmission
combined
frequency
```
