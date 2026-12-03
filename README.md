# Candidate Evaluation Replay

A local, synthetic demonstration of evidence-linked hiring evaluations. A C++20 engine writes append-only events to SQLite and deterministically rebuilds a candidate's assessment at any recorded step. A FastAPI adapter and Next.js dashboard let a reviewer compare candidates, inspect citations, and append a correction while retaining the original finding.

This is an independent prototype. It contains no Debut source code or candidate data. The sample `example.com` links are illustrative; they are not repository analyses.

## Run locally

Requirements: C++20 compiler, CMake, SQLite development library, Python 3.11+, Node.js, and npm.

```bash
cmake -S core -B core/build
cmake --build core/build
mkdir -p data
core/build/replay data/evaluations.sqlite import sample/events.json

python3 -m venv api/.venv
api/.venv/bin/pip install -r api/requirements.txt
api/.venv/bin/uvicorn api.main:app --host 127.0.0.1 --port 8000
```

In another terminal:

```bash
cd web
npm install
npm run dev
```

Open `http://localhost:3000`. The API accepts local requests only. The sample import is idempotent; repeating it does not duplicate events. Set `REPLAY_DB` and `REPLAY_ENGINE` to use different local paths.

## Core commands

```bash
core/build/replay data/evaluations.sqlite history backend-engineer ada-rivera
core/build/replay data/evaluations.sqlite state backend-engineer ada-rivera 7
core/build/replay data/evaluations.sqlite state backend-engineer ada-rivera
core/build/replay data/evaluations.sqlite candidates backend-engineer
```

`append` reads one JSON event from standard input. Events use `eventId`, `candidateId`, `jobId`, `type`, and `payload`. The engine assigns a timestamp, schema version, and sequence per job and candidate. The first event must be `candidate_submitted`; cited evidence IDs must already exist. Reviewer writes include an `expectedSequence` at the event's top level so stale changes fail. SQLite transactions and triggers prevent sequence races and updates or deletes.

Databases created by an earlier candidate-only schema are rejected with an explicit error and left untouched. Keep a backup and import their event history into a fresh database before using job-scoped sequences.

## Verify

```bash
ctest --test-dir core/build --output-on-failure
api/.venv/bin/python -m unittest api.test_api
cd web && npm run typecheck && npm run build
```

Replay reproduces recorded evaluation decisions. It does not rerun an AI model. The sample findings are authored fixtures, and this prototype does not fetch repository files, run a technical challenge, or implement production authentication and retention. Those integrations require a separate decision about access and data lifecycle before real candidate data is used.

The vendored `nlohmann/json` single header is licensed under MIT; its license is in `core/vendor/LICENSE.MIT`.
