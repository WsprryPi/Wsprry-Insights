# Wsprry History operator manual

<img src="_static/WsprryPi_Logo.png" alt="WsprryPi raspberry and waveform logo" width="144">

Wsprry History answers two questions about a WSPR slot. Which frames did your transmitters complete, and which receiving stations reported a decode that can be attributed to one of those frames? The command-line collector combines observations from your Pi and its enrolled Picos with public reception reports from wspr.live. It stores the results in PostgreSQL so you can review a slot later.

1. [Run one slot](run-one-slot.md) walks through installation, station capture, and collection.
2. [Read the report](read-the-report.md) explains match decisions and frame counts.
3. [Collection coverage](collection-coverage.md) explains how to resume a capture, recognize gaps, and refresh corrected spots.

The collector runs on demand. Automatic polling, remote station forwarding, and Grafana dashboards are planned.

```{toctree}
:maxdepth: 2
:caption: Operator guide
:hidden:

run-one-slot
read-the-report
collection-coverage
```
