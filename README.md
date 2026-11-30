<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/_static/uataq-logo-dark.svg">
    <img src="docs/_static/uataq-logo-light.svg" alt="UATAQ logo" width="160">
  </picture>
</p>

# Utah Atmospheric Trace-gas and Air Quality (UATAQ)

[![Tests](https://github.com/jmineau/uataq/actions/workflows/tests.yml/badge.svg)](https://github.com/jmineau/uataq/actions/workflows/tests.yml)
[![Documentation](https://github.com/jmineau/uataq/actions/workflows/docs.yml/badge.svg)](https://github.com/jmineau/uataq/actions/workflows/docs.yml)
[![Code Quality](https://github.com/jmineau/uataq/actions/workflows/quality.yml/badge.svg)](https://github.com/jmineau/uataq/actions/workflows/quality.yml)
[![codecov](https://codecov.io/gh/jmineau/uataq/branch/main/graph/badge.svg)](https://codecov.io/gh/jmineau/uataq)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.22900090.svg)](https://doi.org/10.5281/zenodo.22900090)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Pyrefly](https://img.shields.io/badge/types-pyrefly-blue.svg)](https://pyrefly.org)

Read UATAQ data

## Documentation

Full documentation is available at [https://jmineau.github.io/uataq/](https://jmineau.github.io/uataq/)

## Installation

uataq reads the UATAQ data archive, which lives on CHPC, so install it there.
Any CHPC account can read the archive; you do not need to be in a research
group. On a CHPC login node:

```bash
module load python    # the system Python is 3.6; uataq needs 3.11 or newer
python3 -m venv ~/venvs/uataq
source ~/venvs/uataq/bin/activate
pip install git+https://github.com/jmineau/uataq.git@v2026.11.1
```

To draw `Network.plot_availability`, install with matplotlib:
`pip install "uataq[viz] @ git+https://github.com/jmineau/uataq.git@v2026.11.1"`.

The [installation page](https://jmineau.github.io/uataq/stable/getting_started/installation.html)
explains each step and has a command that reads a day of data to prove it
works. It also covers updating, Slurm jobs, and the editable and development
installs.

## Contributing

Contributions are welcome! Please see [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

## Use of AI coding agents

This project is developed with the help of AI coding agents, directed and
reviewed by the maintainer, who owns the design and the science.

## License

This project is licensed under the MIT License - see the LICENSE file for details.

## Citation

If you use this package in your research, please cite it. Citation metadata is
in [`CITATION.cff`](CITATION.cff) (GitHub's "Cite this repository" button uses
it), and each release is archived on [Zenodo](https://zenodo.org/) with a DOI.

## Author

**James Mineau** - [jmineau](https://github.com/jmineau)
