# São Carlos selective-collection plan, 2024 to 2045

This application evaluates the municipal selective-collection plan of
São Carlos (SP, Brazil), a 20-year plan prepared in 2025 and 2026, ahead of
its implementation. It is the application presented in the article
*Modelling coexisting recovery systems in municipal solid waste management: a
configuration-based mass-flow framework* (Benites et al., submitted to
*Resources, Conservation and Recycling*), and it shows how the engine is used
as a library to build and run a scenario set.

The scenarios are parameterised from the plan's three public documents:
the diagnosis (P01), the prognosis (P03), and the goals, projects, actions,
and programmes (P04).

## Scenario set

| Scenario | Year | Description |
| --- | --- | --- |
| B0 | 2024 | The municipal system represented with the formal service only |
| B1 | 2024 | Calibrated coexistence baseline: autonomous waste pickers, the COOPERVIDA cooperative, and the municipal service |
| H1 | 2028 | Immediate horizon of the plan |
| H2 | 2030 | Short-term horizon |
| H3 | 2036 | Medium-term horizon |
| H4 | 2045 | Long-term horizon |

Each horizon sets the collection coverage, the adhesion of households to
selective collection, and the sorting-efficiency target of the plan, and is
run in three variants.

- **a, expansion only.** Selective collection expands as planned and the new
  materials recovery centre (CVMR) operates. The autonomous waste pickers
  keep their current channels.
- **b, inclusive integration.** Variant a together with the plan's inclusion
  measures: a purchase desk at the CVMR that buys the waste pickers' material
  at the cooperative reference prices, and payments for environmental
  services.
- **x, infrastructure lag.** Collection expands as planned, but the current
  sorting shed is not replaced, so the material beyond its capacity goes to
  disposal.

The sensitivity blocks cover the access order between waste pickers and the
formal system, the cooperative's economics and headcount, the sizing of its
service contract, the absorption of its output by the market, the number of
autonomous waste pickers, alternative routes to fair remuneration, and price
volatility (Monte Carlo, 500 draws within the documented price bands, with a
fixed random seed).

## Running

```
python applications/sao_carlos_plan/build_scenarios.py
```

The script builds every scenario from
`examples/sao_carlos_case1_municipal_msw.json`, runs the engine, and writes

- `results.json`, the engine outputs of every scenario (physical, economic,
  income, and attribution results, with the closure of each run) and of every
  sensitivity block;
- `scenarios/`, each scenario of the set as a scenario file.

The run is deterministic. `--mc N` sets the number of Monte Carlo draws (500
by default, 0 to skip the block). The parameters of every scenario, with their
provenance in the planning documents, are listed in the header and comments of
`build_scenarios.py`.

Any scenario file can be run on its own, and gives the same result as the
corresponding entry of `results.json`:

```
python examples/run_scenario.py applications/sao_carlos_plan/scenarios/H4b_2045.json
```

## Main findings

As reported in the article, recovery rises from 1.4% to 21.1% only once the
planned sorting centre operates. The purchase desk with
payments for environmental services raises the income of autonomous waste
pickers by 56%, and traced-origin accounting attributes up to
30.9 kt CO2e per year of avoided emissions without double counting.
