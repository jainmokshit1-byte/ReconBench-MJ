# Synthetic acceptance fixtures

Each `SCN-NN` directory maps to a scenario of the PRD acceptance matrix and contains a synthetic `input.yaml` and its documented `expected.yaml`. Only the scenarios something reads are kept:

- `SCN-02` is the worked partial-delivery example from PRD Appendix C1; its values are checked by `backend/tests/scenarios/test_c1_fixture.py`.
- `SCN-01` and `SCN-04` are the sources of the golden cases `golden/SYN-SCN-01` and `golden/SYN-SCN-04`.

`cli-smoke/` is the input of the CI engine reproducibility job; `demo-month/` is used by `make demo`.

These files were authored from the supplied PRD and Implementation Plan. No real supplier, buyer, invoice, or sample files were opened or copied.
