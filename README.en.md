# James Cortex

*Keep it simple.* &nbsp; · &nbsp; **LOCAL · INDEPENDENT · INTELLIGENT**

[![Release](https://img.shields.io/github/v/release/DasBo1975/James-Cortex?include_prereleases&label=release&color=00796b)](https://github.com/DasBo1975/James-Cortex/releases)
[![Downloads](https://img.shields.io/github/downloads/DasBo1975/James-Cortex/total?label=downloads&color=12669c)](https://github.com/DasBo1975/James-Cortex/releases)
[![AGPL-3.0-only](https://img.shields.io/badge/license-AGPL--3.0--only-444)](LICENSE)
[![Debian 13](https://img.shields.io/badge/Debian-13-A81D33)](OPERATIONS.md)
[![SQLite](https://img.shields.io/badge/storage-SQLite%20%7C%20PostgreSQL-335972)](GUIDE.md)

**[Deutsch](README.md) · [English](README.en.md)** &nbsp; | &nbsp; [Releases](https://github.com/DasBo1975/James-Cortex/releases) · [Changelog](CHANGELOG.md)

“Is the studio light still on?” James Cortex can answer directly from ioBroker without a language model. Add a model and relevant information sources when you want to discuss your energy use.

Run James Cortex on your own server. Choose which devices, services and people can connect. You can rename your assistant.

![Account and installation settings with a sample account](docs/en.png)

## How requests work

| Path | Example | Processing |
| --- | --- | --- |
| **A · Direct** | “Dim the studio light to 40 percent.” | For an unambiguous target, James checks access, acts and reads the result back. No LLM required. |
| **B · Interpret** | “How do these readings fit together?” | James prepares relevant values for your model to interpret. |
| **C · Research** | “Which documents explain this setting?” | Your model can use approved read tools and summarize the results. |

Answers depend on connected sources. Models can make mistakes. Check important claims and actual device feedback.

## Start small

1. **Local storage.** Use integrated SQLite or configure an existing PostgreSQL server. Accounts and local settings remain on your server. Open-ended chat requires a compatible model server.
2. **Devices.** Connect via ioBroker WebSocket or Simple-API. Choose a category, group properties in the inbox and assign rooms. Enable switching and dimming individually. The status script is optional.
3. **Information sources.** Connect multiple MCP hubs or individual MCP servers. Review tools before enabling them. Accounts can share permitted devices while managing separate conversations and confirmed memories.
4. **Voice.** Choose compatible recognition and synthesis services and assign rooms to voice satellites. Diagnostics distinguish a state query from an action.

![Voice diagnostics in German for a synthetic read-only query](docs/voice.png)

## Install and update

Use Debian 13 with systemd on a trusted LAN. Start with 2 vCPUs, 2 GiB RAM and 12 GiB storage for the main service. Size external services separately.

1. Open [Releases](https://github.com/DasBo1975/James-Cortex/releases). Choose an approved release. Verify the package and hash following the [operations guide](OPERATIONS.md).
2. Run the **single line from INSTALL.txt** as root in the Debian console. It installs the required packages.
3. Open the printed HTTPS address on port 8443. Verify the certificate fingerprint and register the first administrator immediately.

Choose **Check GitHub** or compare release.json offline. Back up before running the new version’s command. Updates are manual. The badges include prereleases and count downloads across all release assets. They do not measure unique installations.

<details><summary>Local mode without a model</summary>

![Local home screen in German](docs/de.png)

</details>

**Preview limits.** Independent installation from the public release is pending. Automatic learning from ordinary conversations and automated migration of existing installations are outside this version. All screenshots use synthetic data.

[Guide](GUIDE.md) · [Voice](VOICE.md) · [Memory](MEMORY.md) · [Backup and restore](OPERATIONS.md) · [Privacy](PRIVACY.md) · [Security](SECURITY.md) · [License](LEGAL.md) · [Disclaimer](DISCLAIMER.md) · [Third parties](THIRD_PARTY_NOTICES.md)

Developer · **DasBo1975** · <dasbo1975@outlook.de>

Developed with assistance from ChatGPT and Codex.
