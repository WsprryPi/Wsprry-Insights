"""Sphinx configuration for the Wsprry History operator manual."""

import os

project = "Wsprry History"
author = "Lee C. Bussy and contributors"
copyright = "2026, Lee C. Bussy and contributors"
version = os.environ.get("READTHEDOCS_VERSION", "main")
release = os.environ.get("READTHEDOCS_GIT_IDENTIFIER", version)

extensions = ["myst_parser"]
source_suffix = {".md": "markdown"}
root_doc = "index"
language = "en"
exclude_patterns = ["_build", ".venv", "Thumbs.db", ".DS_Store"]
myst_enable_extensions = ["colon_fence", "deflist", "html_image", "tasklist"]
myst_heading_anchors = 3

html_title = f"{project} operator manual"
html_theme = "sphinx_rtd_theme"
html_theme_options = {
    "prev_next_buttons_location": "both",
    "style_external_links": True,
    "collapse_navigation": False,
    "sticky_navigation": True,
    "navigation_depth": 3,
    "includehidden": True,
    "titles_only": True,
}
templates_path = ["_templates"]
html_logo = "_static/WsprryPi_Logo.png"
html_favicon = "_static/favicon.ico"
html_static_path = ["_static"]
html_css_files = ["css/custom.css"]
html_js_files = ["js/accessibility.js"]

epub_exclude_files = ["search.html", "_static/favicon.ico"]
