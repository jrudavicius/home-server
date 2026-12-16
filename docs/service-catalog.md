# Home Server service catalog

This map covers the portable Pi, its external dependencies, and the planned Personal Drive on the permanent Home Server. The implementation column describes the checked-in setup or design. Dated records show which behaviors have been tested on the Pi. [Service definitions](../GLOSSARY.md) · [How to choose a service boundary](agents/domain.md#designing-services)

## Personal services

| Service | What the person using it can do | Implementation and status |
| --- | --- | --- |
| **Seedbox** | Add a torrent from a browser and keep seeding it after the download finishes. | Transmission uses the data HDD and protected internet access. The 2026-12-10 cutover verified seeding and browser access on a Mac and an iPhone. Incoming peer connections and automatic authorization for the MyAnonamouse tracker are planned v1 additions. [Live cutover](https://github.com/jrudavicius/home-server/issues/28#issuecomment-7585554309) · [V1 design](../services/seedbox/v1-technical-design.md#planned-v1-connectivity) |
| **Media streaming** | Play media from the home library. | Plex reads the mounted media directory. The migration record confirms browser access and lists playback as an outstanding check. [Media stack](../stacks/media/docker-compose.yml) · [Migration record](portable-pi-migration.md#target-layout-and-staged-migration) |
| **Personal Drive** | Access personal files across devices and synchronize selected folders on each Mac. | Planned. Nextcloud is selected. The proposed installation uses private networking and an encrypted SSD. The Nextcloud All-in-One deployment and off-site recovery still need qualification. [Requirements](personal-drive-prd.md) · [V1 design](personal-drive-v1-technical-design.md) |

## Platform services

### Networking and access

| Service | Who relies on it and what they can verify | Implementation and status |
| --- | --- | --- |
| **Private remote access** | The operator can reach the Pi from an enrolled device away from home, including during a Pi-side Proton outage. | WireGuard through the Netcup gateway. A live outage and reboot were tested with the operator's Mac. [Host networking](../host/portable/README.md) · [Deployment record](portable-pi-migration.md#target-layout-and-staged-migration) |
| **Protected internet access** | The Pi and its containers can reach the internet through Proton. Torrent traffic is blocked if the tunnel fails. | The Pi's Proton WireGuard tunnel and host firewall enforce the policy. The migration tested Transmission during a disconnect and after recovery. [Deployment record](portable-pi-migration.md#target-layout-and-staged-migration) |
| **Private web routing** | A browser on the private network reaches the intended application by host or path, including the Seedbox web interface. | Traefik routes requests on the Pi. V1 Seedbox route acceptance is tracked with the service. [Routing configuration](../stacks/entrypoint/traefik/dynamic.yml) · [Seedbox acceptance](../services/seedbox/README.md#live-checks-for-28) |
| **Service directory** | The owner can find and open applications from one private landing page. | nginx serves the page in the entrypoint stack. Each card links to its application's path, port, or configured URL. [Landing page](../stacks/entrypoint/entrypoint/index.html.template) |
| **Deployment webhook delivery** | GitHub can deliver the signed deployment request to Komodo while application and administrative routes stay private. | Caddy receives HTTPS on Netcup and forwards the route through WireGuard. Komodo verifies the signature. The 2026-12-10 cutover records a paused GitHub push trigger. [Gateway guide and ngrok rollback](../host/netcup-webhook/README.md) · [Cutover record](https://github.com/jrudavicius/home-server/issues/28#issuecomment-7585554309) |

At one home, the MikroTik also protects other LAN devices. The portable Pi enforces its own outbound policy at either home. Local hostnames depend on the home's DNS. The Personal Drive design proposes private DNS on Netcup and trusted HTTPS for Drive clients. [Router policy](../router/README.md) · [Current private access](../host/portable/README.md#access-and-operation) · [Drive network design](personal-drive-v1-technical-design.md#private-access-and-the-drive-name)

### Running and recovering services

| Service | Who relies on it and what they can verify | Implementation and status |
| --- | --- | --- |
| **Container hosting** | Long-running applications configured to restart can come back after the Pi reboots. | Docker Engine on Linux uses Docker volumes and host-mounted directories. Application containers returned in the recorded portable Pi reboot test. [Host requirements](../README.md#requirements) · [Reboot record](portable-pi-migration.md#target-layout-and-staged-migration) |
| **Change validation** | The maintainer can check a proposed configuration and exercise it with fixtures before merging. | GitHub Actions runs configuration checks, unit tests, and smoke tests. [CI checks](operations.md#ci-and-local-verification) |
| **Service deployment** | The operator can apply a reviewed change and check that the affected stack runs the intended configuration. | Komodo syncs Git definitions and deploys changed Compose stacks in dependency order. [Coordinated deployments](../README.md#coordinated-deployments) |
| **Secrets management** | Workloads receive the credentials they need. For example, Komodo can start with the last delivered signing keys while the vault is sealed. | Configured through OpenBao and its Agents for selected signing secrets, alongside Komodo bootstrap and service-specific secret files. [OpenBao guide](openbao.md) · [Credential setup](../README.md#credential-setup) |
| **Host health monitoring** | The operator can see disk pressure on a monitored mount even when no deployment is running. | The same Komodo installation monitors the Pi through Periphery. Alerts appear in Komodo. Discord delivery is opt-in. [Health settings](../komodo/servers.toml) · [Alert behavior](operations.md#what-is-monitored) |
| **Container log search** | The operator can find recent log entries for a particular stack, service, or container. | Alloy collects Docker logs, Loki retains them, and Grafana provides search and log-based alerts. [Dashboards and alerts](../README.md#grafana-dashboards-and-alerts) |
| **Platform state recovery** | The operator can restore the Komodo database or the OpenBao vault to an isolated target and verify its contents. | Separate scheduled jobs create local Komodo and OpenBao snapshots. Each has its own restore procedure and recovery material. [Komodo recovery](komodo-backups.md) · [OpenBao recovery](openbao.md#restore-onto-an-isolated-host-or-project) |

The portable Pi migration also produced a one-time encrypted off-Pi copy. Personal Drive has its own proposed recurring off-site backup of files and service state, with a restore after loss of the machine as its acceptance check. Its user accounts, device access, and account recovery are part of the Drive design. [Migration backup scope](portable-pi-migration.md#preserved-baseline) · [Drive recovery design](personal-drive-v1-technical-design.md#restore-after-loss-of-the-pi-and-ssd) · [Drive accounts](personal-drive-v1-technical-design.md#accounts-clients-and-files)
