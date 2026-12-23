# Changelog

## [1.12.0](https://github.com/gigaverse-app/pytest-quint-connect/compare/v1.11.0...v1.12.0) (2026-12-23)


### Features

* **report:** list the contracts first and open each model's questions under it ([#103](https://github.com/gigaverse-app/pytest-quint-connect/issues/103)) ([ee2e2c1](https://github.com/gigaverse-app/pytest-quint-connect/commit/ee2e2c1450bc3a0b6effee424532140ff59c4480))

## [1.11.0](https://github.com/gigaverse-app/pytest-quint-connect/compare/v1.10.0...v1.11.0) (2026-12-23)


### Features

* **report:** bring back the header and draw the whole model in the comment ([#99](https://github.com/gigaverse-app/pytest-quint-connect/issues/99)) ([c5daaab](https://github.com/gigaverse-app/pytest-quint-connect/commit/c5daaab77f97461a4c19dc71ac977b2d228a6ff3))


### Bug fixes

* **report:** drop the outcome bars ([#100](https://github.com/gigaverse-app/pytest-quint-connect/issues/100)) ([d40fa36](https://github.com/gigaverse-app/pytest-quint-connect/commit/d40fa360bf91b9c88b94d7c5dc8b5a43b846ff5a))

## [1.10.0](https://github.com/gigaverse-app/pytest-quint-connect/compare/v1.9.0...v1.10.0) (2026-12-23)


### Features

* **questions:** accept sets and lists, and show models that circle ([#97](https://github.com/gigaverse-app/pytest-quint-connect/issues/97)) ([4abffc0](https://github.com/gigaverse-app/pytest-quint-connect/commit/4abffc0444f1732d87b1971f81356c29eca87051))

## [1.9.0](https://github.com/gigaverse-app/pytest-quint-connect/compare/v1.8.0...v1.9.0) (2026-12-23)


### Features

* **report:** show the model before the counts ([#94](https://github.com/gigaverse-app/pytest-quint-connect/issues/94)) ([97b525d](https://github.com/gigaverse-app/pytest-quint-connect/commit/97b525dac900667b1a2675f13bc5b72317c81846))

## [1.8.0](https://github.com/gigaverse-app/pytest-quint-connect/compare/v1.7.2...v1.8.0) (2026-12-23)


### Features

* **review:** ask a model plain questions and keep the answers ([#93](https://github.com/gigaverse-app/pytest-quint-connect/issues/93)) ([8520501](https://github.com/gigaverse-app/pytest-quint-connect/commit/8520501bf7c4857d6f101b2def941e4c210803de))

## [1.7.2](https://github.com/gigaverse-app/pytest-quint-connect/compare/v1.7.1...v1.7.2) (2026-12-23)


### Bug fixes

* **report:** stop receipt text from mentioning people and linking ([#91](https://github.com/gigaverse-app/pytest-quint-connect/issues/91)) ([452ea60](https://github.com/gigaverse-app/pytest-quint-connect/commit/452ea60a39cf4b8709cb09c3279d79e1f6ec64a9))

## [1.7.1](https://github.com/gigaverse-app/pytest-quint-connect/compare/v1.7.0...v1.7.1) (2026-12-22)


### Bug fixes

* **report:** make the pull request header agree with the failures it fixed ([#88](https://github.com/gigaverse-app/pytest-quint-connect/issues/88)) ([ccc057c](https://github.com/gigaverse-app/pytest-quint-connect/commit/ccc057c23b001218baff427f27a77f7a96e7ef7e))

## [1.7.0](https://github.com/gigaverse-app/pytest-quint-connect/compare/v1.6.0...v1.7.0) (2026-12-22)


### Features

* explain invariants, name untried steps in place and report driver failures as themselves ([#85](https://github.com/gigaverse-app/pytest-quint-connect/issues/85)) ([1cc0924](https://github.com/gigaverse-app/pytest-quint-connect/commit/1cc092472a8111c5fe7771a25d028dedaf3e72d0))

## [1.6.0](https://github.com/gigaverse-app/pytest-quint-connect/compare/v1.5.0...v1.6.0) (2026-12-22)


### Features

* bundle Quint 0.35.0 and keep a model's own invariants checked ([#77](https://github.com/gigaverse-app/pytest-quint-connect/issues/77)) ([2b1a8d0](https://github.com/gigaverse-app/pytest-quint-connect/commit/2b1a8d00ba7d7620ffdced34090bf7a2045026a3))
* **cli:** merge the receipts of a run split across CI jobs ([#81](https://github.com/gigaverse-app/pytest-quint-connect/issues/81)) ([5a0546b](https://github.com/gigaverse-app/pytest-quint-connect/commit/5a0546bf2ff42622a31f4200f3683f61ab7a5901))
* **codegen:** generate typed drivers for specs split into modules ([#78](https://github.com/gigaverse-app/pytest-quint-connect/issues/78)) ([f7106a4](https://github.com/gigaverse-app/pytest-quint-connect/commit/f7106a4a19537ea0632a312bab20ccc5ac722ee5))
* group failures by symptom and record exceptions as their own finding ([#82](https://github.com/gigaverse-app/pytest-quint-connect/issues/82)) ([0884180](https://github.com/gigaverse-app/pytest-quint-connect/commit/0884180fdde15c3bb0e324a433e358ad5d9c8eb1))
* isolate every history, with a ready-made Django rollback ([#79](https://github.com/gigaverse-app/pytest-quint-connect/issues/79)) ([8e02023](https://github.com/gigaverse-app/pytest-quint-connect/commit/8e0202331316bc4014f34e565b9fb15bc188386c))
* **report:** show reviewers what each model claims, in words they can check ([#54](https://github.com/gigaverse-app/pytest-quint-connect/issues/54)) ([99f4079](https://github.com/gigaverse-app/pytest-quint-connect/commit/99f40794131ca624d99edbce2ea7c7158756f8ea))


### Bug fixes

* **cache:** never skip a contract whose product code changed ([#80](https://github.com/gigaverse-app/pytest-quint-connect/issues/80)) ([e92f48d](https://github.com/gigaverse-app/pytest-quint-connect/commit/e92f48dd8b4b026e54d25617baa2cff39e9b8ed9))

## [1.5.0](https://github.com/gigaverse-app/pytest-quint-connect/compare/v1.4.1...v1.5.0) (2026-12-22)


### Features

* add init blueprints and doctor pre-flight auditor ([#68](https://github.com/gigaverse-app/pytest-quint-connect/issues/68)) ([26a34c2](https://github.com/gigaverse-app/pytest-quint-connect/commit/26a34c258e416aa426c2aeb0916728f4d4e7c3ee))
* add trace caching, xdist parallelism, fast mutant mode, and provable skipping ([#67](https://github.com/gigaverse-app/pytest-quint-connect/issues/67)) ([9195cad](https://github.com/gigaverse-app/pytest-quint-connect/commit/9195cadc4bf106d62a5e390c04c6f945c1d19ac0))
* **skills:** add Quint contract review and domain interview skills ([#66](https://github.com/gigaverse-app/pytest-quint-connect/issues/66)) ([1070967](https://github.com/gigaverse-app/pytest-quint-connect/commit/1070967e563bd69cd233dbf923125cb42e3491eb))


### Bug fixes

* agent setup round 5, from a fifth adoption trial ([#60](https://github.com/gigaverse-app/pytest-quint-connect/issues/60)) ([35bf03d](https://github.com/gigaverse-app/pytest-quint-connect/commit/35bf03d99d03955f2f21bf6469aeffb685f39b3a))


### Performance

* **ci:** drop pytest 8 job and speed up matrix, caching, and tests ([#71](https://github.com/gigaverse-app/pytest-quint-connect/issues/71)) ([9573f01](https://github.com/gigaverse-app/pytest-quint-connect/commit/9573f01d7e8cd9a79577935527f2b840ae0de9e1))
* **ci:** parallelize pytest with xdist and cache bundled Quint ([#70](https://github.com/gigaverse-app/pytest-quint-connect/issues/70)) ([3a2a1fa](https://github.com/gigaverse-app/pytest-quint-connect/commit/3a2a1fafc33da48df3881e36fd29e99ffc21b25b))
* fix quadratic error tracebacks, parallelize Quint generation, cache IR, and add cache action ([#72](https://github.com/gigaverse-app/pytest-quint-connect/issues/72)) ([47f2769](https://github.com/gigaverse-app/pytest-quint-connect/commit/47f27699088ee4cf73b07782082f7a62a9f3c7c4))

## [1.4.1](https://github.com/gigaverse-app/pytest-quint-connect/compare/v1.4.0...v1.4.1) (2026-11-09)


### Bug fixes

* **release:** keep release PRs version-only so they reuse main's test receipts ([#56](https://github.com/gigaverse-app/pytest-quint-connect/issues/56)) ([1b5145f](https://github.com/gigaverse-app/pytest-quint-connect/commit/1b5145f319535ee29399df296c469c83e8f6fecc))

## [1.4.0](https://github.com/gigaverse-app/pytest-quint-connect/compare/v1.3.0...v1.4.0) (2026-11-09)


### Features

* agent setup round 4, from a fourth adoption trial ([#51](https://github.com/gigaverse-app/pytest-quint-connect/issues/51)) ([0c0a9a2](https://github.com/gigaverse-app/pytest-quint-connect/commit/0c0a9a224d8580bce9a7e6cd04ebfdc83ba3e523))

## [1.3.0](https://github.com/gigaverse-app/pytest-quint-connect/compare/v1.2.1...v1.3.0) (2026-11-09)


### Features

* **report:** lead with an alert and the command to run, fold repeated failures, name fixed histories ([#43](https://github.com/gigaverse-app/pytest-quint-connect/issues/43)) ([002b556](https://github.com/gigaverse-app/pytest-quint-connect/commit/002b556ce1a65f106858302936fdb1735b4792ca))
* **report:** one header of key numbers, each with what it counts ([#45](https://github.com/gigaverse-app/pytest-quint-connect/issues/45)) ([367f083](https://github.com/gigaverse-app/pytest-quint-connect/commit/367f08331909dbfb99defcd077e522f0d5bb2946))
* **report:** put the action first in the sticky and fold every detail beneath it ([#47](https://github.com/gigaverse-app/pytest-quint-connect/issues/47)) ([c6b92ab](https://github.com/gigaverse-app/pytest-quint-connect/commit/c6b92ab509629d11d18dd5105ec83bd136f2b35e))


### Bug fixes

* agent setup round 3, from a third adoption trial ([#49](https://github.com/gigaverse-app/pytest-quint-connect/issues/49)) ([348c2bb](https://github.com/gigaverse-app/pytest-quint-connect/commit/348c2bb0e61f222f279c1c76e5c5e942d50e8d8a))
* **ci:** grant the Publish workflow every permission ci.yml's jobs ask for ([#42](https://github.com/gigaverse-app/pytest-quint-connect/issues/42)) ([ed65438](https://github.com/gigaverse-app/pytest-quint-connect/commit/ed65438661850efeef94344dd0cf5772d8d8802e))
* **report:** judge a README block from another release by its evidence ([#48](https://github.com/gigaverse-app/pytest-quint-connect/issues/48)) ([bf8146e](https://github.com/gigaverse-app/pytest-quint-connect/commit/bf8146e9fe77062f2fd28d11ad711d575a488eb1))

## [1.2.1](https://github.com/gigaverse-app/pytest-quint-connect/compare/v1.2.0...v1.2.1) (2026-11-08)


### Bug fixes

* **ci:** mark PR runs so the push after a merge can reuse their receipts ([#37](https://github.com/gigaverse-app/pytest-quint-connect/issues/37)) ([54776b7](https://github.com/gigaverse-app/pytest-quint-connect/commit/54776b778ed3ba3b7a6192e4f6bb82763c4f55e5))
* **release:** grant Publish the permissions the CI workflow requests ([#40](https://github.com/gigaverse-app/pytest-quint-connect/issues/40)) ([d9ec685](https://github.com/gigaverse-app/pytest-quint-connect/commit/d9ec685c07ff409d3234db84c081c136810dbb48))
* **report:** show what each witness step changes, in an open block ([#39](https://github.com/gigaverse-app/pytest-quint-connect/issues/39)) ([53e7785](https://github.com/gigaverse-app/pytest-quint-connect/commit/53e7785b8866041bcd13ee7cb8d6b5b7d1eae881))

## [1.2.0](https://github.com/gigaverse-app/pytest-quint-connect/compare/v1.1.0...v1.2.0) (2026-11-08)

Tagged but never published to PyPI: its Publish run failed at startup. 1.2.1 contains these changes; install it or later.


### Features

* **report:** call them mutants, explained as planted fake bugs that prove the tests are meaningful ([#29](https://github.com/gigaverse-app/pytest-quint-connect/issues/29)) ([a3fa9bb](https://github.com/gigaverse-app/pytest-quint-connect/commit/a3fa9bbe48e1f42a48a278aa67147f53f3708337))
* **report:** real contracts only, full-width tables, collapse green details ([#32](https://github.com/gigaverse-app/pytest-quint-connect/issues/32)) ([3c80ec9](https://github.com/gigaverse-app/pytest-quint-connect/commit/3c80ec941dd8a5f137e768a00200f901a3977092))


### Performance

* **ci:** keep report code and the example conftest out of every test's selection ([#33](https://github.com/gigaverse-app/pytest-quint-connect/issues/33)) ([f10106b](https://github.com/gigaverse-app/pytest-quint-connect/commit/f10106bf6e3b15c9b834dd57133c84c56c986be6))

## [1.1.0](https://github.com/gigaverse-app/pytest-quint-connect/compare/v1.0.0...v1.1.0) (2026-11-08)


### Features

* one-prompt agent setup, and fixes from a real adoption trial ([#27](https://github.com/gigaverse-app/pytest-quint-connect/issues/27)) ([08935f2](https://github.com/gigaverse-app/pytest-quint-connect/commit/08935f217f747718ace3f961868d329c5d0262a6))
* **report:** show what each contract claims ([#30](https://github.com/gigaverse-app/pytest-quint-connect/issues/30)) ([98621aa](https://github.com/gigaverse-app/pytest-quint-connect/commit/98621aaced6788486cb7d1fe7028834d1bb22642))

## [1.0.0](https://github.com/gigaverse-app/pytest-quint-connect/compare/v0.3.0...v1.0.0) (2026-11-08)


### Features

* **brand:** Quinty the starfish, with banners that match the outcome ([#26](https://github.com/gigaverse-app/pytest-quint-connect/issues/26)) ([1247277](https://github.com/gigaverse-app/pytest-quint-connect/commit/12472776c51b383af3e8d1b8381443efcbbfbe4d))
* **report:** full-width sticky with a banner and a tally of disagreements across pushes ([#23](https://github.com/gigaverse-app/pytest-quint-connect/issues/23)) ([38224ba](https://github.com/gigaverse-app/pytest-quint-connect/commit/38224ba23f870f92ab59408ebdb54e56e07bd3cd))
* **report:** lead with bugs a contract found and describe its planted bugs ([#24](https://github.com/gigaverse-app/pytest-quint-connect/issues/24)) ([92469ce](https://github.com/gigaverse-app/pytest-quint-connect/commit/92469ce972218377108f707975e794e370781130))


### Bug fixes

* **report:** four-column contract table that fits a comment at any width ([#25](https://github.com/gigaverse-app/pytest-quint-connect/issues/25)) ([af6d63e](https://github.com/gigaverse-app/pytest-quint-connect/commit/af6d63e5f223ea9924705f08d3364f592c96d541))


### Chores

* release 1.0.0 ([#21](https://github.com/gigaverse-app/pytest-quint-connect/issues/21)) ([3959fca](https://github.com/gigaverse-app/pytest-quint-connect/commit/3959fca7d655ff908a43aa133cc1e4528fa99561))

## [0.3.0](https://github.com/gigaverse-app/pytest-quint-connect/compare/v0.2.0...v0.3.0) (2026-11-08)


### Features

* **report:** sticky PR comment and README block for Quint contract runs ([#14](https://github.com/gigaverse-app/pytest-quint-connect/issues/14)) ([6dd9780](https://github.com/gigaverse-app/pytest-quint-connect/commit/6dd9780f2274877bbaa1adfe130f8592c4f3ecbb))


### Bug fixes

* **codegen:** report Quint's diagnostic and keep the log when a model does not compile ([#19](https://github.com/gigaverse-app/pytest-quint-connect/issues/19)) ([63c53f0](https://github.com/gigaverse-app/pytest-quint-connect/commit/63c53f0ccf89d0ec19761f781d88d287d2d446c4))

## [0.2.0](https://github.com/gigaverse-app/pytest-quint-connect/compare/v0.1.0...v0.2.0) (2026-11-08)


### Features

* **codegen:** give camelCase actions and parameters snake_case Python names ([#9](https://github.com/gigaverse-app/pytest-quint-connect/issues/9)) ([2daa87b](https://github.com/gigaverse-app/pytest-quint-connect/commit/2daa87b17bbe78e1d40fcb36aa9b0368cccc47fe))


### Bug fixes

* **replay:** name the trace, state and action when a driver raises ([#8](https://github.com/gigaverse-app/pytest-quint-connect/issues/8)) ([8a0017d](https://github.com/gigaverse-app/pytest-quint-connect/commit/8a0017dc2759a1fff5d18dc72d06c2cd6297ef1c))

## 0.1.0 (2026-11-08)


### Features

* **codegen:** generate typed driver bases from the Quint model ([#2](https://github.com/gigaverse-app/pytest-quint-connect/issues/2)) ([156a334](https://github.com/gigaverse-app/pytest-quint-connect/commit/156a334c8c9996f6f0acb6bc806788b9de6162d0))
* replay Quint-generated histories against Python implementations under pytest ([7db6585](https://github.com/gigaverse-app/pytest-quint-connect/commit/7db65854a1f0ae4c5c4ad5503297d624cf2d3163))


### Bug fixes

* **replay:** accept unbranched steps in the mbt cross-check, found by dogfooding ([#3](https://github.com/gigaverse-app/pytest-quint-connect/issues/3)) ([4892ec6](https://github.com/gigaverse-app/pytest-quint-connect/commit/4892ec6ac39ae44fcc8f15c5812c50f5338e1565))

## Changelog
