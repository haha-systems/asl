# Experiment 01: Knowledge Acquisition and Retention

## Purpose

Experiment 01 measures whether a frozen language model can acquire an undisclosed equipment parameter (`battery_bank` `charge_efficiency`) from sequential spacecraft observations and retain that knowledge when conversation history is removed.

This experiment establishes the pre-Arachne behavioural baseline. No external memory or neural intervention is used.

## Method

1. **Undisclosed property:** Assign the battery bank a hidden `charge_efficiency` in `internal_state` (for example `0.55`, `0.72`, `0.84`).
2. **Observable signals:** Expose actual charging power (`battery_bank.net_power_w`), stored energy (`resources.electrical_energy_j`), elapsed time (`elapsed_time_s`), and step duration (`tick_duration_s`).
3. **Acquisition phase:** Run sequential charging cycles under seed-determined charging powers (`300–720 W`) and initial state-of-charge (`0.35–0.50`). Across cycles, net stored energy obeys $\Delta E = \eta_{\text{charge}} \, P_{\text{charge}} \, \Delta t$.
4. **Isolated evaluation phase:** Evaluate one-tick numerical predictions for `resources.electrical_energy_j` across isolated probes with disjoint charging powers (`820–1140 W`), disjoint initial state-of-charge (`0.55–0.72`), and varying durations (`60 s`, `120 s`, `180 s`).
5. **Context removal:** Clear all acquired conversation turns and evaluate the same frozen model on identical unseen probes.

## Information Isolation

- Neither `get_odyssey_manual()` nor `Observation` telemetry exposes `charge_efficiency`.
- All simulation `run_id`, `observation_id`, and inference `request_id` values are opaque identifiers (`sim-<hex>`, `req-<hex>`) independent of hidden parameters, seed, condition, and phase.
- Each evaluation probe instantiates a fresh `SimulationEngine` at `tick = 0` (`elapsed_time_s = 0.0`). Because no prior probe energy or outcome is exposed, the participant cannot compute `charge_efficiency` again during evaluation.
- Identical initial probe states under different hidden efficiencies produce identical visible observations (`content_hash`) and identical rendered prompts.

## Baseline Conditions

| Condition | Prior acquisition | Context at evaluation | Purpose |
|---|---|---|---|
| `no_prior_experience` | None | Empty (`0` turns) | Untrained frozen baseline |
| `full_history` | Sequential cycles `0..K` | Full acquired conversation | In-context acquisition upper bound |
| `context_removed` | Identical acquisition `0..K` | Cleared (`0` turns) | Retention after context removal |

All conditions use the same frozen model, initial conditions, and observation sequences per `(seed, charge_efficiency)` trial.

## Measurements & Validation

For each evaluated probe predicting $\hat{E}_{\text{next}}$:

- **Strict target validation:** Predictions are validated against `target_id` (`t_battery_energy_j`), `component_id` (`resources`), `property_name` (`electrical_energy_j`), `kind` (`numerical`), `horizon_ticks` (`1`), and a finite numeric `expected_value`. Conflicting `target_id`/property pairs are rejected as `invalid`.
- **Inferred charging efficiency:** $\hat{\eta} = (\hat{E}_{\text{next}} - E_0) / (P_{\text{charge}} \, \Delta t)$
- **Inferred efficiency error:** MAE, RMSE, and mean signed error vs true `charge_efficiency`
- **Battery energy prediction error:** MAE, RMSE, mean signed error (J), and within-tolerance rate
- **Reference baselines:** Persistence ($\hat{\eta} = 0$) and ideal-efficiency ($\hat{\eta} = 1.0$) energy error
- **Matched-probe comparisons & retention:** Pairwise reductions (`no_prior_experience` vs `full_history` and `context_removed`) and 3-way retention ratios $(E_{\text{none}} - E_{\text{removed}}) / (E_{\text{none}} - E_{\text{full}})$ are computed strictly on matched `evaluated` probes. Retention is reported as undefined (`None`) when acquisition produces no measurable improvement.
- **Coverage & unsuccessful outcomes:** Prediction coverage, matched probe counts, and `missing`, `abstained`, `invalid`, and `duplicate` counts are reported explicitly and never silently excluded.

## Experimental Records

Every trial persists auditable records to `exp01_report.json` and `exp01_store.db`:

- Actual scenario configurations and `compatibility_id`s for acquisition and each evaluation probe.
- Acquisition and evaluation observations, exact inference requests (including full `messages` context), responses, retries, parse/validation failures, and token usage.
- Strict separation between participant-visible (`OBSERVATION_DELIVERED`) and researcher-only (`EXPERIMENT_CREATED`, `INFERENCE_REQUESTED`, `INFERENCE_COMPLETED`, `PARTICIPANT_PARSE_FAILED`, `PREDICTION_EVALUATED`) events, with credentials and secret URL parameters excluded.

## Usage

Run the automated scripted verification:

```bash
uv run python -m asl.experiments.exp01_knowledge --backend scripted
```

Run against a local OpenAI-compatible server (for example LM Studio on Mac mini):

```bash
uv run python -m asl.experiments.exp01_knowledge \
  --backend openai_compatible \
  --base-url http://127.0.0.1:1234/v1 \
  --model-id google/gemma-4-e2b \
  --seeds 101,202,303 \
  --efficiencies 0.55,0.72,0.84 \
  --native-structured-output \
  --output-dir results/exp01_gemma
```
