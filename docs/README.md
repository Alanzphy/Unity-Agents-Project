# Documentation

| Doc | Content | Status |
|---|---|---|
| [demo.md](demo.md) | Run the demo end to end and score it | Current |
| [presentation.md](presentation.md) | Final presentation: slide-by-slide plan, presenters, pending items | Plan |
| [architecture.md](architecture.md) | Components, how they connect, tick model | Current |
| [agents.md](agents.md) | Agents in the system and their relationships (deliverable) | Current |
| [class-diagram.md](class-diagram.md) | Class diagram (deliverable) | Current |
| [protocol.md](protocol.md) | Interaction protocol diagrams (deliverable) | Current |
| [api.md](api.md) | Unity <-> Python message contract | Current |
| [data-model.md](data-model.md) | Shared entities and fields | Current |
| [conventions.md](conventions.md) | Branches, commits, code style, Unity rules | Agreed |
| [setup.md](setup.md) | Versions, install and run | Agreed |
| [decisions/](decisions/) | Architecture Decision Records (ADRs) | — |

**Current** = describes what is on `main` (date in each file); designed-but-missing parts are
marked with their issue (_pending #N_). **Agreed** = accepted by the team; changes need a PR (and
an ADR when they change a decision).

### When the open issues land, update

| Issue | Docs to update |
|---|---|
| #34 consensus (Mirka) | `protocol.md` P3 and P5 (drop "pending", real parameter values from `agents/params.py`), `agents.md` (CentralControl findings, MAV verification, walk-through steps 5-10), `class-diagram.md` (`request_confirmation`, `vote`, `register_finding`, Finding relation), `data-model.md` (`verifying`, Vote, Finding), `api.md` status line (real model emits events), `demo.md` (status line, the "about 30 s" row and the example output with a `found` run) |
| #45 separation + reassignment (Mirka) | `protocol.md` P4, `agents.md` (avoidance, reassignment), `class-diagram.md` (`avoid_neighbors`, `reassign_zone`), `architecture.md` "Design questions" |
| #46 OpenVINO (Ari) | `agents.md` and `class-diagram.md` shared detector, `architecture.md` header, `vision/README.md` baseline table (add the OpenVINO numbers), ADR list below (new ADR superseding 0008) |

Then change each file's status date.

## ADRs

| # | Decision |
|---|---|
| [0001](decisions/0001-monorepo.md) | One monorepo, one folder per component |
| [0002](decisions/0002-unity-version.md) | Unity 6.3 LTS (`6000.3.29f1`), exact patch for everyone |
| [0003](decisions/0003-unity-owns-time.md) | Unity owns simulation time; Python is called per tick |
| [0004](decisions/0004-vision-node-per-mav.md) | One VisionNode per MAV sharing one compiled model |
| [0005](decisions/0005-python-version.md) | Python 3.12, one venv, exact pins |
| [0006](decisions/0006-unity-git-settings.md) | Unity text serialization, meta files, LFS, smart merge |
| [0007](decisions/0007-fastapi.md) | FastAPI + uvicorn for the Python API |
| [0008](decisions/0008-ultralytics-prototype-runtime.md) | Ultralytics + PyTorch runtime for the vision prototype (OpenVINO stays the target, #46) |

New decision: copy the structure of an existing ADR, next number, short and in English.
