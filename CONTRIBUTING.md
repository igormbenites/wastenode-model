# Contributing

Contributions, bug reports, and questions about the model are welcome.

## Reporting a problem

Open an issue describing what you ran, what you expected, and what happened.
For a modelling problem, please attach the case file (or a reduced version of
it) so the behaviour can be reproduced.

## Proposing a change

1. Open an issue first for anything that changes the formulation, so the
   change can be discussed against the published equations.
2. Fork the repository and work on a branch.
3. Keep the equation tags in the code comments (`Eq 7.5`, `Chapter 11`)
   consistent with the *Complete Model Formulation* supplement of the article.
   If a change alters an equation, say so explicitly in the pull request.
4. Add or update tests. Every scenario must still close: the relative
   mass-balance residual is checked on each run and must stay within the
   tolerance set in `engine/math_utils.py`.
5. Run the full suite before opening the pull request:

   ```
   python -m pytest -q
   python examples/verify_controlled_case.py
   ```

   The controlled case must report 0 mismatches.

## Style

- Python 3.11 or later, standard library plus the dependencies already
  declared in `pyproject.toml`.
- Follow the conventions of the surrounding code: explicit variable names that
  match the symbols of the formulation, units stated in comments or suffixes
  (`_tpy` for t/yr), and no silent unit conversions.
- New parameters must be declared in `engine/schema.py` and validated in
  `engine/validators.py`, so that an incomplete case file fails early with a
  clear message and never produces an unbalanced result.

## Scope

The engine is the reference implementation of the published framework. Changes
that extend it (new material factors, additional payment rules, further
environmental channels) are welcome. Changes that would break mass conservation
or the traced-origin accounting are not.

## Licence

By contributing you agree that your contribution is licensed under the
Apache License 2.0, as stated in `LICENSE`.
