# NovaTech deployment

Run one exercise on a laptop first. The portal and PostgreSQL can also run inside an Ubuntu guest, with a Windows guest as the student workstation. All commands below assume the current directory is `Unified-Agent`. This profile runs independently of the legacy Docker collector and requires no Docker socket inside the app.

## Local Compose setup

Use Docker Engine 28+ or a current Docker Desktop, Compose v2 with `--wait`, and a Bash shell. Keep both passwords outside the checkout. Create them **once per deployment** and retain the file across restarts. The database password goes in a URL, so use hex.

```bash
mkdir -p "$HOME/.config/novatech"
export LAB_ENV="$HOME/.config/novatech/lab.env"
if [ ! -e "$LAB_ENV" ]; then
    (umask 077
     printf 'LAB_PASSWORD=%s\nLAB_DB_PASSWORD=%s\n' \
        "$(openssl rand -hex 16)" "$(openssl rand -hex 24)" > "$LAB_ENV")
fi
docker compose --env-file "$LAB_ENV" -f compose.lab.yaml up --build -d --wait
curl --fail http://127.0.0.1:8765/health
```

Open <http://127.0.0.1:8765/>. Use the portal password from `LAB_ENV`. Keep the file private. Shell environment variables take precedence over the file, so unset any previously exported `LAB_PASSWORD` or `LAB_DB_PASSWORD` first. The standard Compose stack uses the offline decision logic. PostgreSQL has no published port. The portal publishes IPv4 loopback only. Its Docker bridge allows outbound connections if the host has an uplink, so use the disconnected VM layout below for network isolation.

On subsequent logins, set `LAB_ENV` again. Stop the stack with the following command. The named PostgreSQL volume persists, including exercise history. PostgreSQL initializes its password only on the first boot of an empty volume.

```bash
export LAB_ENV="$HOME/.config/novatech/lab.env"
docker compose --env-file "$LAB_ENV" -f compose.lab.yaml down
```

## Optional two-guest KVM setup

The two guests share a private Layer 2 network. Neither guest has a physical uplink. The Windows guest uses an authenticated local tunnel to view the same portal. This demonstrates guest access without exposing a student-facing host port. The app observes its own activity, not general Windows endpoint logs.

### 1. Prepare offline media

Use your own licensed, preconfigured x86-64 images. Ubuntu Server needs Docker, Compose, OpenSSH server and a non-root login with key-based SSH access. Windows needs the OpenSSH client and a browser. Prepare these in a separate maintenance environment before isolating the lab. Keep the originals read-only and import disposable copies into virt-manager.

On a connected build machine of the same architecture as the Ubuntu guest, package the two service images. The temporary values satisfy Compose validation and are never passed as build arguments.

```bash
LAB_PASSWORD=build LAB_DB_PASSWORD=build docker compose -f compose.lab.yaml build portal
docker pull postgres:16-alpine
docker save -o "$HOME/novatech-images.tar" novatech-portal:local postgres:16-alpine
```

Transfer the archive and `compose.lab.yaml` to Ubuntu, for example on a read-only data ISO. Generate the actual `lab.env` inside Ubuntu with the password setup above. Avoid baking secrets into the images.

### 2. Define the private switch

On a Linux KVM host with libvirt, virt-manager and access to `qemu:///system`, check that the network and bridge names are unused. Run once.

```bash
virt-host-validate qemu
virsh -c qemu:///system net-list --all
virsh -c qemu:///system net-define infra/novatech.xml
virsh -c qemu:///system net-start novatech
virsh -c qemu:///system net-dumpxml novatech
```

Start the network again after a host reboot. The XML omits forwarding, DHCP and host IP assignments. Before testing, verify that `virbr-ntu` has no host address, including IPv6 link-local, and that the host firewall denies guest input and forwarding off that bridge. Guest-to-guest traffic must still pass. Use a dedicated development host for these guests.

### 3. Attach guests

Import the two images in virt-manager. For each VM select **only** the `novatech` virtual network and remove any default NAT interface. Disable shared folders, shared clipboard and USB passthrough. Use the firmware, disk controller and virtual TPM required by the image.

| Guest | vCPU | RAM | Static IPv4 |
|---|---:|---:|---|
| Ubuntu Server | 2 | 3 GiB | 192.0.2.10/24 |
| Windows 11 | 2 | 4 GiB | 192.0.2.20/24 |

Use the guest network settings to leave gateway and DNS blank and disable IPv6 on the lab NICs. Confirm `ip route` in Ubuntu and `route print` on Windows show no default route. Ubuntu's Docker networks will also appear locally. Permit SSH from the workstation on the Ubuntu guest only.

### 4. Start the portal offline

Inside Ubuntu, in the directory containing the Compose file, import the archive and start from local images.

```bash
export LAB_ENV="$HOME/.config/novatech/lab.env"
docker load -i "$HOME/novatech-images.tar"
docker compose --env-file "$LAB_ENV" -f compose.lab.yaml up --no-build --pull never -d --wait
curl --fail http://127.0.0.1:8765/health
```

In Windows PowerShell, replace `labuser` with the Ubuntu account. Verify the SSH host fingerprint against the Ubuntu console before accepting. Leave the shell open.

```powershell
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8765:127.0.0.1:8765 labuser@192.0.2.10
```

Open <http://127.0.0.1:8765/> on Windows. Direct connections to Ubuntu on ports 8765 and 5432 should fail. Verify a portal action and confirm its event appears in the exercise. Close the tunnel and verify the Windows browser loses access. Shut down both guests before stopping the network with `virsh -c qemu:///system net-destroy novatech`. That command stops the virtual switch and leaves its definition in place.

## Local development without Docker

From Unified-Agent use Python 3.12 in a fresh virtual environment. Keep the legacy collector requirements in their own environment. The following Bash commands generate a temporary portal password and run one Uvicorn worker.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-lab.txt
export LAB_PASSWORD="$(openssl rand -hex 16)"
printf 'Local lab password  %s\n' "$LAB_PASSWORD"
python -m uvicorn lab:app --host 127.0.0.1 --port 8765
```

Open <http://127.0.0.1:8765/>. PostgreSQL runs in the Compose profile. Without DATABASE_URL, this command uses a local lab.sqlite3 file that survives restart. Use a single worker because login sessions are in process and expire after four hours or restart. Use only on a trusted, private machine. This is one shared operator account. Anyone signed in can reset the current attempt or view archived evidence. Keep real employee and student data out of the lab.

## Check the two branches

1. Start **Defend the enterprise**. The file service returns HTTP 503. Read the audit trail and then restore. Under the default rules, the agent adds an identity review and both files return 403. Reinstate Maya. The handbook opens but the forecast remains blocked until renewal. Verify both reads.
2. Reset and restore before reading the audit trail. The agent gives recovery guidance and the handbook opens immediately. The finance grant still needs review.
3. Switch to **Challenge the defender**. Download the handbook or run the regular access check before requesting an export. The first response restricts only finance. Repeat the request to trigger a temporary hold. Inspect containment and submit the training review to recover. A fresh attempt without the baseline goes straight to a hold.

The exercise operates on application permissions. The student can see the same result in the document endpoints and timeline. Incident details, approvals and employee identities are fictional. The agent reacts to exercise actions and recorded reads. It does not monitor the guest desktop or run commands on it.

Each mode has four milestones worth 25 points each. Repeated actions cannot earn duplicate points. The current view shows up to 50 recent events. Export evidence downloads the full attempt including timestamps, history, selected policy and results. To retrieve an archived run while logged in, use `/api/evidence?attempt=ATTEMPT_ID` with the identifier from the console. No automatic retention limit is configured.

## Optional local inference

With Ollama running on the same machine as the Python process, set `LAB_OLLAMA_MODEL` to an already installed model tag before launching the local development server. The Python process contacts only loopback port 11434. It sends a small set of exercise indicators and allowed responses. The model can select coaching or an identity review after recovery, and a grant restriction or an account hold on the first export request. Invalid output, errors and timeouts use the rules fallback. Repeat export requests always trigger a hold. Scoring and document authorization stay in Python. Leave this variable unset for the repeatable baseline. The isolated Compose profile uses rules.

## Tests

```bash
python -m pip install -r requirements-test.txt
python -m pytest -q
```

Tests use a temporary SQLite database and mocked model and Docker responses. Test the live Compose stack separately with the walkthrough above. For an occupied local port, set LAB_PORT before starting Compose and use that port in the browser and tunnel.

## Laptop readiness check

From the repository root run `python3 Unified-Agent/device_check.py` with Python 3.12, or use `py -3.12` in Windows PowerShell. No virtual environment is needed. It queries local libvirt read-only and requests the Ollama tag list on loopback. It does not start guests, change networks, download models or install software. The Docker check only detects the CLI.

Use `--require-kvm` to return a nonzero exit code when device access, libvirt capabilities or the active private network definition are missing. This does not test traffic isolation. Complete the firewall and guest checks above before using the guest pair.

To exercise the decision adapter, append `--probe-model MODEL_TAG` with an exact tag printed by the check. Choose a locally installed model. This sends one synthetic exercise observation to Ollama and reports the selected response and latency. A fallback decision fails this test. The probe affects only this command. Set LAB_OLLAMA_MODEL separately to enable the same model in the standalone portal.
