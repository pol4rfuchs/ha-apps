# Changelog

## [16.0.28](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.27...forgejo-v16.0.28) (2026-12-24)


### Bug Fixes

* **forgejo:** update upstream to 17.0.5 (changelog: https://codeberg.org/forgejo/forgejo/releases/tag/v17.0.5) ([#1172](https://github.com/pol4rfuchs/ha-apps/issues/1172)) ([9aff00b](https://github.com/pol4rfuchs/ha-apps/commit/9aff00b5dc80d6dde3d676796a8c893ca92c3c8e))

## [16.0.27](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.26...forgejo-v16.0.27) (2026-12-22)


### Bug Fixes

* **forgejo:** update upstream to 17.0.4 (changelog: https://codeberg.org/forgejo/forgejo/releases/tag/v17.0.4) ([#1139](https://github.com/pol4rfuchs/ha-apps/issues/1139)) ([97c4ac7](https://github.com/pol4rfuchs/ha-apps/commit/97c4ac7ce6c29acab4614d290a55e60208c9d266))

## [16.0.26](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.25...forgejo-v16.0.26) (2026-12-10)


### Bug Fixes

* **forgejo:** update upstream to 17.0.3 (changelog: https://codeberg.org/forgejo/forgejo/releases/tag/v17.0.3) ([#1084](https://github.com/pol4rfuchs/ha-apps/issues/1084)) ([fefbfca](https://github.com/pol4rfuchs/ha-apps/commit/fefbfca273ca4f1f20272db8dac007a01d0c0a30))

## [16.0.25](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.24...forgejo-v16.0.25) (2026-12-08)


### Bug Fixes

* **forgejo:** enable AppArmor, fix crash handling, SSH port and stale texts ([#1071](https://github.com/pol4rfuchs/ha-apps/issues/1071)) ([776bdec](https://github.com/pol4rfuchs/ha-apps/commit/776bdecfb64b6a1d21408b61a863c2890eca0696))

## [16.0.24](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.23...forgejo-v16.0.24) (2026-11-27)


### Bug Fixes

* **forgejo:** update upstream to 17.0.2 (changelog: https://codeberg.org/forgejo/forgejo/releases/tag/v17.0.2) ([#975](https://github.com/pol4rfuchs/ha-apps/issues/975)) ([b96389e](https://github.com/pol4rfuchs/ha-apps/commit/b96389e5189e99589955c3094df1b423057e13db))

## [16.0.23](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.22...forgejo-v16.0.23) (2026-11-13)


### Bug Fixes

* **apps:** clear Supervisor warnings (translations network, app_config map) ([#870](https://github.com/pol4rfuchs/ha-apps/issues/870)) ([74b5408](https://github.com/pol4rfuchs/ha-apps/commit/74b54080a750ff55f3dff6fe9714a1c469764d57))

## [16.0.22](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.21...forgejo-v16.0.22) (2026-11-12)


### Bug Fixes

* **forgejo:** pull the base image from Forgejo's mirror data.forgejo.org ([#865](https://github.com/pol4rfuchs/ha-apps/issues/865)) ([fad9e48](https://github.com/pol4rfuchs/ha-apps/commit/fad9e4831fe6083362b4307d07ec9f749fd259bf))

## [16.0.21](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.20...forgejo-v16.0.21) (2026-10-31)


### Bug Fixes

* **forgejo:** update upstream to 17.0.1 (changelog: https://codeberg.org/forgejo/forgejo/releases/tag/v17.0.1) ([#708](https://github.com/pol4rfuchs/ha-apps/issues/708)) ([184121f](https://github.com/pol4rfuchs/ha-apps/commit/184121f047cfa478c1cdb835cac14fd63e851b81))

## [16.0.20](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.19...forgejo-v16.0.20) (2026-10-17)


### Bug Fixes

* **forgejo:** update upstream to 17.0.0 (changelog: https://codeberg.org/forgejo/forgejo/releases/tag/v17.0.0) ([#591](https://github.com/pol4rfuchs/ha-apps/issues/591)) ([21226c4](https://github.com/pol4rfuchs/ha-apps/commit/21226c4c9cc2893047f01fc34405aaa0676c1485))

## [16.0.19](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.18...forgejo-v16.0.19) (2026-10-11)

### Bug Fixes

* **forgejo:** warn when domain is unset and install envsubst for first start ([#501](https://github.com/pol4rfuchs/ha-apps/issues/501)) ([07bdc44](https://github.com/pol4rfuchs/ha-apps/commit/07bdc448b7223b2b5cc54b5b27770851c1c8adba))

## [16.0.18](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.17...forgejo-v16.0.18) (2026-10-04)

### Bug Fixes

* **forgejo:** bump base image to hassio-addons/base 21.0.7 ([#457](https://github.com/pol4rfuchs/ha-apps/issues/457)) ([0f0c61a](https://github.com/pol4rfuchs/ha-apps/commit/0f0c61a0d895b0acccfc1925af706d229001718e))

## [16.0.17](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.16...forgejo-v16.0.17) (2026-10-01)

### Bug Fixes

* **forgejo:** replace ingress with webui (assets broken behind ingress) ([a7ecce7](https://github.com/pol4rfuchs/ha-apps/commit/a7ecce723edbc41850eb5f2803ea8b4f5572c3b0))

## [16.0.16](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.15...forgejo-v16.0.16) (2026-10-01)

### Bug Fixes

* **forgejo:** disable apparmor until s6 baseline is fixed ([fb1c8b4](https://github.com/pol4rfuchs/ha-apps/commit/fb1c8b438963b3584fab639c1cb0d4fd2ec3b12a))

## [16.0.15](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.14...forgejo-v16.0.15) (2026-09-19)

### Bug Fixes

* **forgejo:** update upstream to 16.0.5 (changelog: https://codeberg.org/forgejo/forgejo/releases/tag/v16.0.5) ([#394](https://github.com/pol4rfuchs/ha-apps/issues/394)) ([6c405d5](https://github.com/pol4rfuchs/ha-apps/commit/6c405d5552c069c568c201f954c0dc023582480f))

## [16.0.14](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.13...forgejo-v16.0.14) (2026-09-11)

### Bug Fixes

* **forgejo:** update upstream to 16.0.4 (changelog: https://codeberg.org/forgejo/forgejo/releases/tag/v16.0.4) ([#370](https://github.com/pol4rfuchs/ha-apps/issues/370)) ([ebf0a9e](https://github.com/pol4rfuchs/ha-apps/commit/ebf0a9e3c80332819e2184d4de42da4afe0e1d55))

## [16.0.13](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.12...forgejo-v16.0.13) (2026-08-23)

### Bug Fixes

* **forgejo:** update upstream to 16.0.3 (changelog: https://codeberg.org/forgejo/forgejo/releases/tag/v16.0.3) ([#319](https://github.com/pol4rfuchs/ha-apps/issues/319)) ([5c74c81](https://github.com/pol4rfuchs/ha-apps/commit/5c74c812f46acaf7c585bc4a89ad80169499ae23))

## [16.0.12](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.11...forgejo-v16.0.12) (2026-08-01)

## [16.0.11](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.10...forgejo-v16.0.11) (2026-08-01)

### Bug Fixes

* **forgejo:** update upstream to 16.0.2 ([#254](https://github.com/pol4rfuchs/ha-apps/issues/254)) ([68da4a4](https://github.com/pol4rfuchs/ha-apps/commit/68da4a4b81eca1764416cc6c1872951f05079190))

## [16.0.10](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.9...forgejo-v16.0.10) (2026-07-25)

### Bug Fixes

* **forgejo:** update upstream to 16.0.1 ([#227](https://github.com/pol4rfuchs/ha-apps/issues/227)) ([c92aa96](https://github.com/pol4rfuchs/ha-apps/commit/c92aa96297c08f0807c045a6a981ff00325913b4))

## [16.0.9](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.8...forgejo-v16.0.9) (2026-07-23)

### Bug Fixes

* **forgejo:** correct swapped en/de translations, add DOCS.md, --- header, drop -ha-app suffix, fix stale build.yaml reference in README ([c8dece9](https://github.com/pol4rfuchs/ha-apps/commit/c8dece97f0881af934af01d938814cb67cf2c3de))

## [16.0.8](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.7...forgejo-v16.0.8) (2026-07-21)

### Bug Fixes

* **forgejo:** update upstream to 16.0.0 ([#193](https://github.com/pol4rfuchs/ha-apps/issues/193)) ([202a50a](https://github.com/pol4rfuchs/ha-apps/commit/202a50af6e96f7c89cb9ad494b49b8f013f1faba))

## [16.0.7](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.6...forgejo-v16.0.7) (2026-07-19)

### Bug Fixes

* **forgejo:** add missing s6-overlay baseline paths to apparmor profile and re-enable apparmor ([45a39f9](https://github.com/pol4rfuchs/ha-apps/commit/45a39f9bdbd5cbef89725c67eb92e276445754fc))

## [16.0.6](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.5...forgejo-v16.0.6) (2026-07-13)

### Bug Fixes

* **forgejo:** update upstream to 15.0.4 ([#169](https://github.com/pol4rfuchs/ha-apps/issues/169)) ([29c83e4](https://github.com/pol4rfuchs/ha-apps/commit/29c83e4a49da0ef2852ab9a362b0e45a42c62e88))

## [16.0.5](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.4...forgejo-v16.0.5) (2026-06-20)

### Bug Fixes

* **forgejo:** sync version field to 16.0.4 ([7ebc916](https://github.com/pol4rfuchs/ha-apps/commit/7ebc91611cdb009641909a0e87b4dbd4090a911e))

## [16.0.4](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.3...forgejo-v16.0.4) (2026-06-20)

### Bug Fixes

* **forgejo:** disable apparmor to fix /init permission denied ([6c55409](https://github.com/pol4rfuchs/ha-apps/commit/6c55409ebedaa4a5f69c1b94b8333f13bbfb7213))

## [16.0.3](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.2...forgejo-v16.0.3) (2026-06-16)

## [16.0.2](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-vv16.0.1...forgejo-vv16.0.2) (2026-06-15)

### Bug Fixes

* **forgejo:** remove deprecated and invalid config fields ([0c15c83](https://github.com/pol4rfuchs/ha-apps/commit/0c15c839b3b5507fc57e876c07306fe6b854431f))

## [16.0.1](https://github.com/pol4rfuchs/ha-apps/compare/forgejo-v16.0.0...forgejo-vv16.0.1) (2026-06-15)

### Bug Fixes

* **forgejo:** update upstream to 15.0.3 ([56a191c](https://github.com/pol4rfuchs/ha-apps/commit/56a191c3cc6908d96bd12921764b69e121eba7f6))
* **forgejo:** update upstream to 15.0.3 ([edc5066](https://github.com/pol4rfuchs/ha-apps/commit/edc50660ac6d1e9939cab5846ad382b6e6be286d))

## [16.0.0] – 2026-05-14

### Features
- Initial release – Forgejo v16 (latest version)
- Platforms: amd64 + aarch64 (Raspberry Pi 4 & 5)
- HA Ingress integration with dynamic URL detection via the Supervisor API
- Multi-stage Dockerfile (HA base + Forgejo binary)
- SSH Git access with persistent host keys
- SSL/TLS support
- AppArmor security profile
- s6-overlay service architecture (proper HA integration)
- Configuration via FORGEJO__ environment variables + environment-to-ini
- Persistent data in addon_config (/config)
- GitHub Actions CI/CD: Codeberg → GitHub → GHCR Pipeline
