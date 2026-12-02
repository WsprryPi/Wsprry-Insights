# Third-party notices

The [major-1 observation schema](wsprry_history/contract-1.schema.json) is an unmodified copy from WsprryPi. The descriptor in `tests/descriptor.json` reproduces its producer fixture. WsprryPi’s copyright and MIT permission notice accompany both the source tree and the Python distribution. [Upstream schema](https://github.com/WsprryPi/WsprryPi/blob/938c0ac0176a26dd247eff04d820e3305b744bfa/docs/development/history-observation/contract-1.schema.json) · [Producer fixtures](https://github.com/WsprryPi/WsprryPi/blob/938c0ac0176a26dd247eff04d820e3305b744bfa/docs/development/history-observation/fixtures.json) · [Original license](licenses/WsprryPi-MIT.txt)

The matcher implements the WSPR callsign hash using Bob Jenkins’s lookup3/hashlittle algorithm with seed 146 and a 15-bit result. The parity suite builds the Pi and Pico reference encoders from separately supplied source checkouts. The package contains the Insights matcher. [Pinned Pico encoding source](https://github.com/WsprryPi/WsprryPico/blob/19f751f91871f6f3de479f7e5a29a1490dbbfabe/src/encoding/wspr_plan.cpp)

Runtime dependencies are declared in [pyproject.toml](pyproject.toml) and distributed under their respective licenses. Use of public reception data is subject to the provider’s conditions. [WSPR Live](https://wspr.live/)

The handbook adapts the WsprryPi-Docs build setup, stylesheet, logo, antenna artwork, favicon, and accessible navigation under its MIT license. [Source revision](https://github.com/WsprryPi/WsprryPi-Docs/tree/051cf4656c82dc2d1b9e98982b2f3cd76bf97bd3) · [Original license](licenses/WsprryPi-Docs-MIT.txt)
