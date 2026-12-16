"""Exercise the generated page in Chrome without modifying the Pages artifact."""

import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

CHECK = """
<script>
for (const name of Object.keys(db)) {
  history.replaceState(null, "", "#" + name);
  render();
  if ($("h2").textContent !== name || $("tbody").children.length !== db[name].cols.length)
    throw Error(name);
}
$("#query").value = "frame_key";
$("#query").dispatchEvent(new Event("input"));
if (!$("nav").textContent.includes("frame_evidence") || $("nav").textContent.includes("schema_version"))
  throw Error("Column search failed");
document.title = "Dictionary passed";
</script>
"""

with TemporaryDirectory() as folder:
    page = Path(folder).resolve() / "check.html"
    page.write_text(Path("build/pages/index.html").read_text().replace("</html>", CHECK + "</html>"))
    result = subprocess.check_output(
        [os.environ.get("CHROME", "google-chrome"), "--headless", "--disable-gpu",
         f"--user-data-dir={folder}/profile", "--dump-dom", page.as_uri()],
        text=True, timeout=45,
    )
    if "<title>Dictionary passed</title>" not in result:
        raise SystemExit("Dictionary navigation or search failed")
