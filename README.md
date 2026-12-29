# Housing Society Platform

Software for running Indian housing societies: accounts, billing, residents, gate and community.

**Status: phase F0, the engineering base.** There is no sign-in and no screen yet. The order of
work is in [docs/architecture/IMPLEMENTATION_ROADMAP.md](docs/architecture/IMPLEMENTATION_ROADMAP.md).

| Folder | Holds |
|---|---|
| `backend/` | Python API, workers and relay ([how it is arranged](backend/README.md)) |
| `packages/api-client/` | TypeScript client generated from the API contract |
| `contracts/` | Committed API and event contracts |
| `infrastructure/docker/` | Container image and local environment |
| `docs/` | Architecture and runbooks |

The web and mobile apps get their folders in the phase that builds their first screens.

## Run it

You need Docker, [uv](https://docs.astral.sh/uv/), Node 22 and pnpm.

```sh
make setup           # install
make test            # all tests, on a real PostgreSQL
make stack           # every process, from the container image
make smoke           # send work through the running stack
make restore-drill   # back it up and restore it onto a new server
make stop            # stop and delete the local data
```

With the stack running, http://127.0.0.1:8000/docs lets you try the API. Until sign-in exists,
local work uses two invented people, `asha` and `bimal`, and two invented societies. The word
`asha` is her access token. They live in `backend/devtools`, which is not part of the image.
