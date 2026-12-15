# Changelog

All notable changes to this project are documented in this file. The format
follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the
project uses [semantic versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.0] - 2026-12-15

### Added

- Reference application to the São Carlos selective-collection plan in
  `applications/sao_carlos_plan/`, with its own README and each of the
  fourteen scenarios as a standalone scenario file that reproduces its entry
  in `results.json`.
- README for `examples/`.
- Continuous integration also runs the reference application.

### Changed

- README rewritten to present the model: what it represents, how
  configurations, acquisition routes, and the flow ledger work, how to
  describe a system, how the model is verified and validated, and the
  doctoral research it comes from.
- The scenario-construction script and `results.json` moved from
  `reproducibility/` to `applications/sao_carlos_plan/`. Every value in
  `results.json` is unchanged.
- Citation metadata now cite the software as WasteNODE, and the article
  reference is updated.
- Complete Model Formulation reissued without a title-page date.

### Removed

- Saved output of the controlled verification run
  (`reproducibility/controlled_results.json`), which
  `examples/verify_controlled_case.py` recomputes.

## [1.0.0] - 2026-12-04

First public release.

### Added

- Computation engine covering acquisition (source capture, operational
  delivery, and commercial transfer), processing and capacity, traced-origin
  propagation, buyer channels and price realisation, economics and income
  formation, five-channel greenhouse-gas attribution with a separate
  operational inventory, and mass-balance closure.
- Two-tier material registry, with a completeness gate for materials added by
  the modeller.
- Flow ledger, in which every computed flow is recorded with its stage,
  origin, and governing equation.
- Whole-scenario validation of input files, with explicit consistency checks.
- Command-line runner for scenario files.
- São Carlos validation cases (full municipal system and selective-collection
  subsystem) and documented reference prices for recyclable materials in
  Brazil.
- Controlled verification case with 88 closed-form checks.
- Automated test suite, run on Python 3.11 to 3.14 by continuous integration.
- Scenario-construction script for the São Carlos selective-collection plan
  (2024 to 2045), with the outputs of every scenario and sensitivity block.
- Complete Model Formulation (`docs/`).
