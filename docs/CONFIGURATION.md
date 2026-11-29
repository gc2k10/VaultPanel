# Configuration and API contract

Configuration is read once at startup. Restart after changing it. Use an optional JSON file, environment variables, or both. Environment variables override the matching JSON fields; explicitly empty variables also override file values. There is no automatic `.env` loading and no configuration write endpoint. Keep private values outside Git.

## Check configuration before starting

On a development machine, copy the safe template and validate it without starting Flask:

```sh
cp config.example.json config.local.json
python scripts/check-config.py --config config.local.json
python scripts/check-config.py --config config.local.json --json
```

The checker uses the same loader as the application. It reads only the selected configuration file and does not run commands, read telemetry, inspect devices, test permissions, open network connections, or create runtime files. Exit status is `0` for valid configuration and `2` for a validation error. Its report contains feature flags and counts, never paths, service names, probe targets, raw JSON, or tokens. A valid configuration does **not** prove that a sensor, mount, service, or required permission exists.

To use the checked file for a later local evaluation:

```sh
VAULTPANEL_CONFIG=config.local.json python app.py
```

This starts the panel on the evaluation machine, not on a remote NAS. No installation or NAS access is needed to validate configuration. Keep `command_reads` and `mdraid_reads` false while working with the safe template. The normal application can read evaluation-machine telemetry; the standalone checker does not.

The JSON file uses the lowercase names shown in [config.example.json](../config.example.json). Boolean fields require JSON booleans, `smart_devices` requires a JSON array of device paths, and `services` requires a JSON array of objects. All fields are optional. Unknown keys, duplicate keys, malformed JSON, invalid field types, symlinks, special files, and files larger than 64 KiB are rejected. File validation is strict even when an environment variable would override the invalid field. The selected file and its parent directories must be trusted. Relative `VAULTPANEL_CONFIG` and `state_dir` paths are resolved from the process working directory.

`config.local.json` is private local configuration and must never be committed or uploaded. Use synthetic examples in reports. Tokens are accepted **only** through `VAULTPANEL_ACCESS_TOKEN`; an `access_token` field in the JSON file is rejected.

## Settings

| Variable | Default | Meaning |
| --- | --- | --- |
| `VAULTPANEL_CONFIG` | empty | Explicit optional local JSON file; never loaded automatically |
| `VAULTPANEL_STORAGE_MOUNT` | `/` | Filesystem to display; use an absolute path |
| `VAULTPANEL_SNAPSHOT_DIR` | empty | Optional directory to list; disabled when empty |
| `VAULTPANEL_STATE_DIR` | `state` | Optional existing state files to read; never created or written |
| `VAULTPANEL_SMART_DEVICES` | empty | Comma-separated explicit `/dev/` device paths; SMART reads restricted to these |
| `VAULTPANEL_SERVICES` | `[]` | JSON list of at most 64 service objects with nonempty `name` and exactly one of `systemd` or `docker`; optional `port` and `description` |
| `VAULTPANEL_MDRAID_READS` | `false` | Independent opt-in to read the fixed `/proc/mdstat` file; no commands or writes |
| `VAULTPANEL_COMMAND_READS` | `false` | Explicit opt-in for allowlisted diagnostic subprocesses |
| `VAULTPANEL_PING_TARGET` | empty | Optional connectivity target; no probe without a value and command opt-in |
| `VAULTPANEL_DNS_TARGET` | empty | Optional DNS target, also requires command opt-in |
| `VAULTPANEL_ACCESS_TOKEN` | empty | Optional Basic authentication password; browser username is not used |

Service example: `[{"name":"Example service","systemd":"example.service","port":null,"description":"Purpose of this service"}]`. Names and backend identifiers are limited to 128 characters; descriptions to 512. Ports must be integers from 1 to 65535 or null. Backend identifiers are validated, and unknown service fields are rejected. An empty services list is valid. A service entry describes an existing service; it does not install or start one. Reads still require `command_reads: true`.

To describe a synthetic evaluation configuration in the JSON file, for example:

```json
{
  "storage_mount": "/",
  "services": [
    {"name": "Example files", "systemd": "example-files.service", "description": "File sharing"},
    {"name": "Example app", "docker": "example-app", "port": 8080}
  ],
  "smart_devices": ["/dev/example_disk"],
  "command_reads": false,
  "mdraid_reads": false
}
```

These names are placeholders, not detected devices or services. Up to 32 explicit SMART paths are accepted. Leaving a probe target empty disables that probe even when command reads are enabled. Never put production configuration in a public PR.

The application always limits requests to loopback clients and loopback Host values, including when loaded by another WSGI server. It does not trust forwarded headers. Authentication is optional for local evaluation; local processes can read telemetry when it is unset. Do not expose the application through a proxy or tunnel. Such deployment requires a separate authentication/TLS and proxy trust review.

Optional diagnostics invoke only enumerated read operations, with argument lists, timeouts and `shell=False`. There is no `sudo`. Output is limited to 64 KiB and stderr is discarded. Missing permissions/tools return unavailable telemetry; do not grant root, Docker socket access or broad sudo permissions to make a display green. Docker reads require high-trust access and are not enabled by default. System utilities are resolved using the operator's PATH; use a trusted PATH in any future deployment.

## Routes

- `GET /`, `/retro`: the same Retro layout (the latter is a compatibility alias), disabled administration buttons, read-only notice.
- `GET /api/overview`, `/api/cooling`, `/api/storage`, `/api/services`, `/api/network`: telemetry.
- `GET /api/alerts`: current alerts and an empty history list. No persistence as a side effect of a GET.
- `GET /api/system`: now JSON overview data; the old plain-text shell-script contract is removed. Neither supplied frontend uses that old endpoint.
- `GET /api/capabilities`: explicit read-only capability flags.
- `GET /api/diagnostics`: redacted prerequisite checks, without commands or probes. Existing telemetry responses add request-local `_diagnostics` read issues; see [diagnostics](DIAGNOSTICS.md).
- `POST /api/backup`, `/api/led`, `/api/fans`, `/api/oled`: always HTTP 403 and `ok: false`, including malformed input. No runtime switch enables writes.

Unavailable network probes and Btrfs data are reported as unknown instead of false success. SMART health is not a historical self-test result: `last_smart_test` is a retained compatibility field carrying current aggregate health. Snapshot names and legacy marker files are not evidence of a successful, restorable backup; both backup fields now stay unavailable. Hardware controls need a separately reviewed adapter, input schemas, authorization, CSRF protection, failure reporting, concurrency control and disposable-device validation before reintroduction.

Optional local state reads are restricted to regular, non-symlink files of at most 4 KiB, with a fixed schema for LED/fan JSON values. Parent directories must remain trusted. Missing LED/fan values are unknown, never synthetic success.

Btrfs is marked healthy only with recognizable filesystem output and an explicitly completed, error-free scrub; missing or ambiguous evidence stays unknown. This is a conservative display heuristic, not a filesystem integrity guarantee.

A service with unavailable diagnostics is reported as `active: null` and displayed as UNKNOWN. Recognized systemd inactive/failed states remain explicit. A successful empty Docker running-container list reports configured containers inactive. Execution failures remain unknown.

## RAID membership (follow-up branch; not in v0.1.0-alpha)

`GET /api/storage` adds `mdraid: {available, arrays}`. Reads are disabled by default, independent of command diagnostics. When explicitly enabled, the adapter reads at most 64 KiB plus an overflow byte from the fixed `/proc/mdstat` path. Missing files, permissions, invalid UTF-8 or excess output remain unavailable. No device names, UUIDs or raw input are returned; no `mdadm`, sudo or repair commands are invoked.

The Retro layout displays UNKNOWN, DEGRADED, BUSY or MEMBERS PRESENT from this evidence alone. All recognized arrays must have consistent active RAID1 membership with at least two members for MEMBERS PRESENT. This does not establish filesystem integrity, durability, backups or which array backs the configured mount. An unsupported array keeps the combined display unknown; degraded evidence takes priority. BTRFS scrub results remain separate. No NAS configuration is necessary for offline tests or the public synthetic demo.
