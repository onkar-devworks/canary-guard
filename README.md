# canary-guard

[![ci](https://github.com/onkar-devworks/canary-guard/actions/workflows/ci.yml/badge.svg)](https://github.com/onkar-devworks/canary-guard/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12%20%7C%203.13-3776AB?logo=python&logoColor=white)
![Prometheus](https://img.shields.io/badge/Prometheus-query__range-E6522C?logo=prometheus&logoColor=white)
![GitHub Actions](https://img.shields.io/badge/GitHub%20Action-composite-2088FF?logo=githubactions&logoColor=white)
![mypy](https://img.shields.io/badge/mypy-strict-blue)

**Automated canary analysis for progressive delivery.** canary-guard pulls the same
metrics for a canary and its baseline from Prometheus, compares them with a
non-parametric statistical test plus explicit tolerances, and returns a
**promote / rollback / inconclusive** verdict as an exit code, so any pipeline
(GitHub Actions, Argo CD hooks, Jenkins, a Kubernetes Job) can gate a rollout on it.

It is a small, dependency-light take on the idea behind Kayenta and Argo Rollouts
analysis: deployments should be judged by data, not by someone watching a dashboard.

> Portfolio project. The end-to-end demo below runs locally against a real Prometheus;
> no production usage is claimed.

---

## What it demonstrates

| Area | Implementation |
|------|----------------|
| **Progressive delivery** | Canary vs baseline comparison, multi-interval analysis that stops early on failure, exit codes designed for pipeline gates. |
| **Statistics for SRE** | Mann-Whitney U test (tie- and continuity-corrected, verified against SciPy) so skewed latency/error data doesn't need a normality assumption. A regression must be both *significant* and *bigger than the tolerance* to fail, which avoids flapping on tiny, real-but-irrelevant differences. |
| **SLO-style guardrails** | Per-metric absolute limits (e.g. "never above 5% errors"), weights, and critical metrics that force a rollback. |
| **Observability** | PromQL templates with a `$selector` placeholder, `query_range` sampling, bearer-token auth via env var, clear errors for multi-series or failed queries. |
| **CI/CD integration** | Reusable composite **GitHub Action** with `verdict`/`score` outputs and a Markdown job summary; Kubernetes Job example for in-cluster gates. |
| **Engineering quality** | Typed (`mypy --strict`), `ruff` lint/format, 64 tests at ~98% coverage, a fake Prometheus server for HTTP tests, and an e2e CI job against real Prometheus. |
| **Containers** | Multi-stage image, non-root user. |

## How it works

```mermaid
flowchart LR
    subgraph cluster["Production traffic"]
        LB[Load balancer] -->|90%| S[stable / baseline]
        LB -->|10%| C[canary]
    end
    S -->|metrics| P[(Prometheus)]
    C -->|metrics| P
    P -->|query_range<br/>same PromQL, different selector| G[canary-guard]
    G --> J{judge each metric<br/>Mann-Whitney U + tolerance<br/>+ absolute limit}
    J --> SC[weighted score<br/>+ critical metrics]
    SC -->|exit 0| PR[promote]
    SC -->|exit 1| RB[rollback]
    SC -->|exit 2| IN[inconclusive: wait / human]
```

**Per metric** the canary **fails** when either:
1. it is statistically worse than the baseline (one-sided Mann-Whitney U, `p < significance`)
   **and** its mean is worse by more than `tolerance`, or
2. its mean breaches `absolute_limit`.

It is **nodata** with fewer than `min_samples` points in either group.

**Overall verdict:**

| Condition | Verdict | Exit |
|-----------|---------|------|
| any `critical` metric failed | rollback | 1 |
| weighted score ≥ `pass_score` | promote | 0 |
| missing data, or score ≥ `marginal_score` | inconclusive | 2 |
| otherwise | rollback | 1 |
| config / Prometheus error | error | 3 |

## Quick start

```bash
pip install git+https://github.com/onkar-devworks/canary-guard
canary-guard validate -c canary.yaml
canary-guard analyze  -c canary.yaml --prometheus-url http://prometheus:9090
```

Options: `-f text|json|markdown`, `-o report.md`, `--intervals 3 --wait 5m`,
`--samples samples.json` (offline analysis from a JSON file).
In GitHub Actions it also appends a Markdown table to the job summary and sets
`verdict` / `score` outputs.

### Configuration

```yaml
prometheus:
  url: http://prometheus:9090
  bearer_token_env: PROM_TOKEN   # optional: name of an env var, never the token

analysis:
  lookback: 10m
  step: 30s
  min_samples: 10
  significance: 0.05
  pass_score: 90
  marginal_score: 75

canary:   { selector: 'app="checkout",track="canary"' }
baseline: { selector: 'app="checkout",track="stable"' }

metrics:
  - name: error-rate
    query: |
      sum(rate(http_requests_total{$selector,code=~"5.."}[1m]))
      / sum(rate(http_requests_total{$selector}[1m]))
    direction: lower-is-better
    tolerance: 0.10        # up to 10% worse than baseline is acceptable
    absolute_limit: 0.01   # but never above 1% errors
    weight: 3
    critical: true
  - name: latency-p99
    query: histogram_quantile(0.99, sum by (le) (rate(http_request_duration_seconds_bucket{$selector}[1m])))
    tolerance: 0.20
    weight: 2
```

## Try the demo (real Prometheus, ~6 minutes)

[`examples/demo`](examples/demo) runs a stable and a canary instance of a small workload
plus Prometheus. Make the canary bad and watch canary-guard catch it:

```bash
cd examples/demo
CANARY_ERROR_RATE=0.06 CANARY_EXTRA_LATENCY_MS=80 docker compose up -d
sleep 330
canary-guard analyze -c canary.yaml
```

Output from a local run:

![canary-guard ROLLBACK verdict in the terminal](docs/img/terminal-rollback.png)

<details><summary>Text output</summary>

```
VERDICT: ROLLBACK  (score 0.0)
  critical metric failed: error-rate

metric                 status    baseline     canary    change        p
-----------------------------------------------------------------------
error-rate             fail       0.01066    0.06333   +494.3% 7.725e-07
    - canary significantly worse (p=0.0000) and 494.3% worse than baseline (tolerance 50.0%)
    - canary mean 0.0633256 is above the absolute limit 0.05
latency-p95            fail        0.1372     0.1988    +44.9% 7.725e-07
    - canary significantly worse (p=0.0000) and 44.9% worse than baseline (tolerance 15.0%)
latency-mean           fail       0.05626     0.1364   +142.5% 7.725e-07
    - canary significantly worse (p=0.0000) and 142.5% worse than baseline (tolerance 15.0%)
```

</details>

Prometheus during the same session: a healthy canary (green) tracks the stable baseline
until a bad version is deployed at about 10:42:

![Canary vs stable error ratio in Prometheus](docs/img/prometheus-canary-vs-stable.png)

Then redeploy a healthy canary (`docker compose up -d canary`), wait a few minutes:

![canary-guard PROMOTE verdict in the terminal](docs/img/terminal-promote.png)

<details><summary>Text output</summary>

```
VERDICT: PROMOTE  (score 100.0)
  score 100.0 >= 90.0

metric                 status    baseline     canary    change        p
-----------------------------------------------------------------------
error-rate             pass       0.01127   0.009724    -13.7%   0.8221
latency-p95            pass        0.1381     0.1405     +1.7%   0.1103
latency-mean           pass       0.05633    0.05658     +0.4%   0.1683
```

</details>

CI runs exactly this scenario on every push (job **e2e**) and asserts both verdicts.

### Picking `step` and rate windows

The statistical test assumes samples are independent. If `step` is shorter than the
`rate(...[window])` in your queries, neighbouring samples share most of their data and
the test becomes over-confident, so identical canaries start "failing". Keep
`step >= window` (the demo uses `[20s]` with `step: 20s`) and give count-based metrics
such as error ratios a realistic `tolerance`: at low traffic, a few extra errors are a large
relative change. CI caught exactly this false positive in an early version of the demo
config, which is why the e2e job runs both a healthy and a bad canary.

## Use it in a pipeline

**GitHub Actions** ([full example](examples/github-actions/progressive-deploy.yml)):

```yaml
- name: Canary analysis (3 x 5 minutes)
  id: guard
  uses: onkar-devworks/canary-guard@main
  with:
    config: deploy/canary.yaml
    prometheus-url: ${{ vars.PROMETHEUS_URL }}
    intervals: "3"
    wait: 5m

- name: Promote
  if: steps.guard.outputs.verdict == 'promote'
  run: ./scripts/deploy.sh promote
```

**Kubernetes:** [`examples/kubernetes/analysis-job.yaml`](examples/kubernetes/analysis-job.yaml)
runs the container as a Job (non-root, read-only filesystem) that fails unless the canary passes,
usable as an Argo CD sync hook or a pipeline wait step.

**Docker:**

```bash
docker run --rm -v $PWD:/cfg ghcr.io/onkar-devworks/canary-guard analyze -c /cfg/canary.yaml
```

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
ruff check . && ruff format --check . && mypy && pytest
```

```
src/canary_guard/
  stats.py      Mann-Whitney U (no SciPy dependency)
  config.py     YAML config model + validation
  sources.py    Prometheus query_range client, JSON file source
  analysis.py   per-metric judge, scoring, verdict
  report.py     text / JSON / Markdown renderers
  cli.py        argparse CLI, intervals, GitHub outputs
tests/          unit tests + fake Prometheus HTTP server
examples/       demo lab, GitHub Actions workflow, Kubernetes Job
```

## License

MIT
