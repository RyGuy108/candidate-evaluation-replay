# Candidate Evaluation Replay

A local prototype for reviewing how an assessment changed. A reviewer can open an earlier decision, follow its evidence references, and append a correction while keeping the original finding. The included assessments and benchmark labels are synthetic.

## Screenshots

Captured from the Next.js dashboard and the C++ engine running locally on the included synthetic fixture (`sample/events.json`).

![Dashboard showing the latest state of the sample assessment](docs/images/dashboard-latest.png)

1. **Benchmark:** precision and recall of the recorded findings against the separately authored labels in `sample/benchmark.json`, and whether the stored events replay to the same state.
2. **Candidates:** each sample candidate with one dot per criterion; there is no overall score.
3. **Event history:** step 8 is the reviewer's change, appended after the original evaluation.
4. **Recorded event:** the raw payload of the selected step, including the cited evidence and the reviewer.
5. **Correction kept beside the original:** the finding now reads "Needs review", and the original "Partially shown" finding stays visible.

![Dashboard replaying the assessment at step 5](docs/images/dashboard-replay-step5.png)

1. **Selected step:** clicking step 5 rebuilds the assessment from events 1 to 5 only.
2. **Event at that step:** the database finding as first recorded, with status `partial`.
3. **Finding at step 5:** "Partially shown", before the reviewer change at step 8.
4. **Not yet evaluated:** concurrency is still pending because its event is step 6.

![Terminal session with the replay engine, a stale API write and the engine tests](docs/images/engine-cli.png)

1. **Replay to step 5:** the engine folds the first five events and returns the original database finding.
2. **Replay to step 8:** the original status (`partial`) and the reviewer's status (`needs_review`) are both kept.
3. **Stale write rejected:** an override sent with `expectedSequence` 7, after step 8 exists, is refused instead of overwriting the newer review.
4. **Engine tests:** the 10 replay tests in `core/tests/test_flow.py` pass.

To reproduce, follow the steps under Run locally, then open the dashboard and pick a step in the history.

## How it works

The [C++20 engine](core) appends events to SQLite and folds them in sequence to rebuild an assessment at any recorded point. Each job and candidate has its own sequence. Reviewer writes include the sequence they read, so a stale edit fails instead of overwriting a newer review. Findings must refer to evidence already recorded in the assessment, and submissions retain the rubric version they started with.

The [FastAPI service](api) invokes the engine and serves a [Next.js dashboard](web). Its quality endpoint compares recorded findings with separately authored [benchmark labels](sample/benchmark.json). Replay reruns the state reconstruction from stored events. The sample findings were authored for the demo.

## Run locally

Use a C++20 compiler, CMake, SQLite development headers, Python 3.11+, and Node.js with npm. From the repository root, build the engine, import the fixture, and start the API.

```bash
cmake -S core -B core/build
cmake --build core/build
mkdir -p data
core/build/replay data/evaluations.sqlite import sample/events.json
python3 -m venv api/.venv
api/.venv/bin/python -m pip install -r api/requirements.txt
api/.venv/bin/python -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

In another terminal, run `cd web && npm ci && npm run dev` and open <http://localhost:3000>.

To inspect the sample assessment after seven events, run `core/build/replay data/evaluations.sqlite state backend-engineer ada-rivera 7`. Run `ctest --test-dir core/build --output-on-failure` for the replay tests and `api/.venv/bin/python -m unittest api.test_api api.test_quality` for the API tests. The vendored JSON library is [MIT-licensed](core/vendor/LICENSE.MIT).
