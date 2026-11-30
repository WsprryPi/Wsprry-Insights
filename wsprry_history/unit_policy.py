"""Recognize the systemd drop-in settings allowed on packaged Insights services."""


def review_dropin(path, database=None):
    selected = False
    section = ""
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line
            continue
        key, sep, value = line.partition("=")
        if sep and not line.endswith(chr(92)):
            if section == "[Unit]" and key in ("Description", "Documentation"):
                continue
            if section == "[Service]" and key in ("CPUWeight", "IOWeight", "MemoryHigh", "MemoryMax"):
                continue
            if section == "[Service]" and database and key == "Environment" and value == "PGDATABASE=" + database:
                selected = True
                continue
        raise ValueError(f"review conflicting drop-in {path}")
    return selected
