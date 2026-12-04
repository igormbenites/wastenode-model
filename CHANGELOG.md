# Changelog

All notable changes to this project are documented in this file. The format
follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the
project uses [semantic versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-12-04

First public release, accompanying the article submitted to *Resources,
Conservation and Recycling*. The engine is the one with which the reported
results were computed, and the same engine runs the web implementation at
<https://wastenode.onrender.com/#/>.

### Added

- Model engine covering acquisition (source capture, operational delivery, and
  commercial transfer), processing and capacity, traced-origin propagation,
  buyer channels and price realisation, economics and income formation,
  five-channel greenhouse-gas attribution with a parallel operational
  inventory, and mass-balance closure.
- Two-tier material registry with the completeness gate for materials added by
  the modeller.
- Traced-origin flow ledger, in which every computed flow is recorded with its
  stage, origin, and governing equation.
- Input validation of case files, with explicit consistency checks.
- São Carlos validation case (full municipal system and selective-collection
  subsystem) and the documented reference prices.
- Controlled verification case with 88 closed-form checks.
- Scenario-construction script that reproduces the scenario set reported in the
  article, including the Monte Carlo price-volatility block under a fixed seed.
- Automated test suite, run on Python 3.11 to 3.14 by continuous integration.
- *Complete Model Formulation* (`docs/`), the supplement of the article whose
  equation numbering the engine's code comments follow.

### Notes

- Compared with the code that produced the submitted results, the input
  validator no longer cross-checks the payment rule against `C_labour`. That
  check flagged the cooperative arrangements of the validation case and of the
  planning horizons, where members receive the residual surplus or a
  living-wage draw while the operation also carries a hired-labour cost. Both
  inputs are valid and each is accounted for once. Every numerical result is
  identical; only those advisory warnings are absent from `results.json`.
