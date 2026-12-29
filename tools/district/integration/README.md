# District Terminal Integration Qualification

This harness validates the part of District Terminal most likely to fail in real
agentic development: **execution attribution under concurrent providers and
surfaces**.

## Automated synthetic qualification

```bash
district --test-integration synthetic all
```

This runs deterministic probes for human, Claude, Codex, Cursor, and Devin
identities. Each probe creates child processes, emits stdout markers, and opens
a loopback listener so process-tree and port observation can be exercised.

Run one provider:

```bash
district --test-integration synthetic codex
```

## Real provider qualification on macOS

```bash
district --test-integration real codex
district --test-integration real claude
district --test-integration real cursor
district --test-integration real devin
```

District prints an exact probe command. Give that command to the selected real
agent. The harness waits for evidence and verifies the provider identity that
the existing District provider integration propagated. It does not assume the
prompted provider is the observed provider.

Run real tests separately for distinct surfaces where available, e.g. Claude
Desktop vs Claude in VS Code, or Codex Desktop vs its editor/CLI surface.

## Qualification through Conjure on Linux, Windows, and macOS

```bash
python -m tools_pipelines.conjure.district_qualification
```

Run from the repository root with Python 3.13+ and District's dependencies
installed. The pipeline uses Conjure's native runner on each OS and propagates
District's failure status. CI runs it on Linux, Windows, and both macOS runner
architectures and uploads `artifacts/district-qualification.json` containing
the OS, architecture, command, exit status, and captured output. Use `--output`
to choose another report path and `--timeout` to bound execution (300 seconds
by default). Qualification no longer uses a Docker image or Compose service.

This qualifies synthetic provider contracts on native hosts. It does not
claim real-provider qualification or VM-image qualification. Install native
runtime prerequisites separately when testing real sessions. Reports contain
probe output; retain CI artifacts according to the repository's CI policy.

## Docker Sandboxes

When `sbx` is installed, `run_sandboxes.sh` prepares targets for Claude Code,
Codex, Cursor, and Devin. Current Docker Sandboxes provide built-in kits for
those agents, so Linux agent qualification can grow without GUI automation.

## Required real-world scenarios

Before a release is marked provider-qualified, run:

1. human + Codex in one workspace;
2. Codex + Claude in one workspace;
3. Codex + Claude + Cursor + Devin concurrently;
4. two independent sessions of the same provider;
5. the same provider through two surfaces when available;
6. an agent-started server that outlives the initiating agent;
7. nested child/grandchild processes;
8. District daemon restart while probes are alive;
9. editor restart while a detached execution remains alive;
10. conflicting attribution evidence (must resolve to `unknown`);
11. missing provider metadata (must remain `unknown`);
12. PID reuse regression tests.

## Attribution policy

Evidence precedence is:

1. District execution token;
2. native provider hook;
3. explicit environment metadata;
4. editor metadata;
5. process ancestry;
6. heuristics;
7. unknown.

A weaker source never overrides a stronger source. Equally strong conflicting
providers resolve to `unknown` rather than guessing.

Use:

```bash
district --explain SESSION_ID
```

to inspect the persisted provider, provider session, attribution source,
surface, editor, workspace, process identity, and confidence classification.

<!-- exactus:inventory:start -->
## Directory contents

### Files

- [`run_sandboxes.sh`](run_sandboxes.sh) — Provide run sandboxes sh content.

### Subdirectories

No subdirectories.

<!-- exactus:inventory:end -->
