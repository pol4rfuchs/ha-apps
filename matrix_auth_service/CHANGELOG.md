# Changelog

## [1.0.11](https://github.com/pol4rfuchs/ha-apps/compare/matrix_auth_service-v1.0.10...matrix_auth_service-v1.0.11) (2026-12-10)


### Bug Fixes

* **matrix_auth_service:** update dependency element-hq/matrix-authentication-service to v1.31.0 ([#1077](https://github.com/pol4rfuchs/ha-apps/issues/1077)) ([2e8a40e](https://github.com/pol4rfuchs/ha-apps/commit/2e8a40eeb4c8c0fee76b66768746c6c7e0d26d09))

## [1.0.10](https://github.com/pol4rfuchs/ha-apps/compare/matrix_auth_service-v1.0.9...matrix_auth_service-v1.0.10) (2026-11-29)


### Bug Fixes

* **matrix_auth_service:** update dependency element-hq/matrix-authentication-service to v1.30.0 ([#989](https://github.com/pol4rfuchs/ha-apps/issues/989)) ([1201837](https://github.com/pol4rfuchs/ha-apps/commit/12018371f7da05ca356645fa2ef37513962536ea))

## [1.0.9](https://github.com/pol4rfuchs/ha-apps/compare/matrix_auth_service-v1.0.8...matrix_auth_service-v1.0.9) (2026-11-13)


### Bug Fixes

* **apps:** clear Supervisor warnings (translations network, app_config map) ([#870](https://github.com/pol4rfuchs/ha-apps/issues/870)) ([74b5408](https://github.com/pol4rfuchs/ha-apps/commit/74b54080a750ff55f3dff6fe9714a1c469764d57))

## [1.0.8](https://github.com/pol4rfuchs/ha-apps/compare/matrix_auth_service-v1.0.7...matrix_auth_service-v1.0.8) (2026-11-12)


### Bug Fixes

* **matrix_auth_service:** update dependency element-hq/matrix-authentication-service to v1.29.0 ([#859](https://github.com/pol4rfuchs/ha-apps/issues/859)) ([87310fa](https://github.com/pol4rfuchs/ha-apps/commit/87310fa4e4edc1c79c29842912e0d7d87f2881d3))

## [1.0.7](https://github.com/pol4rfuchs/ha-apps/compare/matrix_auth_service-v1.0.6...matrix_auth_service-v1.0.7) (2026-11-06)


### Bug Fixes

* **matrix_auth_service:** update dependency element-hq/matrix-authentication-service to v1.28.0 ([#814](https://github.com/pol4rfuchs/ha-apps/issues/814)) ([149c482](https://github.com/pol4rfuchs/ha-apps/commit/149c4825554ad43324f5cbeaaef656e030a31579))

## [1.0.6](https://github.com/pol4rfuchs/ha-apps/compare/matrix_auth_service-v1.0.5...matrix_auth_service-v1.0.6) (2026-10-16)


### Bug Fixes

* **matrix_auth_service:** make the add-on run, and handle the DB password safely ([#572](https://github.com/pol4rfuchs/ha-apps/issues/572)) ([ea03769](https://github.com/pol4rfuchs/ha-apps/commit/ea03769243636b455da289a9d40392533477eaa4))

## [1.0.5](https://github.com/pol4rfuchs/ha-apps/compare/matrix_auth_service-v1.0.4...matrix_auth_service-v1.0.5) (2026-10-14)


### Bug Fixes

* **matrix_auth_service:** update dependency element-hq/matrix-authentication-service to v1.27.0 ([#522](https://github.com/pol4rfuchs/ha-apps/issues/522)) ([a43c292](https://github.com/pol4rfuchs/ha-apps/commit/a43c2926df0476130dd9bd9e881a30f440a14bad))

## [1.0.4](https://github.com/pol4rfuchs/ha-apps/compare/matrix_auth_service-v1.0.3...matrix_auth_service-v1.0.4) (2026-10-04)


### Bug Fixes

* **matrix_auth_service:** replace placeholder defaults with neutral v… ([#460](https://github.com/pol4rfuchs/ha-apps/issues/460)) ([05c3fd7](https://github.com/pol4rfuchs/ha-apps/commit/05c3fd73889ee9d0f885c4f90d076ee9936ce414))

## [1.0.3](https://github.com/pol4rfuchs/ha-apps/compare/matrix_auth_service-v1.0.2...matrix_auth_service-v1.0.3) (2026-09-30)


### Bug Fixes

* **matrix_auth_service:** update dependency element-hq/matrix-authentication-service to v1.26.0 ([#419](https://github.com/pol4rfuchs/ha-apps/issues/419)) ([60fb608](https://github.com/pol4rfuchs/ha-apps/commit/60fb60853f13c6af220c06f49a8fb639f84aae83))

## [1.0.2](https://github.com/pol4rfuchs/ha-apps/compare/matrix_auth_service-v1.0.1...matrix_auth_service-v1.0.2) (2026-09-06)


### Bug Fixes

* **matrix_auth_service:** update dependency element-hq/matrix-authentication-service to v1.24.0 ([#354](https://github.com/pol4rfuchs/ha-apps/issues/354)) ([3e13247](https://github.com/pol4rfuchs/ha-apps/commit/3e13247f192e8b5212ce46a8bd4809b768457e64))

## [1.0.1](https://github.com/pol4rfuchs/ha-apps/compare/matrix_auth_service-v1.0.0...matrix_auth_service-v1.0.1) (2026-08-22)


### Bug Fixes

* **matrix_auth_service:** trigger release for v1.23.0 ([48fc450](https://github.com/pol4rfuchs/ha-apps/commit/48fc4508eb0fcd4f60104afac81363aec74e4ffd))

## 1.0.0 (2026-08-15)


### Features

* **matrix_auth_service:** initial add-on skeleton ([76b9e64](https://github.com/pol4rfuchs/ha-apps/commit/76b9e64e3ba5c0a829a01099f0a273cc5df26484))

## 0.1.0

- Initial concept skeleton: Dockerfile (multi-stage, binary from
  `ghcr.io/element-hq/matrix-authentication-service`), own
  Postgres instance, cont-init script for secrets/config generation
- Added a `postgres-backup` s6 service (periodic `pg_dump`, like the
  Synapse add-on, including a `finish` script — the Synapse original lacks it)
- Set the `backup_exclude` path correctly relative to the `/data` mount
  (`mas/postgresql/pg_wal`) — the Synapse original wrongly has
  `data/postgresql/pg_wal`, which never actually excludes `pg_wal`
- Still untested — no build, no container start performed
- `icon.png`/`logo.png`/`apparmor.txt` deliberately postponed
