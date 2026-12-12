"""Sphinx configuration."""

# Configuration file for the Sphinx documentation builder.
#
# For the full list of built-in configuration values, see the documentation:
# https://www.sphinx-doc.org/en/master/usage/configuration.html

import datetime
import importlib.metadata
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "_ext"))

# -- Project information -----------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#project-information

project = "UATAQ"
copyright = f"2025-{datetime.date.today().year}, James Mineau"
author = "James Mineau"
release = importlib.metadata.version("uataq")  # from git tags, via setuptools-scm
version = release
# Builds from main (and local builds) are "dev"; release builds are their version.
version_match = "dev" if (".dev" in release or "+" in release) else release

#: The release the install commands name. A page writes it as ``|release_tag|``;
#: change it here, and in README.md (which Sphinx does not read), at each release.
release_tag = "v2026.12.0"

# -- General configuration ---------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#general-configuration

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.autosummary",
    "sphinx.ext.napoleon",
    "sphinx.ext.viewcode",
    "sphinx.ext.intersphinx",
    "matplotlib.sphinxext.plot_directive",  # `.. plot::` runs code, shows the figure
    "IPython.sphinxext.ipython_directive",  # `.. ipython::` runs code in an .rst page
    "IPython.sphinxext.ipython_console_highlighting",  # colors its In/Out prompts
    "sphinx_autodoc_typehints",
    "sphinx_copybutton",
    "api_pages",  # _ext/api_pages.py: class pages with member tables
    "catalog",  # _ext/catalog.py: the site and instrument tables, from config.json
]

templates_path = ["_templates"]
exclude_patterns = ["_build", "Thumbs.db", ".DS_Store"]

# -- Options for HTML output -------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#options-for-html-output

html_theme = "pydata_sphinx_theme"
html_title = f"{project} {version_match}"  # the site title (tab, search); not the full dev version
html_static_path = ["_static"]
html_css_files = ["custom.css"]
html_favicon = "_static/uataq-icon-light.svg"

# Link preview (Open Graph), written by _templates/layout.html. The image is left out
# when there is no docs/_static/social-preview.png.
_static = Path(__file__).parent / "_static"
html_context = {
    "og_description": "Read UATAQ data",
    "og_image": (
        "https://raw.githubusercontent.com/jmineau/uataq/main/docs/_static/social-preview.png"
        if (_static / "social-preview.png").exists()
        else ""
    ),
}
html_theme_options = {
    "github_url": "https://github.com/jmineau/uataq",
    "logo": {  # the icon (no wordmark) in the navbar; the theme picks by light/dark mode
        "image_light": "_static/uataq-icon-light.svg",
        "image_dark": "_static/uataq-icon-dark.svg",
        "alt_text": "UATAQ",
    },
    "show_toc_level": 2,
    "navbar_align": "left",
    "navbar_end": ["version-switcher", "theme-switcher", "navbar-icon-links"],
    # The version dropdown. The Documentation workflow publishes dev/ (main),
    # one folder per release and stable/, and writes switcher.json listing them.
    "switcher": {
        "json_url": "https://jmineau.github.io/uataq/switcher.json",
        "version_match": version_match,
    },
    "check_switcher": False,  # switcher.json exists only on the deployed site
    "show_version_warning_banner": True,  # point old versions at stable
}

# -- Extension configuration -------------------------------------------------

# Napoleon settings
napoleon_google_docstring = False
napoleon_numpy_docstring = True
napoleon_include_init_with_doc = True
napoleon_include_private_with_doc = False
napoleon_include_special_with_doc = True
napoleon_use_admonition_for_examples = False
napoleon_use_admonition_for_notes = False
napoleon_use_admonition_for_references = False
napoleon_use_ivar = True  # what a class docstring's Attributes section leaves
napoleon_use_param = True
napoleon_use_rtype = True
napoleon_preprocess_types = False
napoleon_type_aliases = None
napoleon_attr_annotations = True

# Autodoc settings
autodoc_default_options = {
    "members": True,
    "member-order": "bysource",
    "special-members": "__init__",
    "undoc-members": True,
    "exclude-members": "__weakref__",
}

# Autosummary settings
autosummary_generate = True

# Examples run when the docs build, so they show real output and fail the build
# when they break. A `.. plot::` directive (in a docstring's Examples section or
# on any page) shows its code and the figure it draws.
plot_include_source = True
plot_html_show_source_link = False
plot_html_show_formats = False
plot_formats = [("png", 100)]

# In an .rst page, `.. ipython:: python` runs its code and shows each line with
# its output; a block that raises or warns fails the build. Its figures (a line
# `@savefig name.png` above the plotting call) are saved under docs/_build.
ipython_savefig_dir = "_build/savefig"

# Intersphinx settings
intersphinx_mapping = {
    "python": ("https://docs.python.org/3", None),
    "numpy": ("https://numpy.org/doc/stable/", None),
    # The rest come from the `docs_intersphinx` Copier answer (name: docs URL);
    # change them with `copier update --data docs_intersphinx=...`, not here.
    "geopandas": ("https://geopandas.org/en/stable", None),
    "pandas": ("https://pandas.pydata.org/docs/", None),
    "tables": ("https://www.pytables.org", None),
    "xarray": ("https://docs.xarray.dev/en/stable/", None),
}


def _insert_release_tag(app, docname, source):
    """Write ``release_tag`` where a page says ``|release_tag|``, code blocks too."""
    source[0] = source[0].replace("|release_tag|", release_tag)


def setup(app):
    """Register the Sphinx hooks."""
    app.connect("source-read", _insert_release_tag)
