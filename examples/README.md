# Examples

Case files, reference data, and command-line tools. Run every command from the
repository root.

## Case files

| File | Content |
| --- | --- |
| `sao_carlos_case1_municipal_msw.json` | The household waste system of São Carlos, Brazil, as observed in 2024. Municipal collection, an estimated 150 autonomous waste pickers, and the COOPERVIDA selective-collection cooperative operate on the same waste stream. The pickers sell 673.0 t a year and the system closes in exact balance. |
| `sao_carlos_case2_selective_collection.json` | The cooperative's selective-collection stream on its own, in delivery mode. It reproduces the 328.5 t sold of the 1,064.8 t collected in 2024. |
| `controlled_verification_case.json` | A synthetic system with round numbers and four configurations that together activate every mechanism of the engine. Each of its 88 checked outputs has a closed-form value. |

The São Carlos cases are parameterised from the public diagnosis of the
municipal selective-collection plan (P01, VITA Engenharia, 2025) and from
national sector data. Each file documents its sources and calibration in its
`description` field. A new case can start from a copy of one of these files.

## Reference data

`recycling_prices_brazil.json` (with a `.csv` copy) compiles reference prices
for 25 recyclable materials in Brazil, in R$/kg, with minimum and maximum
values, year, coverage, and source. The values combine the national
*Anuário da Reciclagem 2024* (2023 data), the CEMPRE recyclables price index,
and municipal references from São Paulo (2023 and 2024), and the file records
their methodological limits. Prices of recyclables follow exchange rates and
commodity markets, so local and current quotes should be used for a municipal
study.

## Tools

`run_scenario.py` runs any scenario file and prints the physical summary, the
mass collected and sold by each actor, the economics, the income of each
role, and the mass-balance closure.

```
python examples/run_scenario.py examples/sao_carlos_case1_municipal_msw.json
```

Its `build_payload` function converts a scenario file into the engine's input
objects and can be imported by other scripts.

`verify_controlled_case.py` derives every output of the controlled case from
the equations of the Complete Model Formulation, runs the engine, and compares
the two. It exits with an error on any mismatch. The test suite runs the same
check.

```
python examples/verify_controlled_case.py
```
