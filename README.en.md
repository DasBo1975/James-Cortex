# James Cortex

*Keep it simple.* &nbsp; · &nbsp; **LOCAL · INDEPENDENT · INTELLIGENT**

[![Release](https://img.shields.io/github/v/release/DasBo1975/James-Cortex?include_prereleases&label=release&color=00796b)](https://github.com/DasBo1975/James-Cortex/releases)
[![Downloads](https://img.shields.io/github/downloads/DasBo1975/James-Cortex/total?label=downloads&color=12669c)](https://github.com/DasBo1975/James-Cortex/releases)
[![AGPL-3.0-only](https://img.shields.io/badge/license-AGPL--3.0--only-444)](LICENSE)
[![Debian 13](https://img.shields.io/badge/Debian-13-A81D33)](OPERATIONS.md)
[![SQLite](https://img.shields.io/badge/storage-SQLite%20%7C%20PostgreSQL-335972)](GUIDE.md)

**[Deutsch](README.md) · [English](README.en.md)** &nbsp; | &nbsp; [Releases](https://github.com/DasBo1975/James-Cortex/releases) · [Changelog](CHANGELOG.md)

**James Cortex is a local-first, self-hosted voice and smart-home assistant.** Its modular platform runs independently on your server and includes a web interface, user management and a local SQLite database. Choose the devices, models, speech services and information sources that fit your needs. You can set up each connection independently.

- **Available today** · Connect devices directly through ioBroker. Use the Model Context Protocol (MCP) to connect other compatible software through individual MCP servers or multiple hubs.
- **Planned** · Direct device integrations for Home Assistant and Homematic CCU3.

“Is the studio light still on?” With a configured light, James can answer directly from the current device state. For “How do the readings in the studio fit together?” James can collect the relevant values and ask your model to interpret them.

![Personal and installation settings in the English interface](docs/en.png)

## 1 · Install

Use **Debian 13 with systemd, a reachable IPv4 address and a current browser**. A tested starting point for the main service is 2 vCPUs, 2 GiB RAM and 12 GiB storage. Installation requires access to Debian package repositories and GitHub. Start with built-in SQLite and add services in your browser as needed.

Open [Releases](https://github.com/DasBo1975/James-Cortex/releases). Select the version shown in the command below and compare the command with **INSTALL.txt** for that release and verify the package checksum through a second trusted channel. Run the entire line as **root** in the Debian console.

<!-- install:start -->
```bash
(set -eu; test "$(id -u)" = 0; . /etc/os-release; test "$ID-$VERSION_ID" = debian-13; test -d /run/systemd/system; d=$(mktemp -d); trap 'rm -f "$d/james.deb"; rmdir "$d"' EXIT; export DEBIAN_FRONTEND=noninteractive; apt-get update; apt-get install -y --no-install-recommends ca-certificates curl; curl -fsSL --proto '=https' --proto-redir '=https' 'https://github.com/DasBo1975/James-Cortex/releases/download/v0.4.0-beta2/james-cortex_0.4.0-beta2_all.deb' -o "$d/james.deb"; echo '566cf8040db101033788c81acbddc944329084dc667cc62c06815f40fa481452  '"$d/james.deb" | sha256sum -c -; chmod 755 "$d"; apt-get install --no-remove -y --no-install-recommends "$d/james.deb"; test "$(dpkg-query -W -f='${Version}' james-cortex)" = '0.4.0~beta2'; cd /usr/share/james-cortex; echo '9c294707089fbf9d1ea8cda718a9a9e210e105be57c2883a8125d1ca77a546a9  PAYLOAD.sha256' | sha256sum -c -; sha256sum --quiet -c PAYLOAD.sha256; bash install.sh)
```
<!-- install:end -->

The command downloads the Debian package over HTTPS, verifies SHA-256, installs dependencies and checks the installation files before starting the service. See [Operations](OPERATIONS.md) for multiple network interfaces or a port conflict.

## 2 · Sign in for the first time

1. On a PC, tablet or phone, open the address printed in the terminal, typically `https://SERVER-IP:8443/`. If your browser warns about the certificate, compare its SHA-256 fingerprint with the one in the terminal. Stop if they differ.
2. **The first account becomes administrator.** Install on a trusted network, register immediately and keep the service off the public internet. Choose a username and password, confirm the password and sign in.
3. Keep **SQLite** in the setup wizard to store data on the James server. For **PostgreSQL** you need a prepared server with TLS and a dedicated empty schema. Changing the active database later requires a migration.
4. Choose English or German and name your assistant. You can skip the remaining setup, explore the interface and manage memories. Connect a model server when you want open-ended conversations.

## 3 · Connect a service

**Find → select → connect → configure → test.** Start in **Settings**. For model and speech servers you can search a local network you control or enter an address manually. Test the service after connecting. A reachable address alone does not tell you which models, voices or tools you can use.

![Connections with local SQLite and an unchecked example ioBroker connection in the German interface](docs/connections.png)

### Example with ioBroker

1. Open **Enums** in ioBroker Admin. Create a category called **James** or use an existing enumeration. Check its actual object ID, for example `enum.james`.
2. Add individual data points as members. For a dimmable light, select the on/off state and brightness. Selecting a device folder alone is insufficient. Save in ioBroker.
3. Open **Settings → Connections → + Add connection → ioBroker**. Prefer the standalone **WebSocket** adapter or choose the web adapter’s configured **Pure WebSockets** or **Socket.IO** mode. Alternatively, select **Simple-API** with its adapter. You only need one.
4. Enter the address including protocol and port. Prefer HTTPS and a restricted account. Confirm administrator or unauthenticated access explicitly. An endpoint without sign-in may grant full administrator rights. Category limits apply only inside Cortex. Select **Check connection**. You can test access before creating a category.
5. Use the arrow beside the category field to see available entries. Select your category or enter its exact ID. Choose **Load data points**, review the list and select **Save configuration**. If entries are missing, check membership and read access in ioBroker.
6. Open **Devices → Inbox**. Group related properties into one device, give it a name and optional aliases, assign a room and save.
7. Enable **Direct answers** for the values you need. Grant **Switch on and off** and **Allow dimming · 1–100%** only for suitable properties. Check account permissions too. Ask for the current state first and test control with virtual points before operating real devices.

**Presence** can be represented by suitable yes/no reports. Check their source, quality and age. An incoming report cannot verify a switching action or identify the person speaking.

<details>
<summary>Optional ioBroker companion script</summary>

The script sends technical information such as heartbeat, request path, timings and connection status to ioBroker. Normal device access works without it.

Expand the configured ioBroker connection and open the companion section. Review the suggested path `0_userdata.0.Home-Services.JamesCortex` or keep your own. Generate the script and install it through the JavaScript instance in ioBroker. Enable reporting after setup. [Instructions and permissions](GUIDE.md#optionales-statusskript--optional-status-script)

</details>

## 4 · How James handles requests

| Path | What James does | Model use |
| --- | --- | --- |
| **A · Direct** | Answers unambiguous device questions, performs permitted switching or dimming and reads the result back. | No LLM. The device service must be reachable. |
| **B · Interpret** | Selects device information and readings relevant to your question. | A configured model interprets the context and responds. |
| **C · Research** | Handles open-ended conversations and offers approved read tools from connected sources when needed. | The model chooses tools and interprets the results. |

Direct device requests remain available if the model server goes offline. Specify a room when several devices match. For important actions check the execution record and the physical device.

## 5 · Extend and manage James

- **Models.** In **Settings → Models**, check multiple compatible servers, retrieve available models, give them friendly names, switch between them and choose a default. Streaming displays text as it is generated. The expert section contains supported parameters.
- **Information sources.** Connect multiple MCP hubs or individual MCP servers in parallel. Read tool descriptions, organize tools into groups and enable them individually. New tools start disabled. Enabling a tool cannot extend permissions granted by its server.
- **Accounts and personality.** Administrators manage accounts, roles, registration and device access. Rooms and devices can be shared. Each account can choose its interface language and configure a personal conversation profile.
- **Memory.** Check whom a memory concerns and confirm its proposed meaning. Find, correct or delete entries later. Personal memories remain separate from shared household knowledge. Deleting a conversation does not delete memories saved from it.
- **Speech and voice.** Find a compatible speech service, select a language and voice and listen to a preview. Configure recognition and output independently. Assign compatible voice satellites to rooms. Voice diagnostics show the transcript, processing path and available timings.

![Voice diagnostics for a state query with no switching action](docs/voice.png)

All screenshots show the actual interface with synthetic examples. Depending on your request, locally stored information may be sent to the services you choose. [Data flows and privacy](PRIVACY.md)

## Updates and backups

Administrators can select **Check GitHub** or compare a local `release.json` file.

Before updating SQLite installations run `james-manage backup`. Encrypt and keep the archive, companion files and matching program version off-host. Use the command from the newer release you choose. Updates are manual. Recovery requires the matching application version. PostgreSQL needs separate backups and manual upgrades. [Full recovery procedure](OPERATIONS.md)

[Guide](GUIDE.md) · [Voice](VOICE.md) · [Memory](MEMORY.md) · [Security](SECURITY.md) · [License](LEGAL.md) · [Disclaimer](DISCLAIMER.md) · [Third parties](THIRD_PARTY_NOTICES.md) · [Contributing](CONTRIBUTING.md)

Developer · **DasBo1975** · <dasbo1975@outlook.de>

Developed with assistance from ChatGPT and Codex.
