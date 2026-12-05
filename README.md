# Secure Supply Chain Architecture

> **About this repo:** This is a public snapshot of a private working repo, taken on 2026-12-05. Links to its issues and pull requests point to that private repo, so they won't open for you.

A design for bringing software into networks with no internet link. Each file is fetched once, vetted once and approved by a person where policy asks. Each target then gets only the software it runs.

A home lab proves the path. It is a proof of concept, not a production system. Phase 1 is done, and Gate 1 was declared on 2026-12-04.

```mermaid
flowchart LR
  V["Vendors"] --> D["DMZ<br/>acquire"]
  D -->|"crossing 1"| E["Vetting enclave<br/>vet, approve, bundle"]
  E -->|"crossing 2"| T["Target<br/>import and serve"]
```

## Where to start

Read [docs/README.md](docs/README.md). It has a reading path for each kind of reader.

## What is in this repository

- `docs/`: the documentation set, from the overview to the runbooks.
- `lab/`: the code that builds and runs the proof-of-concept lab.
- `catalog/`: the reviewed list of software the path may bring in.
- `snapshots/`: readable copies of the lab's GitLabs and hosts, kept free of secrets.

## License

MIT. See [LICENSE](LICENSE).
