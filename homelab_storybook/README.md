# HomeLab Storybook

<div align="center">

[![GitHub Repo](https://img.shields.io/badge/GitHub-ha--apps-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/pol4rfuchs/ha-apps)
[![App Version](https://img.shields.io/badge/HomeLab%20Storybook-0.0.1-5B6EE1?style=for-the-badge&logo=homeassistant&logoColor=white)](https://github.com/pol4rfuchs/ha-apps)
[![Home Assistant App](https://img.shields.io/badge/Home%20Assistant-App-41BDF5?style=for-the-badge&logo=homeassistant&logoColor=white)](https://www.home-assistant.io/addons/)

</div>

Experimental. A single Home Assistant app that will document the installation automatically: inventory,
generated pages, change journal and your own notes, stored locally in SQLite.

**Current state: Sprint D.** The app has a working web UI for all nine modules (system overview, network, devices and
integrations, automations, apps and services, change journal, issues, backup and recovery, projects), in English and
German, light and dark, usable on a phone. It probes what the installation allows, runs a resumable onboarding,
stores a redacted inventory, records typed changes between scans (with review and a read-only time travel), builds
relationships with evidence and confidence, reads automation and script references where their configuration is
readable, and reports documentation health as two separate numbers (discovery coverage and documentation quality).
Your own pages, issues, projects and notes are stored separately and never overwritten by scans.

Not implemented yet: global search, export and restore of the app's own data, notifications (ntfy), performance
guards. Tested in a Home Assistant test environment in Docker, not yet on real hardware.

Design rules that are already enforced in code:

- Home Assistant and the Supervisor are only read. Every request goes through an explicit allowlist and a
  write attempt fails before a network connection is opened.
- No token or secret is stored; the Supervisor token only lives in the process environment.
- Default Supervisor role (`hassio_role: default`); missing permissions will be shown as such, never as empty data.

See [DOCS.md](DOCS.md) for details.
