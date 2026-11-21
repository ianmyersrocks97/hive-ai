# Hive AI

A new framework being created for Ian, with an overseer coordinating the work.

## Confirmed direction

- The name is Hive AI. The earlier wording "High Mind" was clarified by Ian.
- Use NVIDIA and Grok models when different perspectives improve the result.
- Use Tester Army e2e for applicable end-to-end verification.
- Keep implementation, review, and evidence distinct; the overseer accepts results.

## Current status

Foundation and design discovery. No implementation or live deployment yet.

- Workspace: `D:\Repos\hive-ai`
- Branch: `main`
- Remote and live URL: not configured
- First use case: awaiting Ian's choice

The working hypothesis is a framework for coordinating multiple AI agents. Its
first task, users, execution environment, and boundaries are still being defined.
This hypothesis is not an approved product specification.

## Design work

Two complementary reviews will establish a small first milestone:

1. NVIDIA-hosted model: minimal architecture, contracts, and reuse opportunities.
2. Grok: failure cases, alternative assumptions, and observable acceptance checks.

The first build must demonstrate a complete task with checkable results. Exact
regression checks remain necessary alongside agentic testing. Test reports must
state whether providers are real or simulated and whether devices are physical
or emulated.

See [the initial brief](docs/brief.md) for the current questions and review scope.
