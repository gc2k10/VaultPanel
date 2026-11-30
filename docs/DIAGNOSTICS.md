# Configuration and missing-reading diagnostics

The Retro application's **F7 Diagnostics** tab has two independent reports.

- **Configuration checks** (`GET /api/diagnostics`) inspect configuration, executable availability and source metadata. They never execute commands, consume telemetry files or perform network probes. `ready` means prerequisites are present; it does not mean a reading succeeded or the hardware is healthy.
- **Latest read issues** come from the existing telemetry requests. Their `_diagnostics` arrays describe what happened during that request. They add no hardware commands. The browser deduplicates repeated source/status pairs from the latest successful response of each section. Sections refresh independently with one in-flight request per section, an eight-second timeout and a five-second retry interval. Each section shows the time its last successful response arrived in the browser; this is not the sensor measurement time. Failed sections retain their previous values and timestamp, marked STALE. Retained read issues are explicitly marked potentially outdated. A failed overview marks its summary STALE without stopping other sections.

The same local-only and optional authentication guards protect both reports. No configuration editing or write API is provided. Modify your local file or environment, validate it using `scripts/check-config.py`, and restart the application. See [configuration](CONFIGURATION.md).

## Interpreting results

| Status | Meaning and next step |
| --- | --- |
| `disabled` | An optional read is off. Leave it off unless you need that source. |
| `not_configured` | No matching source was selected. Configure only existing devices/services you want to monitor. |
| `missing_tool` | The required executable is unavailable to the application. Check the optional dependency locally. |
| `missing_source` | A configured file or system sensor is absent. Some hardware does not expose these readings. |
| `permission_denied` | Source access was denied. Review the specific read permission; do not run the whole panel as root. |
| `timeout` | The existing read exceeded its deadline. No successful value is inferred. |
| `invalid_source` / `invalid_output` | The source type, size or format cannot provide the supported reading. |
| `command_failed` / `read_failed` | A failure is known, but its precise cause is not. Private error text is suppressed. |
| `unverified` | The available reading does not establish health, for example an unfinished BTRFS scrub. |
| `empty_output` | No reading was returned. This alone does not prove a hardware fault. |
| `probe_no_response` | The configured probe had no successful response. This does not prove all internet connectivity is unavailable. |

Command exit failures do not automatically become permission failures: stderr is discarded. Missing tools, denied execution and timeouts leave network readings unknown rather than falsely reporting a network outage. Tool-specific negative probe results remain separate from execution failures.

Reports intentionally omit configured paths, service identifiers, hostnames, probe targets, access tokens and raw command/error output. Only fixed source labels and explanations are returned. Different devices using the same source may therefore share one issue; inspect the private configuration locally to identify individual devices. This redaction applies to the diagnostics reports, **not the existing telemetry payloads**, which may contain local machine details and should not be published.

## Limits

A successful configuration check validates syntax, types and allowed fields. It cannot establish that the selected directory is the intended storage array, that a service exists, that SMART is accessible, or that a sensor is physically working. The metadata report also cannot prove successful parsing or runtime access. An incomplete or unsupported reading remains unknown.

No diagnostic action installs tools, grants privileges, starts services, changes disks, controls fans/LED/OLED or runs backups. Optional ping/DNS probes still require explicit configuration and command-read opt-in; the preflight report itself never probes. State-file diagnostics only describe existing providers; VaultPanel does not install them.

Validation uses synthetic fixtures and mocks, including missing dependencies, permission failures, timeouts, malformed data, isolated concurrent requests, redaction and denied writes. Actual Raspberry Pi/case/drive readings remain unvalidated. The live NAS is not needed for these development checks and has not been contacted.
