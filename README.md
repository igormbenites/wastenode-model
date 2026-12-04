# WasteNODE model

**A configuration-based, mass-conserving framework for modelling coexisting
recovery systems in municipal solid waste management**

[![tests](https://github.com/igormbenites/wastenode-model/actions/workflows/tests.yml/badge.svg)](https://github.com/igormbenites/wastenode-model/actions/workflows/tests.yml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)

Municipal solid waste systems in many cities operate through the coexistence
of municipal and contracted services, waste-picker organisations, autonomous
collectors, and intermediary markets. Planning models usually represent only
the service operated by the municipality and its contractors. They overstate
the formal stream, misattribute environmental outcomes, and leave waste-picker
income out of the analysis.

WasteNODE (Waste Network for Optimization, Decision-making, and Equity)
represents each recovery arrangement, from the autonomous waste picker to the
formal enterprise, as a configuration defined by its attributes. Material
enters a configuration by source capture, operational delivery, or commercial
transfer. Acquisition, processing, trade, markets, income, environmental
attribution, and mass-balance closure are then resolved from one shared
material-flow ledger, so technical, economic, social, and environmental
outcomes are computed together and every flow can be traced to its origin.

This repository is the reference implementation of the framework presented in
the article *Modelling coexisting recovery systems in municipal solid waste
management: a configuration-based mass-flow framework* (Benites, Goulart
Coelho, Rodrigues Costa de Castro, Corrêa, and Schalch), submitted to
*Resources, Conservation and Recycling*. It contains the model engine, the
São Carlos validation case, the scripts that reproduce every number reported
in the article, and the complete model formulation.

The framework can also be used without installing anything through its web
implementation at **[wastenode.onrender.com](https://wastenode.onrender.com/#/)**,
where a system can be assembled on a visual canvas and simulated with the same
engine. The first visit after a period of inactivity can take up to a minute
while the service starts.

## What the engine computes

For a municipal system described as a set of source streams and recovery
configurations, a single run returns

- the physical balance of the system: generated, captured, recovered, sold,
  rejected, disposed, and lost mass, by material and by configuration;
- the traced origin of every recovered tonne through sorting and trade;
- revenue, costs, contracts, and net result of each configuration;
- headcounts and monthly incomes by role, under the payment rule of each
  configuration;
- greenhouse-gas attribution in five channels, credited on recovered mass that
  is sold, with a parallel operational inventory;
- the mass-balance closure residual, which every scenario must close to
  machine precision.

## Requirements and installation

Python 3.11 or later. To run the examples and the tests from a clone:

```
git clone https://github.com/igormbenites/wastenode-model.git
cd wastenode-model
pip install -r requirements.txt
```

`requirements.txt` pins the versions with which the reported results were
produced. To use the engine as a library in another project, install the
package itself:

```
pip install .
```

which exposes the entry point directly:

```python
from engine.schema import Source, Configuration, GlobalMarketParams
from engine.orchestrator import run_simulation

result = run_simulation(sources, configs, global_params)
```

`sources`, `configs`, and `global_params` are the objects defined in
`engine/schema.py`. `examples/run_scenario.py` shows how a JSON case file is
read into them (`build_payload`) and can be used as a template for a new
application.

## Quick start

Run the commands from the repository root.

Run the test suite:

```
python -m pytest -q
```

Reproduce the São Carlos baseline (Case 1):

```
python examples/run_scenario.py examples/sao_carlos_case1_municipal_msw.json
```

This prints the physical summary, the collected and sold mass of each actor,
the economics, and the mass-balance residual. The autonomous waste pickers
reproduce 673.0 t sold and the COOPERVIDA cooperative reproduces 323.4 t sold,
with the system in exact balance. The selective-collection subsystem (Case 2)
runs the same way with `examples/sao_carlos_case2_selective_collection.json`.

Run the controlled verification case (88 closed-form checks):

```
python examples/verify_controlled_case.py
```

## Reproducing the article

```
python reproducibility/build_scenarios.py
```

This regenerates `reproducibility/results.json`, the record of the engine
outputs for every scenario in the article. The set comprises the 2024
formal-only representation (B0), the calibrated coexistence baseline (B1), the
four horizons of the São Carlos selective-collection plan from 2028 to 2045
(H1 to H4, each with and without the plan's inclusion measures), and the
access-order, headcount, price-volatility, and market-absorption sensitivity
blocks. The script's header lists every scenario and its parameters. Each
entry holds the physical, economic, income, and attribution results of one
run. Every value
reported in the article and its Supplementary Material corresponds to an entry
in this file, so any number in the paper can be checked against a fresh run.

The Monte Carlo price-volatility block uses a fixed random seed, so the run is
deterministic. A faster run with fewer draws is available with `--mc N`; the
reported results use the default of 500 draws. The full run takes under a
minute on a laptop.

## Repository layout

```
wastenode-model/
├── engine/             The model engine
│   ├── schema.py           Configuration, source, and parameter definitions
│   ├── registry.py         Two-tier material registry (factors and properties)
│   ├── acquisition.py      Source capture, delivery, and commercial transfer
│   ├── processing.py       Recovery, capacity, traced origin, and markets
│   ├── economics.py        Revenue, costs, trade, and income formation
│   ├── environment.py      Five-channel GHG attribution and operational inventory
│   ├── social.py           Role-resolved headcounts and incomes
│   ├── ledger.py           Traced-origin flow ledger
│   ├── closure.py          Mass-balance closure
│   ├── orchestrator.py     End-to-end entry point (run_simulation)
│   ├── validators.py       Input consistency checks
│   └── math_utils.py       Shared numerical helpers and tolerances
├── examples/           Validation case files and a command-line runner
│   ├── sao_carlos_case1_municipal_msw.json          Full municipal baseline
│   ├── sao_carlos_case2_selective_collection.json   Selective-collection subsystem
│   ├── controlled_verification_case.json            Closed-form verification case
│   ├── recycling_prices_brazil.json / .csv          Documented reference prices
│   ├── run_scenario.py                              Generic scenario runner
│   └── verify_controlled_case.py                    Closed-form verification
├── reproducibility/    Scenario-construction script and its outputs
│   ├── build_scenarios.py      Builds the reported scenario set
│   ├── results.json            Engine outputs for every scenario
│   └── controlled_results.json Saved outputs of the verification case
├── docs/
│   └── Complete_Model_Formulation.pdf   Equations, parameter registry, symbol map
└── tests/              Automated test suite
```

## Model formulation and equation references

`docs/Complete_Model_Formulation.pdf` is the supplement of the article that
states the whole formulation: the sets and accounting states, the parameter
registry, the acquisition, processing, economics, social, environment, and
closure equations, the emission-factor tables, and the mapping from each symbol
to its implementation.

Inline comments throughout the engine carry tags such as `Eq 8.5` or
`Chapter 11`, which follow the numbering of that document. Every computed flow
is written to the ledger together with the equation that produced it, so a
result can always be traced back to its formulation step.

## Data and validation

- The São Carlos case files are parameterised from the public planning
  documents of the São Carlos selective-collection plan. The parameters are
  documented at source in the case files and in the article's Supplementary
  Material, and those that could not be observed directly are marked there as
  completion assumptions.
- The reference prices are documented national and São Paulo State values.
  Replace them with local quotes before drawing economic conclusions for a
  specific municipality.
- `reproducibility/results.json` is the machine-readable record of the
  reported results. This repository releases the model and the scenario
  computation; the plotting code that renders the article's figures from those
  values is outside the scope of the engine release.

## Citation

If you use this model, please cite the article and the software release.
`CITATION.cff` holds the metadata, and GitHub offers it in APA and BibTeX
through *Cite this repository*.

> Benites, I.M., Goulart Coelho, L.M., Rodrigues Costa de Castro, A.M.,
> Corrêa, N.A., Schalch, V. Modelling coexisting recovery systems in municipal
> solid waste management: a configuration-based mass-flow framework. Submitted
> to *Resources, Conservation and Recycling*.

## Contact and contributions

Questions, bug reports, and applications to other municipalities are welcome
through the issue tracker. See `CONTRIBUTING.md` before proposing a change to
the formulation. Corresponding author: Igor Matheus Benites, University of
São Paulo (imbenites@usp.br).

## Acknowledgements

This study was financed in part by the Coordenação de Aperfeiçoamento de
Pessoal de Nível Superior, Brasil (CAPES), Finance Code 001.

## License

Released under the Apache License 2.0. See `LICENSE`.
