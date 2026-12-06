# VaultPanel

![VaultPanel logo](frontend/assets/brand/vaultpanel.png)

A read-only review build of the existing Flask dashboard, with a single Retro layout. The production-source intake has been reviewed and sanitized. **The main branch includes unreleased follow-up changes beyond v0.2.0-alpha. Use GitHub Releases for a fixed, verified archive. Neither is production-validated.**

The dashboard reads CPU, memory, uptime and configured storage telemetry. Optional Linux command-based reads are disabled by default. All four administration endpoints return HTTP 403; backup, fan, LED and OLED operations are intentionally unavailable. The original hardware scripts are excluded from the application.

## Preview without installation

Open the [Retro demo](https://gc2k10.github.io/VaultPanel/). It uses the application's template and styles with fictional data, disabled controls and no NAS connection. [Preview details](docs/original-demo.md). Retro is the only dashboard layout; former Classic links forward to Retro. The [project information page](https://gc2k10.github.io/VaultPanel/about.html) remains available.

## Local evaluation

Use a disposable development environment, never a live NAS for this review. Python 3.10+ is the target for further validation. Tests passed on Python 3.10/3.12/3.13 on Linux x64 and Python 3.13.5 on Linux ARM64; current results are tracked in the PR. This does not validate physical Raspberry Pi sensors.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-alpha.txt
python app.py
```

Open the loopback address `127.0.0.1:8090`; `/retro` is a compatibility alias for the same Retro layout. Do not run as root. The Flask development server is for local evaluation only. No service installer, privileged permissions, disk changes or deployment are performed by these steps.

Configuration accepts an optional local JSON file and environment overrides, documented in [CONFIGURATION.md](docs/CONFIGURATION.md). Copy [config.example.json](config.example.json) to the ignored `config.local.json`, adjust it locally, and validate it with `python scripts/check-config.py --config config.local.json`. Select it at startup with `VAULTPANEL_CONFIG`; example files are never loaded automatically. No private network address, service selection, disk name or host identity is bundled.

The **F7 Diagnostics** tab explains configuration prerequisites and the latest read failures separately. It can identify disabled sources, missing tools, unavailable files, access failures, timeouts and unsupported output without displaying private configuration values. Available prerequisites are not a hardware health result. See [diagnostic behavior and limitations](docs/DIAGNOSTICS.md).

## Next candidate

The working identifier is **v0.3.0-alpha (unreleased)**, adding configuration and missing-reading diagnostics. [Build/verify a source candidate](docs/CANDIDATE_WORKFLOW.md). Candidate artifacts never install on a NAS or create a release. The published [v0.2.0-alpha](https://github.com/gc2k10/VaultPanel/releases/tag/v0.2.0-alpha) archive remains unchanged.

## Review and validation

```sh
python -m unittest discover -s tests -v
node --test tests/*.test.mjs
node scripts/review-files.mjs .
```

The heuristic scanner intentionally reports some code references and synthetic test data; review its findings, do not treat an exit code as a privacy guarantee. Node.js 22+ is required for the intake tools and JavaScript tests.

- [Local evaluation and removal](docs/INSTALLATION.md)
- [Alpha release notes](docs/RELEASE_NOTES_ALPHA.md)
- [Source audit, all 24 original files](docs/SOURCE_REVIEW.md)
- [Validation results and release blockers](docs/VALIDATION.md)
- [Configuration and API changes](docs/CONFIGURATION.md)
- [Security](SECURITY.md), [licensing](docs/LICENSING.md), and [contributing](CONTRIBUTING.md)
- [Earlier intake audit](docs/AUDIT.md), [source export procedure](docs/SOURCE_EXPORT.md)

Licensed under [MIT](LICENSE), selected by the owner on 2026-11-27 after confirming authorship and redistribution rights. The first alpha is approved as monitoring-only. Target-device telemetry and manual accessibility validation remain open; see [alpha readiness](docs/ALPHA_READINESS.md). The live NAS was not contacted or modified.

## Existing demo and audited NAS evidence

The [standalone frontend demo](frontend/README.md) and [project site](https://gc2k10.github.io/VaultPanel/about.html) remain synthetic and independent of the local Flask panel.

Reviewed evidence from the parallel source intake is retained: [assets](docs/ASSETS.md), [services](docs/SERVICE_AUDIT.md), [host configuration](docs/CONFIGURATION_AUDIT.md), and [storage](docs/STORAGE_AUDIT.md). Historical scripts and unit references are not production installation instructions. UPS work is explicitly excluded. See [next work](docs/NEXT_WORK.md).

## Support my work

Semeio is my main project and the focus of my ongoing work. If you enjoy my open-source projects, explore [Semeio](https://www.semeio.eu/), share it with others, and help shape its development with your feedback.

For questions, bug reports, and contributions to this repository, please use GitHub Issues and pull requests.
