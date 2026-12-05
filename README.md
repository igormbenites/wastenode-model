# WasteNODE

**Waste Network for Optimization, Decision-making, and Equity**

A configuration-based, mass-conserving model of municipal solid waste systems
in which formal and informal recovery coexist.

[![tests](https://github.com/igormbenites/wastenode-model/actions/workflows/tests.yml/badge.svg)](https://github.com/igormbenites/wastenode-model/actions/workflows/tests.yml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)

Across much of the world, municipal recycling relies on formal services,
waste-picker organisations, autonomous collectors, and intermediary markets
operating on the same urban waste stream. The quantitative tools used to size
facilities, project finances, and assess climate benefits usually model the
formal service in isolation. This distorts the mass balance, misattributes
environmental benefits, and hides the economic arrangements that sustain
recovery and the livelihoods that depend on it.

WasteNODE represents these coexisting systems within a single account. Every
recovery arrangement, from an autonomous waste picker to a mechanised sorting
facility, is a configuration defined by independent physical, organisational,
labour, and market attributes. Competition for material before formal
collection, formal delivery, commercial trade between actors, market sales,
and worker income rules are resolved inside one flow network. Technical,
economic, social, and environmental outcomes, including origin-traced
greenhouse-gas accounting, all derive from one verified, mass-conserving
ledger.

This repository contains the WasteNODE computation engine, an open-source
Python library, together with its verification suite, its validation cases,
and a reference application to the selective-collection plan of São Carlos,
Brazil. The engine is case-agnostic. A municipal system enters as an input
file, so the model applies to any city where formal and informal circuits
share the same waste stream. An interactive web implementation, in which a
system is built on a visual canvas and simulated with this engine, is
available at **[wastenode.onrender.com](https://wastenode.onrender.com/#/)**.

## How the model works

### Configurations

Each recovery arrangement is a configuration described by seven attributes.
The attributes act as selector keys, so each choice activates the equations
that apply to that arrangement. Because sorting capability is kept separate
from ownership and payment rules, the same infrastructure can be evaluated
under contrasting governance and wage structures.

| Attribute | Options |
| --- | --- |
| Organisation form | autonomous worker, informal collective, formal cooperative, formal association, public or private enterprise |
| Facility type | public space without a fixed facility, receiving yard, shed, industrial plant |
| Capability level | no processing, manual sorting, semi-mechanised, fully mechanised |
| Acquisition mode | source capture, operational delivery, commercial transfer, and their combinations |
| Payment rule | direct sale, equal share, weighted share, salary, mixed |
| Labour arrangement | informal, cooperative, contracted, formal wage, mixed |
| Buyer access | industry, middlemen, scrap yards, municipal buyers, other |

### Acquisition, processing, and markets

Material reaches a configuration by three routes. Source capture intercepts
material before formal collection, with access tiers that resolve the
competition between collectors. Operational delivery receives material from
the formal collection system. Commercial transfer buys material from another
configuration. Each configuration then recovers material within its capacity,
routes rejects to disposal, and sells to its buyer channels at the prices it
can realise, with optional fair-price floors.

### One ledger, four outcome layers

Every mass flow the engine computes is appended to a flow ledger, together
with its accounting stage, source, actor, material, destination, price, traced
origin, and the equation that produced it. All results are read from this
ledger.

- **Physical balance and traceability.** Generated, captured, delivered,
  recovered, sold, rejected, disposed, and lost mass, by material and by
  configuration, with the origin of every recovered tonne carried through
  sorting and trade.
- **Economics and markets.** Revenue from material sales, municipal service
  contracts, payments for environmental services, and other income, against
  operating costs, giving the net result of each configuration.
- **Social outcomes.** Headcounts and monthly incomes by role and labour
  status, compared with the minimum wage, under the payment rule of each
  configuration.
- **Environment.** Greenhouse-gas mitigation attributed in five channels on
  recovered mass that is sold, kept separate from the operational footprint
  of the system itself (fuel and energy).

Mass-balance closure is an output of every run. The closure check reads the
same ledger rows and verifies that every generated tonne reached exactly one
terminal state.

### What it can be used for

- Evaluating infrastructure investment and social-inclusion policy together.
- Testing fair-price floors for recovered materials against worker income.
- Sizing payments for environmental services from the avoided emissions
  attributed to each actor.
- Comparing the financial viability of recovery arrangements, and the service
  contracts they need.
- Comparing baseline, planned, and stress scenarios on the same mass basis.
  Runs are fast and deterministic, so scenario sets, sensitivity analyses, and
  Monte Carlo price uncertainty can be scripted around the engine.

## Installation

WasteNODE requires Python 3.11 or later.

```
git clone https://github.com/igormbenites/wastenode-model.git
cd wastenode-model
pip install -r requirements.txt
```

To use the engine as a library in another project, install the package with
`pip install .` from the repository root.

## Quick start

Run a scenario file from the command line:

```
python examples/run_scenario.py examples/sao_carlos_case1_municipal_msw.json
```

The runner prints the physical summary, the collected and sold mass of each
actor, the economics, the income of each role, and the mass-balance closure.

Run the same scenario from Python:

```python
import json

from examples.run_scenario import build_payload
from engine.orchestrator import run_simulation

with open("examples/sao_carlos_case1_municipal_msw.json", encoding="utf-8") as fh:
    scenario = json.load(fh)

sources, configs, global_params = build_payload(scenario)
result = run_simulation(sources, configs, global_params)

result["summaries"]["closure"]["is_balanced"]   # True
result["physical"]                              # the flow ledger, one record per flow
```

`result["summaries"]` holds the physical, economic, social, environmental,
and closure results. Each ledger record names the equation that produced it
(for example `Eq7.1`).

## Describing a system

A scenario file is a plain JSON document with a name, a description, the
global parameters (the reference minimum wage and any fair-price floors), and
a network of nodes and edges.

- **Source nodes** define generation (population and per-capita rate, or a
  fixed tonnage), composition, contamination, collection coverage, and
  collection efficiency.
- **Configuration nodes** define a recovery arrangement through its seven
  attributes, together with its capacity, workforce and roles, selectivity,
  recovery rates, costs, contracts, and the share of each material it sells to
  each buyer and at what price.
- **Buyer nodes** define the buyers in the market and their class.
- **Disposal nodes** define where formally collected waste and rejected or
  unsold material end up, such as a sanitary landfill or composting.

Edges connect sources, configurations, buyers, and disposal sites along the
paths that material can follow. Every parameter is defined and bounded in
`engine/schema.py`, and the model checks the whole document before computing,
so an incomplete or inconsistent case fails with a clear message. The
São Carlos case files in `examples/` are complete, documented examples to
start from. [`examples/README.md`](examples/README.md) describes each file.

## Verification and validation

- **Automated tests.** The test suite exercises each stage of the formulation
  and is labelled with the equations it covers.

  ```
  python -m pytest -q
  ```

- **Controlled verification case.** A synthetic system that activates every
  mechanism of the engine, in which 88 outputs are compared with values
  derived by hand from the equations.

  ```
  python examples/verify_controlled_case.py
  ```

- **Empirical validation.** The São Carlos cases reproduce the flows observed
  in 2024. The selective-collection cooperative sells 328.5 t of the 1,064.8 t
  it collects, and in the full municipal system the autonomous waste pickers
  sell 673.0 t alongside it, with the system in exact mass balance.

## Reference application

[`applications/sao_carlos_plan/`](applications/sao_carlos_plan/) applies the
model to the 20-year selective-collection plan of São Carlos, Brazil, from
the 2024 baseline to the 2045 horizon. It is the application presented in the
article cited below, and it shows how the engine is scripted for scenario
sets, sensitivity analysis, and Monte Carlo price uncertainty. Every scenario
of the set is also provided as a scenario file that runs on its own.

```
python applications/sao_carlos_plan/build_scenarios.py
```

## Documentation

[`docs/Complete_Model_Formulation.pdf`](docs/Complete_Model_Formulation.pdf)
states the whole model. It gives the sets and accounting states, the
parameter registry, the acquisition, processing, economics, social,
environment, and closure equations, the emission-factor tables, and the
mapping from each symbol to its implementation. Comments throughout the engine carry equation
tags such as `Eq 8.5` or `Chapter 11`, which follow the numbering of that
document.

## Repository structure

```
wastenode-model/
├── engine/                 The WasteNODE engine (Python package)
│   ├── schema.py               Inputs: sources, configurations, parameters
│   ├── registry.py             Material registry and emission factors
│   ├── acquisition.py          Source capture, delivery, commercial transfer
│   ├── processing.py           Recovery, capacity, traced origin, markets
│   ├── economics.py            Revenue, costs, contracts, income formation
│   ├── social.py               Headcounts and incomes by role
│   ├── environment.py          Greenhouse-gas attribution and footprint
│   ├── ledger.py               Flow ledger
│   ├── closure.py              Mass-balance closure
│   ├── validators.py           Whole-scenario consistency checks
│   ├── orchestrator.py         Entry point (run_simulation)
│   └── math_utils.py           Numerical helpers and tolerances
├── examples/               Case files, reference prices, runner, verification
├── applications/
│   └── sao_carlos_plan/        Reference application (scenario set and results)
├── docs/                   Complete Model Formulation
└── tests/                  Automated test suite
```

## Citing WasteNODE

If you use WasteNODE, please cite the article that presents the model and the
software release. The software metadata are in [`CITATION.cff`](CITATION.cff),
which GitHub also exports to APA and BibTeX through *Cite this repository*.

> Benites, I.M., Goulart Coelho, L.M., Rodrigues Costa de Castro, A.M.,
> Corrêa, N.A., Schalch, V. Modelling coexisting recovery systems in
> municipal solid waste management: a configuration-based mass-flow
> framework. Submitted to *Resources, Conservation and Recycling*.

## Background

WasteNODE was developed in the doctoral research of Igor Matheus Benites at
the São Carlos School of Engineering, University of São Paulo (EESC-USP),
for the degree of Doctor of Science in Hydraulic Engineering and Sanitation.
The research was supervised by Prof. Nivaldo Aparecido Corrêa and
co-supervised by Prof. Valdir Schalch, and included a research stay at the
Technical University of Denmark (DTU) under the supervision of Prof. Lineker
Max Goulart Coelho. The thesis, *Mathematical modelling and policy tools for
socially inclusive solid waste management: the WasteNODE framework* (2026),
places the model alongside a critical review of how waste-management models
treat the social dimension, empirical analyses of Brazilian material recovery
facilities, and a tool for estimating charges for waste-management services.

## Contributing

Questions, bug reports, and applications to other municipalities are welcome
through the issue tracker. [`CONTRIBUTING.md`](CONTRIBUTING.md) describes how
to propose a change. Contact: Igor Matheus Benites (imbenites@usp.br).

## Acknowledgements

This work was financed in part by the Coordenação de Aperfeiçoamento de
Pessoal de Nível Superior, Brasil (CAPES), Finance Code 001.

## License

WasteNODE is released under the [Apache License 2.0](LICENSE).
