# VM & Docker Manager v1.1

One local dashboard for **VMware Workstation/Fusion, Oracle VirtualBox, Microsoft Hyper-V and Docker** — what exists, what is running, what it *really* uses, and what you can safely do with it.

It is built around one rule: **never show a number you didn't measure.** Every metric carries its value, unit, source, collection time and an honesty status. Missing data is labelled *Unavailable*, *Not supported* or *Guest agent required* — never silently shown as `0`, and configured limits are never presented as actual usage.

> **Local-first and secure by default.** The API binds to `127.0.0.1`, requires a generated API key, rejects arbitrary commands, confirms every destructive action and audits all management actions. Nothing here needs a cloud account, paid service or external API.

---

## 1. Quick start

Requires **Python 3.10+**.

| OS | Command |
|---|---|
| Windows (PowerShell) | `scripts\start_windows.ps1` (or double-click `scripts\start_windows.cmd`) |
| Linux | `./scripts/start_linux.sh` |
| macOS | `./scripts/start_macos.sh` |
| Any (already have deps) | `python run.py` |

The launcher creates a virtualenv, installs dependencies, generates your keys on first run, starts the **agent**, waits until `/health` answers, and only then starts the **dashboard**. If the agent can't start you get the real error — not a dashboard full of HTTP 503s.

- Dashboard: <http://127.0.0.1:8501>  ·  Agent API: <http://127.0.0.1:8765> (`/docs` for the interactive reference)
- Stop: `Ctrl+C` (children are stopped cleanly) or `python run.py stop`
- Other commands: `python run.py agent` · `python run.py dashboard` · `python run.py check` · **`python run.py docker-check`** (step-by-step Docker self-check) · `python run.py show-key` · `python run.py show-guest-token`

### First-run setup
Automatic. On first start a secure random API key and guest-agent token are written to `data/secrets.json` (mode `0600` where supported). You never edit source code. `VMDM_API_KEY` / `VMDM_GUEST_TOKEN` environment variables override the file. Copy `.env.example` → `.env` for other options; `config/settings.example.json` documents every setting (also editable in the **Settings** page).

## 2. Requirements per provider

| Provider | Needs | Notes |
|---|---|---|
| **VMware** | Workstation (Windows/Linux) or Fusion (macOS) with `vmrun` | Registered VMs are found from VMware's inventory/preferences files plus **configurable search roots** (depth-limited, never the whole disk). `vmrun list` alone only shows running VMs, so it is not relied on. Tested design target: Workstation 16/17, Fusion 12/13. |
| **VirtualBox** | `VBoxManage` (installed with VirtualBox 6.1/7.x) | Same OS user as the VM owner; Linux: member of `vboxusers`. |
| **Hyper-V** | Windows Pro/Enterprise/Server, Hyper-V role + PowerShell module | Run as Administrator or a *Hyper-V Administrators* member. |
| **Docker** | Docker Engine (Linux) or Docker Desktop (Windows/macOS) | Uses the Docker SDK (`docker>=7.1.0`), automatically tries the active Docker **context** endpoint (Docker Desktop), then falls back to the `docker` CLI. Linux: user in the `docker` group. |

See **[docs/FEATURE_GUIDE.md](docs/FEATURE_GUIDE.md)** for a page-by-page breakdown of every feature and how to manage everything.

## 3. Pages

Overview · Virtual Machines (detail tabs: Overview, Hardware, Storage, Networking, Processes, Performance, Snapshots, Diagnostics) · Docker Containers · **Docker Images** (full inventory, independent of containers; dangling/unused detection; inspect; guarded remove) · Docker Volumes · Docker Networks · Processes (Host / VM guest / Container — never merged) · Host Resources · Provider Diagnostics (+ downloadable redacted report, audit log) · Settings.

## 4. Metric honesty statuses

| Status | Meaning |
|---|---|
| 🟢 LIVE | Measured from a supported live source |
| 🔵 CONFIGURED | A configured value/limit — **not** consumption |
| 🟡 ESTIMATED | Explicit estimate; the method is in the note |
| 🟠 PARTIAL | Incomplete result (reason given) |
| 🟣 OBSERVED | Derived from this app's observations over time (e.g. throughput from two counter samples, state transitions) |
| ⚪ GUEST AGENT REQUIRED | Needs guest-side access |
| ⚫ UNAVAILABLE | The provider can't expose it (reason given) |
| 🔴 ERROR | Collection failed (reason given) |

This is enforced in code: a `Metric` with a missing status *cannot* hold a value and *must* carry a reason (see `agent/models/metrics.py`), so a missing value can't be turned into `0` by accident.

## 5. How every data point is collected

| Data | Source | Requirement |
|---|---|---|
| VMware VM list (incl. powered-off) | VMware inventory/preferences files + configured search roots (`.vmx`); `vmrun list` marks running | VMware installed; roots configured if VMs live outside default folders |
| VMware power state | running per `vmrun list`; `.vmss` file present ⇒ suspended; else stopped | — (*paused* cannot be detected via vmrun) |
| VMware vCPU / RAM / NICs / MAC / guest OS | `.vmx` configuration | VM discovered — **CONFIGURED** |
| VMware disk capacity / backing size | VMDK header/descriptor (capacity) vs filesystem `stat` of the VMDK file(s) (actual) | Agent can read the disk files; snapshot parent disks not included |
| VMware guest IP / Tools state | `vmrun getGuestIPAddress` / `checkToolsState` | VM running + VMware Tools |
| VMware CPU/RAM usage, disk activity | **Not exposed by vmrun** → UNAVAILABLE | Guest agent supplies guest CPU/RAM |
| VMware snapshots | `vmrun listSnapshots` | — |
| VirtualBox VM list | `VBoxManage list vms` / `list runningvms` | VirtualBox installed |
| VirtualBox config, state, NICs, snapshots | `VBoxManage showvminfo --machinereadable` | — |
| VirtualBox disk capacity / size | `showmediuminfo` (capacity) / filesystem `stat` (actual) | — |
| VirtualBox guest IP, Guest Additions, guest OS | `VBoxManage guestproperty enumerate` | VM running + Guest Additions |
| VirtualBox CPU / RAM usage | `VBoxManage metrics setup/query` | Setting *virtualbox_enable_metrics* on; guest RAM needs Guest Additions |
| VirtualBox "last boot" | Provider `VMStateChangeTime` (last state change, **PARTIAL**, not guest boot) | — |
| Hyper-V everything | PowerShell: `Get-VM`, `Get-VMProcessor`, `Get-VMMemory`, `Get-VMNetworkAdapter`, `Get-VMHardDiskDrive`, `Get-VHD`, `Get-VMIntegrationService`, `Get-VMSnapshot` → JSON | Windows + Hyper-V + permissions |
| Hyper-V memory | *Startup* (CONFIGURED), *assigned* (LIVE, host-side), *demand* (LIVE only with Dynamic Memory) | Guest-internal RAM needs the guest agent |
| Hyper-V uptime | `VM.Uptime` (LIVE); last boot = now − uptime (**ESTIMATED**) | VM running |
| Docker containers (all states) | Docker Engine API / `docker ps -a` + inspect | Daemon access |
| Docker images | Docker Engine API image list / `docker image ls -a` + inspect — **independent of containers** | Daemon access |
| Image size vs unique/shared size | `Size` from inspect; unique/shared from `docker system df` (SDK transport); compressed size UNAVAILABLE | See §8 |
| Container CPU / memory / net / block I/O | Engine `/stats` (same formulas as `docker stats`); CLI fallback `docker stats --no-stream` | Container running |
| Container processes | `docker top` (**host-namespace PIDs**, labelled as such) | Container running |
| Volumes / networks | Engine API / `docker volume|network inspect` | Daemon access |
| Host CPU/RAM/disk/network/uptime | `psutil` | — |
| Network throughput | Two `psutil` counter samples (**OBSERVED**) | Needs ≥2 samples |
| Host processes | `psutil` | Some fields need elevated rights → shown as *restricted* |
| Guest processes / guest CPU/RAM/disk/IP/uptime | **Guest agent** push reports | Agent installed in guest (§7) |
| VM uptime / last start (no guest source) | State transitions this app observed (SQLite), **OBSERVED** | If the VM was already running when first seen, only a lower bound is shown — no start time is invented |

## 6. API

All endpoints return JSON with meaningful status codes (`401` auth, `400/422` bad input, `404` not found, `409` conflict, `424` provider failure, `429` rate-limited). Errors look like `{"error": {"code", "message", "remediation"}}`. Send the key as `X-API-Key` (or `Authorization: Bearer`).

```
GET  /health                                  (no auth; independent of every provider)
GET  /api/v1/system | /overview | /host/metrics | /host/processes | /host/processes/{pid}
GET  /api/v1/providers | /providers/diagnostics        POST /api/v1/providers/refresh
GET  /api/v1/vms[?provider&state&q&sort&limit&offset]  GET /vms/{id} | /vms/{id}/metrics | /vms/{id}/processes   POST /vms/{id}/actions
GET  /api/v1/docker/containers[/{id}[/stats|/processes|/logs]]    POST /docker/containers/{id}/actions
GET  /api/v1/docker/images[/{id}]                       POST /docker/images/{id}/actions
GET  /api/v1/docker/volumes | /networks                 POST /docker/prune
GET  /api/v1/guest-agents   POST /guest-agents/report (guest token)   POST /guest-agents/{id}/link
GET  /api/v1/diagnostics/report[?include_sensitive]     GET/PUT /api/v1/settings     GET /api/v1/audit
```
Lists are paginated and bounded (`limit` ≤ 500). A provider failure never changes the status of other providers; when Docker is down, Docker list endpoints answer `200` with `status: "docker_unavailable"` plus remediation, so the dashboard can explain instead of erroring. Data is served from a scheduler-maintained cache with `collected_at`, `age_seconds` and `stale` flags — widgets never re-run expensive provider commands.

```bash
curl -H "X-API-Key: $(python run.py show-key)" http://127.0.0.1:8765/api/v1/docker/images?filter=unused
```

## 7. Guest agent (optional)

Guest-level data (guest processes, true guest RAM/CPU/disk/IP/uptime) can only come from inside the VM. The guest agent (`guest-agent/common/vmdm_guest_agent.py`, Python 3.8+ & `psutil`) **pushes** reports to the host — it opens no port in the guest. Reports are matched to VMs by MAC then IP (or link manually in Settings).

- **Linux guest:** `sudo guest-agent/linux/install.sh http://<host-ip>:8765 <guest-token>` (systemd service)
- **Windows guest (elevated):** `guest-agent\windows\install_guest_agent.ps1 -Server http://<host-ip>:8765 -Token <guest-token>`
- Get the token on the host: `python run.py show-guest-token`. It is **not** the management API key and only permits posting reports.
- **Reachability vs security:** the agent listens on loopback by default, which a VM cannot reach. Either (a) set `VMDM_HOST` to the host's address on a **private host-only network** and `allow_non_loopback=true` (authentication stays mandatory), or (b) put an HTTPS reverse proxy in front. Never port-forward the API to the internet. Test without networking: `python vmdm_guest_agent.py --print`.
- Without an agent the UI says **Guest agent required**; host processes are never shown as guest processes.

## 8. Known limitations (read these)

- **Real-provider coverage:** see §10 — collectors for VMware, VirtualBox and Hyper-V were validated against recorded/representative command output, and Docker against a protocol-level fake engine; **none** against a live installation, in the environment where this was built. Output formats differ between versions; if something parses wrong on your machine, the diagnostic report (Provider Diagnostics page) tells you what failed.
- VMware: `vmrun` exposes no CPU/RAM usage; paused state is not detectable; encrypted VMs need a password (flagged, not collected). VMs outside the inventory file and your search roots are not found.
- VirtualBox: guest RAM needs Guest Additions; `metrics setup` is invoked when that setting is on.
- Hyper-V: guest OS name uses KVP exchange (needs Integration Services); guest-internal usage needs the guest agent.
- Docker: image *compressed* size is not available locally; unique/shared size and volume sizes need the SDK transport (CLI fallback marks them Unavailable). Block I/O is often absent on cgroup-v2 hosts and Docker Desktop. `docker top` PIDs are host PIDs.
- Per-image sizes include shared layers. The app never adds them up; the only total shown is Docker's own de-duplicated `LayersSize`.
- Process termination is intentionally **not implemented**.
- Single-host, local-first. The collectors/API are separated so a future central dashboard + remote host agents can be added without rewriting collectors.

## 9. Security model

Loopback bind by default (refuses to start on a public address unless `allow_non_loopback=true` *and* auth on) · random API key · constant-time key comparison · rate limiting and failed-auth throttling · subprocess **argument lists** only, with timeouts · strict action allow-lists, state checks and identifier validation (VM ids via env vars/regex-validated GUIDs/UUIDs) · confirmation for destructive actions (previews for prune) · running/used images are never deleted · secret-looking env values masked in inspect · structured JSON logs with secret redaction · audit log of every management action · redacted diagnostic report. The Docker socket is never exposed on the network by this app.

## 10. Testing — and what was actually verified

```bash
pip install -r requirements-dev.txt
pytest                       # everything
pytest tests/unit            # fast, mocked provider output
pytest -m startup            # starts the real agent, launcher and dashboard
pytest -m integration        # real provider software (auto-skips providers you don't have)
```

| Area | How it is tested |
|---|---|
| Host metrics, host processes, state tracker, SQLite, auth, rate limits, API, error handling, guest-agent flow, startup/health, occupied port, public-bind refusal, launcher start/stop, dashboard↔agent connectivity | **Real** (real psutil, real processes, real HTTP, real Streamlit pages) |
| VMware / VirtualBox / Hyper-V parsers and collectors | **Mocked** command output + real temp files for VMDK/VDI sizing. **Not run against installed hypervisors.** |
| Docker parsers and collector logic | Mocked transport responses |
| Docker SDK transport (real `docker-py`) | **Protocol-level fake engine** speaking the real Docker HTTP API over a unix socket (inventory, stats, top, logs, start/stop/pause, remove, prune, reconnect). **Not a real Docker daemon** — the fake can differ from real engines in details. |
| Docker CLI fallback | Real subprocesses against a fake `docker` executable |
| `tests/integration/*` | **Real** providers — automatically *skipped* when the provider is missing (a skip means "unverified", not "passed") |

Data-accuracy tests assert that configured RAM is never shown as actual, capacity ≠ backing size, per-image sizes are never summed, missing metrics are never zero and always carry a reason, and host processes are never shown as guest processes — including a sweep over every metric each collector produces.

## 11. Troubleshooting

| Symptom | Fix |
|---|---|
| Dashboard says *Agent unavailable* | `python run.py agent`; read `logs/agent.out` |
| *Port 8765 in use* | `python run.py stop`, or set `VMDM_PORT` |
| 401 from the API | Send `X-API-Key` (`python run.py show-key`) |
| Docker *permission denied* | Linux: `sudo usermod -aG docker $USER`, re-login |
| Docker not showing / daemon unreachable | Run `python run.py docker-check` (or Provider Diagnostics → *Run Docker self-check*): it names the first failing link (CLI → context → SDK → inventory) and its fix. Start Docker Desktop / `sudo systemctl start docker`; set `docker_host` for custom sockets. Docker Desktop contexts are auto-detected. |
| VMware shows only running VMs | Add your VM folders under *VMware discovery roots* in Settings |
| Hyper-V *permission denied* | Run as Administrator or join *Hyper-V Administrators* |
| VirtualBox permission/driver errors | `sudo /sbin/vboxconfig`, add user to `vboxusers` |
| Guest agent not matched | Link it manually in Settings → Guest agents |
| Need to report a bug | Provider Diagnostics → *Download diagnostic report* (secrets excluded) |

Logs: `logs/agent.log` (JSON: timestamp, severity, component, provider, operation, error_code, message).

## 12. Safe shutdown & uninstall

`Ctrl+C` in the launcher window, or `python run.py stop`. To uninstall delete the project folder (it includes `.venv`, `data/` and `logs/`); nothing is installed system-wide except guest agents you installed yourself (`systemctl disable --now vmdm-guest-agent` / `Unregister-ScheduledTask 'VMDM Guest Agent'`).

## 13. Project layout
`agent/` (API, collectors, models, services, storage, utils) · `dashboard/` (Streamlit pages) · `guest-agent/` · `config/` · `scripts/` · `tests/` · `run.py`. Docker support is split into `docker_parsers.py` (pure), `docker_transport.py` (SDK + CLI) and `docker.py` (collector) for testability.
