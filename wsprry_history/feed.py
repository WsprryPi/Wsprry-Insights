"""One bounded UTC WSPR slot from the public wspr.live receiver table."""

from urllib.parse import urlencode
from urllib.request import urlopen

from .matching import BANDS, NS, Spot
from .observation import load

ENDPOINT = "https://db1.wspr.live/"
MAX_ROWS = 10000
MAX_BYTES = 8 * 1024 * 1024
COLUMNS = [
    "id",
    "slot",
    "band",
    "rx_sign",
    "rx_loc",
    "tx_sign",
    "tx_loc",
    "frequency",
    "power",
    "snr",
    "drift",
    "version",
    "code",
]


def validate_window(slot, band):
    if (
        type(slot) is not int
        or slot < 0
        or slot > 4294967175
        or slot % 120
        or type(band) is not int
        or band not in BANDS
    ):
        raise ValueError("expected an aligned UTC two-minute slot and a supported wspr.live band")


def normalized(row):
    # Before the mode-code transition, code 1 includes FST4W. Keep the transition day unresolved.
    code = row["code"] if row["slot"] >= 1673913600 else None
    return Spot(
        row["slot"] * NS,
        row["frequency"],
        code,
        row["band"],
        row["tx_sign"],
        row["tx_loc"] or None,
        row["power"],
    )


def fetch(slot, band):
    validate_window(slot, band)
    query = (
        f"SELECT toString(id) AS spot_id, toUnixTimestamp(time) AS slot, band, rx_sign, rx_loc, "
        f"tx_sign, tx_loc, toString(frequency) AS hz, power, snr, drift, version, code "
        f"FROM wspr.rx WHERE band={band} AND time>=toDateTime({slot},'UTC') "
        f"AND time<toDateTime({slot + 120},'UTC') ORDER BY time,id LIMIT {MAX_ROWS + 1} FORMAT JSON"
    )
    with urlopen(ENDPOINT + "?" + urlencode({"query": query}), timeout=30) as response:
        if getattr(response, "status", 200) != 200:
            raise ValueError("incomplete wspr.live HTTP response")
        data = response.read(MAX_BYTES + 1)
        length = getattr(response, "headers", {}).get("Content-Length")
        if length is not None and int(length) != len(data):
            raise ValueError("incomplete wspr.live HTTP body")
    if len(data) > MAX_BYTES:
        raise ValueError("wspr.live response exceeds the byte limit")
    doc = load(data)
    if not isinstance(doc, dict):
        raise TypeError("expected a wspr.live result object")
    rows = doc["data"]
    if (
        not isinstance(rows, list)
        or len(rows) > MAX_ROWS
        or type(doc["rows"]) is not int
        or doc["rows"] != len(rows)
        or "exception" in doc
    ):
        raise ValueError("incomplete or capped wspr.live result")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise TypeError("invalid wspr.live row")
        if set(row) != set(COLUMNS) - {"id", "frequency"} | {"spot_id", "hz"}:
            raise ValueError("unexpected wspr.live row fields")
        for source, dest in (("spot_id", "id"), ("hz", "frequency")):
            value = row.pop(source)
            if (
                not isinstance(value, str)
                or not value.isascii()
                or not value.isdecimal()
                or len(value) > 20
            ):
                raise ValueError(f"invalid wspr.live {dest}")
            row[dest] = int(value)
            if row[dest] >= 2**64:
                raise ValueError(f"out of range wspr.live {dest}")
        if any(type(row[k]) is not int for k in ("slot", "band", "power", "snr", "drift", "code")):
            raise ValueError("invalid numeric spot field")
        if any(not isinstance(row[k], str) for k in ("rx_sign", "rx_loc", "tx_sign", "tx_loc", "version")):
            raise ValueError("invalid receiver text")
        for key in ("rx_sign", "rx_loc", "tx_sign", "tx_loc", "version"):
            if "\0" in row[key]:
                raise ValueError("null character in receiver text")
            row[key].encode("utf-8")  # Reject unpaired surrogates before PostgreSQL publication.
        if any(not -128 <= row[k] <= 127 for k in ("power", "snr", "drift", "code")):
            raise ValueError("wspr.live Int8 field outside its range")
        if not slot <= row["slot"] < slot + 120 or row["band"] != band:
            raise ValueError("row outside requested window")
        if row["id"] in result and result[row["id"]] != row:
            raise ValueError("contradictory rows for one wspr.live spot ID")
        result[row["id"]] = row
    return list(result.values())
