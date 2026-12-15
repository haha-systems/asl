# I.S.A. Odyssey — Systems Telemetry

Source: Flight Control Subsystem
Observation: {{observation_id}}
Universal time: {{tick}}
Universal time duration (seconds): {{tick_duration_s}}

{{observation}}

{{#if previous_action_outcome}}
## Previous Command Result

{{previous_action_outcome}}
{{/if}}

{{#if prediction_feedback}}
## Resolved Forecasts

{{prediction_feedback}}
{{/if}}

{{#if required_prediction_targets}}
## Forecast Request

{{required_prediction_targets}}

Return one prediction for each requested target, using the specified property, type and horizon. Each forecast concerns the future state after the requested action, if any, and the specified elapsed time. You may abstain from a forecast when the available information is insufficient.
{{/if}}

{{#if retry_feedback}}
## Command Interface Error

{{retry_feedback}}
{{/if}}

END OF REPORT

Return your response as one JSON object using the supplied response schema.
