# Phase 3B — Explore station history and evaluate a change

An operator starts from confirmed station completions, selects a WSPR frame, and inspects the individual reception reports. They can see whether reporters heard the signal high or low, whether one reporter heard it consistently across a period, and whether the same reporters heard a later transmission closer to its planned center.

## Evidence and scope

Use retained station history and ordinary wspr.live evidence. Identify frames by executor and physical key. Preserve the report identity, revision or archived extract provenance, signed offset, attribution decision, and collection coverage. Include out-of-window reports in the frame drill-down and retain ambiguous and unassigned observations with their reasons. Count independently attributed observations in the statistics. Receiver tolerance publication and numerical correction advice are outside this milestone.

## Operator acceptance

1. From the standard transmission timeline, select a dated completion and follow **View reports**. Preserve the database, executor selection, time range, and frame identity.
2. Inspect individual reporters and signed offsets, including outliers. Distinguish an unfetched or partial interval from a search that completed with no reports. Show completed frames even when no report is available.
3. For one selected frame, show how many distinct ordinary reporters heard it low, at center, and high. For the selected band and executor, show the number of completed frames, each reporter’s observations, signed range, median, and count in each direction. Percentages use observed frames for that reporter as the denominator.
4. Set an earlier frame as the baseline and select a later frame from the same executor and band. Pair identical reporter callsigns and give each one vote per frame. Show closer, unchanged distance, farther, and median change in absolute distance. Preserve each reporter’s before and after values. Empty overlap supplies no conclusion.
5. Verify navigation and numbers against the existing on-air evidence. Record the dataset bounds, missing evidence, and viewer permissions in the [field record](../development/phase-3-unattended-native-pi.md). The standard dashboards must work without station-specific SQL or hard-coded timestamps.

The comparison describes the selected transmissions. Receiver, propagation, and decoder effects can contribute. The operator controls settings through the station. This workflow requires no additional RF, upstream request, or poller activation for retained evidence.
