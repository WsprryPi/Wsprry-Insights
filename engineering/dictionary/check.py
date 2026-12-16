"""Exercise the generated page in Chrome without modifying the Pages artifact."""

import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

CHECK = """
<script>
function checkFeedback(selector, name) {
  const url = new URL($(selector).href);
  const body = url.searchParams.get("body");
  const revision = $("a[href*='/commit/']").href.split("/").pop();
  const page = "https://wsprrypi.github.io/Wsprry-Insights/dictionary.html" + (name ? "#" + name : "");
  if (url.origin + url.pathname !== "https://github.com/WsprryPi/Wsprry-Insights/issues/new" ||
      !url.searchParams.get("title").includes(name || "Data dictionary") ||
      !body.includes("(" + page + ")") || !body.includes(revision) || body.includes("file://"))
    throw Error("Incorrect feedback URL for " + (name || "overview"));
}
if (location.hash !== "#frame_evidence" || $("h2").textContent !== "frame_evidence")
  throw Error("Legacy dictionary bookmark failed");
checkFeedback("#feedback");
for (const name of Object.keys(db)) {
  history.replaceState(null, "", "#" + name);
  render();
  checkFeedback("#object-feedback", name);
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

pages = Path("build/pages")
for source in ("index.html", "dictionary.html", "reporting.html"):
    html = (pages / source).read_text()
    for target in ("index.html", "dictionary.html", "reporting.html"):
        if source != target and f'href="{target}"' not in html:
            raise SystemExit(f"Missing link from {source} to {target}")

with TemporaryDirectory() as folder:
    page = Path(folder).resolve() / "dictionary.html"
    landing = page.with_name("index.html")
    landing.write_text((pages / "index.html").read_text())
    page.write_text((pages / "dictionary.html").read_text().replace("</html>", CHECK + "</html>"))
    result = subprocess.check_output(
        [os.environ.get("CHROME", "google-chrome"), "--headless", "--disable-gpu",
         f"--user-data-dir={folder}/profile", "--dump-dom", landing.as_uri() + "#frame_evidence"],
        text=True, timeout=45,
    )
    if "<title>Dictionary passed</title>" not in result:
        raise SystemExit("Dictionary navigation or search failed")
