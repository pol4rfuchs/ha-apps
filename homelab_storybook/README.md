# HomeLab Storybook

<div align="center">

[![GitHub Repo](https://img.shields.io/badge/GitHub-ha--apps-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/pol4rfuchs/ha-apps)
[![App Version](https://img.shields.io/badge/HomeLab%20Storybook-0.0.1-5B6EE1?style=for-the-badge&logo=homeassistant&logoColor=white)](https://github.com/pol4rfuchs/ha-apps)
[![Home Assistant App](https://img.shields.io/badge/Home%20Assistant-App-41BDF5?style=for-the-badge&logo=homeassistant&logoColor=white)](https://www.home-assistant.io/addons/)

</div>

Experimental. A single Home Assistant app that will document the installation automatically: inventory,
generated pages, change journal and your own notes, stored locally in SQLite.

**Current state: Sprint B.** The app probes what the installation allows (capability matrix), runs a
resumable onboarding with a baseline snapshot of areas, floors, labels, devices and entities (sensitive entities
excluded, secrets and network identifiers redacted), and generates system and device pages. Your own notes on a
page are stored separately and never overwritten. There is no UI for this yet (placeholder page, API only);
change journal, relationships, the nine UI modules, export/restore and notifications are not implemented.
Tested in a Home Assistant test environment in Docker, not yet on real hardware.

Design rules that are already enforced in code:

- Home Assistant and the Supervisor are only read. Every request goes through an explicit allowlist and a
  write attempt fails before a network connection is opened.
- No token or secret is stored; the Supervisor token only lives in the process environment.
- Default Supervisor role (`hassio_role: default`); missing permissions will be shown as such, never as empty data.

See [DOCS.md](DOCS.md) for details.
