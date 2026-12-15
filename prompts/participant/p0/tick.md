Current Observation (tick {{tick}}):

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

Respond with valid JSON matching the participant schema.
