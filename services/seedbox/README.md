# Seedbox

Open **Seedbox** on the private Home Server landing page. The card opens `/seedbox/` on the same host and port. Sign in to the torrent client to add a torrent file or inspect a transfer. Copy completed files from `/complete` over read-only SFTP. [Product requirements](prd.md) · [V1 technical design](v1-technical-design.md)

| Task | Files |
| --- | --- |
| Deploy the `seedbox` project | [Compose](docker-compose.yml), [example environment](.env.example), [handover check](check-handover.sh), [torrent client startup](start.sh) |
| Configure the Pi’s file account | [SFTP setup, sshd configuration and mount unit](sftp/) |
| Verify the service | [Browser and stack handover](tests/smoke_seedbox_access.py), [SFTP access](tests/smoke_seedbox_sftp.py), [Compose network checks](tests/test_torrent_client_network.py), [disposable fixtures and seeding check](tests/fixtures/) |
| Deploy through Komodo | [Stack definitions](../../komodo/stacks.toml), [deployment procedure](../../komodo/procedures.toml), [mounts and Proton DNS](../../komodo/variables.toml) |
| Trace browser and torrent traffic | [Landing page](../../stacks/entrypoint/entrypoint/index.html.template), [Traefik routes](../../stacks/entrypoint/traefik/dynamic.yml), [host firewall](../../host/portable/network.py), [network setup](../../host/portable/README.md) |
| Run CI | [Workflow](../../.github/workflows/validate.yml), [local checks](../../docs/operations.md#ci-and-local-verification) |

## Cut over from media

Use the deployment window in [#28](https://github.com/jrudavicius/home-server/issues/28). Torrent transfers and the private web interface pause during the handover. Plex can keep serving from `media`. The shared Komodo TOML also triggers change detection for entrypoint, observability and media.

1. Before merging or retrying after rollback, pause the GitHub push deployment webhook, let the current procedure finish, and coordinate manual deployments. Save the deployed revision, its Compose files, startup script, private stack environments and Komodo definitions together outside the linked checkout. Stage the reviewed revision in a separate checkout on the Pi. From its root, run `test -r services/seedbox/check-handover.sh` before taking the old daemon offline. Use that checkout for steps 2 and 3.
2. While the old client is running, record its mount sources with the command below. Match `/config`, `/run/secrets/transmission_user_password`, `/downloads` and `/watch` to the new stack’s settings. Use the existing owner login. Record the retained torrent list, a known completed torrent’s info hash and state, its relative filename and the output of `sha256sum` on that file. Check Plex playback or its `/identity` endpoint. Verify the [data disk](v1-technical-design.md#prepare-the-seedbox-directories), [SFTP export](sftp/README.md) and [Proton guard and bridges](../../host/portable/README.md) before proceeding.

   ```sh
   docker inspect --format '{{range .Mounts}}{{println .Destination .Source}}{{end}}' media-torrent-client
   PREVIOUS_MEDIA_PROJECT=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project"}}' media-torrent-client)
   ```

   Save `PREVIOUS_MEDIA_PROJECT` with the rollback environment. A manual deployment can use a custom project name and still create `media-torrent-client`.

   Read the former hostname with `docker exec entrypoint-reverse-proxy printenv TRANSMISSION_TRAEFIK_HOST`. Carry that value into the reviewed `entrypoint` environment in [the Komodo stack definition](../../komodo/stacks.toml) or the new manual `stacks/entrypoint/.env`. The proxy rejects both that hostname and `transmission.home.arpa` even while their DNS records point to the Pi.

3. Stop the old torrent client cleanly, then remove its container. This releases the profile and prevents a later container restart from reclaiming it. Use the recorded mount paths for the entire handover. Keep Plex running.

   ```sh
   docker stop --timeout 60 media-torrent-client
   docker rm media-torrent-client
   sh services/seedbox/check-handover.sh
   docker ps -q | xargs -r docker inspect --format '{{range .Mounts}}{{println .Source $.Name}}{{end}}'
   ```

   Continue only after the handover check succeeds and the list of running mounts has no entry for the profile source recorded in step 2.

4. With the reviewed revision on `main` and the procedure idle, manually sync `home-server-resources`. Check the `seedbox` stack’s populated profile, download and password paths against step 2.

   - **First cutover.** Run `home-server-deploy`. Entrypoint supplies the internal UI bridge before the separate Seedbox action starts the daemon.
   - **Retry after rollback.** Komodo retains the previous deployment history. Its `DeployStackIfChanged` stages can succeed with identical files while the old listener is still active and the Seedbox container is absent. In Komodo, run **Deploy** (`DeployStack`) on `entrypoint` and wait for success. Then run **Deploy** on `seedbox`. Keep the webhook paused through step 5. [Komodo’s unchanged-files check](https://github.com/moghtech/komodo/blob/v2.3.3/bin/core/src/api/execute/stack.rs#L453-L465)
   - **Manual Compose.** Deploy the reviewed `stacks/entrypoint/` first. From `services/seedbox/`, run `sh check-handover.sh && docker compose up -d` with the matching private environment.

5. Inspect `seedbox-torrent-client` and repeat the running-mount check from step 3. Exactly one running container, `seedbox-torrent-client`, must own the recorded profile. Follow **Seedbox** from the private landing page, sign in at `/seedbox/`, refresh the retained list, and compare the info hash and file checksum. Verify the former hostname and listener are retired, then check seeding, the read-only SFTP copy, Plex and the host guard. Re-enable the webhook after the deployment and access checks pass.

## Roll back to media

1. Keep deployment triggers paused and wait for an idle procedure. Stop and remove `seedbox-torrent-client` before starting the old service. If the new deployment failed partway, inspect the containers and remove any new daemon it created. Confirm the profile has no running owner. Keep its volumes and bind-mounted data.
2. From the saved revision and environments, restore the previous entrypoint stack. In the previous `stacks/media/` directory, start only the old client with the saved private environment and project name:

   ```sh
   docker compose --env-file "$PREVIOUS_MEDIA_ENV" -p "${PREVIOUS_MEDIA_PROJECT:?Use the recorded media project}" \
     -f docker-compose.yml -f docker-compose.seedbox-v1.yml up -d --no-deps torrent-client
   ```

3. Check that `media-torrent-client` alone owns the same profile. Verify the old private login, retained torrent and file checksum, Plex, SFTP and Proton protection. The proxy maps the private browser path to the daemon’s original internal RPC path, so rollback can reuse the current profile. Restore the matched Komodo definitions and Git deployment revision before resuming the webhook. Resource Sync retains extra resources, so keep the `seedbox` stack stopped while `media` owns the profile.

For another cutover, repeat the [handover](#cut-over-from-media) from step 1 and use the explicit retry deployments in step 4.

## Live checks for #28

- On the Mac and iPhone at home, disconnect Netcup, open the landing page at the Pi’s LAN address and follow **Seedbox**. In a fresh browser session, verify the sign-in challenge, refresh the list, upload a torrent and open its inspector. The URL and asset/RPC requests must stay on the same host and port under `/seedbox/`.
- Repeat on both devices from away over Netcup at `http://10.77.77.2/seedbox/`. Disconnect Netcup while signed in. Verify the sign-in page is unreachable and a fresh torrent-list POST fails. Use a new request to distinguish loss of access from data already visible in a tab.
- Test the recorded former hostname, port `9091`, `/transmission/web/` and `/transmission/rpc` at home and over Netcup. With a valid owner login, also try `/seedbox/web/` and `/seedbox/rpc` on the former hostname. All retired routes must refuse access without redirecting. Verify the other landing-page services and the existing public webhook boundary. Record device results, retained-state checks and live traffic observations in [#28](https://github.com/jrudavicius/home-server/issues/28). [Full file-copy and VPN acceptance scenarios](v1-technical-design.md#ci-coverage-and-home-server-acceptance)
