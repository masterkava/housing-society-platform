# Housing Society Platform

Software for running Indian housing societies: accounts, billing, residents, gate and community.

**Status: phase F2, property and people.** Sign-in, roles, society details, buildings, flats
and residents work, with a web app for the society's office, an app for residents and a console for
the platform's staff. The order of work is in [docs/architecture/IMPLEMENTATION_ROADMAP.md](docs/architecture/IMPLEMENTATION_ROADMAP.md).

| Folder | Holds |
|---|---|
| `backend/` | Python API, workers and relay ([how it is arranged](backend/README.md)) |
| `apps/admin-web/` | Web app for a society's office ([README](apps/admin-web/README.md)) |
| `apps/mobile/` | App for residents ([README](apps/mobile/README.md)) |
| `apps/platform-console/` | Web app for the platform's own staff ([README](apps/platform-console/README.md)) |
| `packages/api-client/` | TypeScript client generated from the API contract |
| `packages/society-client/` | Session, permissions and requests for the office and the residents' app |
| `packages/domain/` | Errors, labels, dates and amounts for every TypeScript app |
| `packages/design-tokens/` | Colours and sizes for web and native |
| `packages/ui-web/` | Components and styles that the web apps share |
| `contracts/` | Committed API and event contracts |
| `infrastructure/docker/` | Container image and local environment |
| `docs/` | Architecture and runbooks |

## Run it

You need Docker, [uv](https://docs.astral.sh/uv/), Node 22 and pnpm.

```sh
make setup           # install
make test            # all tests, on a real PostgreSQL
make stack           # every process, from the container image
make console         # the platform console, at http://localhost:5174
make office          # the society office, at http://localhost:5173
make app             # the residents' app, at http://localhost:8081
make smoke           # send work through the running stack
make restore-drill   # back it up and restore it onto a new server
make stop            # stop and delete the local data
```

With the stack running, http://127.0.0.1:8000/docs lets you try the API. Nothing is really sent:
messages with sign-in codes appear at http://127.0.0.1:8000/local/messages. Three invented people
with different roles in two invented societies are listed in `backend/devtools/local_seed.py`, which
is not part of the image.
