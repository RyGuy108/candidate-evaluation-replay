# Candidate Evaluation Replay

A local prototype for reviewing how an assessment changed. A reviewer can open an earlier decision, follow its evidence references, and append a correction while keeping the original finding. The included assessments and benchmark labels are synthetic.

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
