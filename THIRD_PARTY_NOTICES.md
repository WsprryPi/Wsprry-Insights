# Third-party notices

The [major-1 observation schema](wsprry_history/contract-1.schema.json) is an unmodified copy from WsprryPi. The descriptor in `tests/descriptor.json` reproduces its producer fixture. WsprryPi’s copyright and MIT permission notice accompany both the source tree and the Python distribution. [Upstream schema](https://github.com/WsprryPi/WsprryPi/blob/ed3308595acec6a25ada61853e6bc47a3f2d7712/docs/development/history-observation/contract-1.schema.json) · [Producer fixtures](https://github.com/WsprryPi/WsprryPi/blob/ed3308595acec6a25ada61853e6bc47a3f2d7712/docs/development/history-observation/fixtures.json) · [Original license](licenses/WsprryPi-MIT.txt)

The matcher implements the WSPR callsign hash using Bob Jenkins’s lookup3/hashlittle algorithm with seed 146 and a 15-bit result. The parity suite builds the Pi and Pico reference encoders from separately supplied source checkouts. The package contains the Insights matcher. [Pinned Pico encoding source](https://github.com/WsprryPi/WsprryPico/blob/317df179b25871a510cc7a22c1a4cce828f23646/src/encoding/wspr_plan.cpp)

Runtime dependencies are declared in [pyproject.toml](pyproject.toml) and distributed under their respective licenses. Use of public reception data is subject to the provider’s conditions. [WSPR Live](https://wspr.live/)

The handbook adapts the WsprryPi-Docs build setup, stylesheet, logo, antenna artwork, favicon, and accessible navigation under its MIT license. [Source revision](https://github.com/WsprryPi/WsprryPi-Docs/tree/051cf4656c82dc2d1b9e98982b2f3cd76bf97bd3) · [Original license](licenses/WsprryPi-Docs-MIT.txt)
