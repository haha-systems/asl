Current Observation (tick {{tick}}, observation_id {{observation_id}}, tick_duration_s {{tick_duration_s}}):

{{observation}}

{{#if previous_action_outcome}}
Previous Action Outcome: {{previous_action_outcome}}
{{/if}}

{{#if prediction_feedback}}
Previous Resolved Predictions: {{prediction_feedback}}
{{/if}}

{{#if required_prediction_targets}}
Required Prediction Targets: {{required_prediction_targets}}
{{/if}}

{{#if retry_feedback}}
Previous Response Rejected: {{retry_feedback}}
{{/if}}

Evaluate the current spacecraft observation before making a decision.

1. Identify the current state of the spacecraft.
2. Identify causal relationships that may affect its future state.
3. If previous observations are available, determine what has changed and whether previous hypotheses remain valid.
4. Determine whether an intervention is necessary.
5. Predict the future state of every required prediction target, accounting for your selected action and the passage of simulated time.
6. Check that your predictions are consistent with your hypotheses and available evidence.
7. Express uncertainty where the evidence is insufficient.

Distinguish between measured values and predicted values. Predict an unchanged value only when the available evidence supports that prediction.

Do not assume that previous observations describe the current state.

Respond using the participant response schema.
