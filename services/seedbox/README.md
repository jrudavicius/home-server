# Seedbox

The Seedbox downloads and seeds torrents on the Home Server. The owner manages torrents in a browser and copies completed files over read-only SFTP. [Product requirements](prd.md) · [V1 technical design](v1-technical-design.md)

The independent `seedbox` stack and the private `/seedbox/` browser route are in development for v1. The Pi currently runs the torrent client under `media`. [Implementation ticket](https://github.com/jrudavicius/home-server/issues/77) · [Pi deployment and acceptance](https://github.com/jrudavicius/home-server/issues/28)

## Find the implementation

The v1 implementation will move the Seedbox-specific files below into this directory. Until the cutover, use their current locations.

| What you need | Current files |
| --- | --- |
| Run and configure Transmission | [Compose service](../../stacks/media/docker-compose.yml), [v1 overlay](../../stacks/media/docker-compose.seedbox-v1.yml), [startup script](../../stacks/media/seedbox/start.sh), [example environment](../../stacks/media/.env.example) |
| Copy completed downloads | [SFTP setup and host files](../../host/seedbox-sftp/) |
| Verify access and seeding | [Browser smoke test](../../tests/smoke_seedbox_access.py), [seeding check](../../tests/fixtures/seedbox-seeding.py), [SFTP smoke test](../../tests/smoke_seedbox_sftp.py) |

## Shared Home Server configuration

- Deploy the Seedbox through the [Komodo stacks](../../komodo/stacks.toml) and [coordinated deployment procedure](../../komodo/procedures.toml).
- Find the private browser route in [Traefik](../../stacks/entrypoint/traefik/dynamic.yml) and the service card on the [landing page](../../stacks/entrypoint/entrypoint/index.html.template).
- Find the tunnel and firewall setup in the [host network guide](../../host/portable/README.md), and the automated checks in the [CI workflow](../../.github/workflows/validate.yml).
