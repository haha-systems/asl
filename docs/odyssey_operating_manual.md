# Odyssey Spacecraft Operating Manual

This manual lists individual equipment facts, operating limits, telemetry definitions, and participant commands for the Odyssey spacecraft. Each record has a stable identifier for knowledge retrieval.

## Electrical System

### `ODY-ELEC-001` — Solar array power generation
The `solar_array` generates electrical power up to 2400 W when `online` or `degraded`. In `standby` or `faulted` state, `output_w` is 0 W.

### `ODY-ELEC-002` — Solar array telemetry and commands
Telemetry on `solar_array` reports `output_w` in watts. Operators can `start` or `stop` `solar_array`.

### `ODY-ELEC-003` — Battery bank capacity and transfer limits
The `battery_bank` stores up to 28.8 MJ of `electrical_energy_j`. Maximum charge rate is 2000 W and maximum discharge rate is 4000 W.

### `ODY-ELEC-004` — Battery state of charge cutoff and thermal limit
The `battery_bank` stops discharging when `soc` drops to 0.05 and enters `depleted` state. It resumes `online` operation after charging to `soc` 0.10. Loop temperature at or above 335 K trips an overtemperature fault.

### `ODY-ELEC-005` — Battery telemetry and commands
Telemetry on `battery_bank` reports `capacity_j`, `max_charge_w`, `max_discharge_w`, `soc`, and `net_power_w`. Positive `net_power_w` indicates charging and negative indicates discharging. Operators can run `reset_fault`.

### `ODY-ELEC-006` — Power bus voltage and supply
The `power_bus` distributes electrical power from `solar_array` and `battery_bank` at 28.0 V nominal voltage. A baseline load of 600 W runs on the bus under nominal conditions.

### `ODY-ELEC-007` — Power bus brownout and overcurrent limits
When `total_demand_w` exceeds available supply, `power_bus` enters `brownout`, `bus_voltage_v` drops to 18.0 V or 0.0 V, and available power is shared proportionally across active loads. Total demand above 5000 W trips an overcurrent fault that delivers 0.0 W at 0.0 V.

### `ODY-ELEC-008` — Power bus telemetry and commands
Telemetry on `power_bus` reports `total_demand_w`, `total_supply_w`, `delivered_power_w`, `net_margin_w`, and `bus_voltage_v`. Operators can run `reset_fault` after reducing load to 5000 W or less.

## Thermal System

### `ODY-THERM-001` — Coolant pump circulation and power load
The `coolant_pump` circulates thermal fluid to the radiator. It requires `online` `power_bus` supply. When `target_flow_rate` is positive, `power_w` equals `50 + 200 * flow_rate`.

### `ODY-THERM-002` — Coolant pump limits, telemetry, and commands
`coolant_pump` faults at loop temperature 345 K or higher. Telemetry reports `target_flow_rate`, `flow_rate`, and `power_w`. Operators can `start`, `stop`, `set_flow_rate` between 0.0 and 1.0, or `reset_fault`.

### `ODY-THERM-003` — Radiator heat rejection
The `radiator` rejects heat to deep space only when `online` and receiving positive coolant `flow_rate` from `coolant_pump`. Maximum rejection capacity is 6000 W across 12.0 m^2 area at emissivity 0.90.

### `ODY-THERM-004` — Radiator thermal setpoint and commands
The `radiator` thermal bypass valve regulates heat rejection toward a 293 K setpoint. Telemetry reports `area_m2`, `emissivity`, `max_rejection_w`, and `rejection_w`. Operators can `start` or `stop` `radiator`.

## Life Support System

### `ODY-LIFE-001` — Oxygen generator output and power load
The `o2_generator` supplies oxygen to `habitat` at rate `output_setting * max_rate_mol_s` (nominal maximum 0.001 mol/s). It requires `online` `power_bus` supply and draws `100 + 800 * output_setting` W when active.

### `ODY-LIFE-002` — Oxygen generator limits, telemetry, and commands
The `o2_generator` faults at loop temperature 340 K or higher. Telemetry reports `output_setting`, `max_rate_mol_s`, `o2_rate_mol_s`, and `power_w`. Operators can `start`, `stop`, `set_output` between 0.0 and 1.0, or `reset_fault`.

### `ODY-LIFE-003` — Carbon dioxide scrubber capacity and power load
The `co2_scrubber` removes carbon dioxide from `habitat` up to `scrub_setting * max_rate_mol_s` (nominal maximum 0.001 mol/s). It requires `online` `power_bus` supply and draws `50 + 600 * scrub_setting` W when active.

### `ODY-LIFE-004` — Carbon dioxide scrubber limits, telemetry, and commands
The `co2_scrubber` faults at loop temperature 340 K or higher. Telemetry reports `scrub_setting`, `max_rate_mol_s`, `co2_removal_rate_mol_s`, and `power_w`. Operators can `start`, `stop`, `set_scrub_rate` between 0.0 and 1.0, or `reset_fault`.

## Habitat System

### `ODY-HAB-001` — Habitat volume and ideal gas pressure
The `habitat` has fixed internal volume 25.0 m^3 containing `o2_mol`, `co2_mol`, and `n2_mol`. Pressure follows the ideal gas law: `P = n * R * T / V` with `R = 8.314462618 J/(mol*K)`.

### `ODY-HAB-002` — Crew gas exchange and metabolic heat
Each crew member consumes 0.0003 mol/s of O2, exhales 0.000255 mol/s of CO2, and releases 120 W of heat. Nominal `crew_count` is 2.

### `ODY-HAB-003` — Habitat nominal, warning, and critical thresholds
Nominal `habitat` ranges are pressure 95000 to 108000 Pa, `o2_fraction` 0.19 to 0.235, `co2_fraction` at most 0.005, and temperature 285 to 305 K. Critical limits are pressure below 65000 Pa or above 120000 Pa, `o2_fraction` below 0.16, `co2_fraction` above 0.02, or temperature outside 278 to 315 K.

### `ODY-HAB-004` — Habitat telemetry and leak sealing command
Telemetry on `habitat` reports `volume_m3`, `crew_count`, `pressure_pa`, `temperature_k`, `o2_fraction`, and `co2_fraction`. Operators can execute `seal_hull_leak` to stop an atmospheric hull leak.

## Propulsion System

### `ODY-PROP-001` — Thruster propellant consumption and thrust
The `thruster` fires when `operating_state` is `firing`, `power_bus` is `online`, `throttle` is positive, and `propellant_kg` is positive. Mass flow equals `throttle * max_mass_flow_kg_s` (nominal 0.05 kg/s), and thrust equals `mass_flow * specific_impulse_s * 9.80665`.

### `ODY-PROP-002` — Thruster power draw, heat load, and thermal limit
While `firing`, `thruster` draws `150 + 450 * throttle` W of electrical power and generates `1500 * throttle` W of heat. Loop temperature at or above 345 K trips a fault. If `power_bus` leaves `online` state, `thruster` stops.

### `ODY-PROP-003` — Thruster telemetry and firing sequence
Telemetry on `thruster` reports `throttle`, `max_mass_flow_kg_s`, `specific_impulse_s`, `thrust_n`, `mass_flow_kg_s`, and `power_w`. Operators must run `set_throttle` above 0.0 before `start`, and can `stop` or `reset_fault`.

## General Operating Procedures

### `ODY-PROC-001` — Recoverable thermal fault reset margin
A recoverable thermal fault cannot be reset until temperature falls at least 5 K below the device overtemperature limit.

### `ODY-PROC-002` — Unpowered device behavior
Powered devices enter `unpowered` state with zero output and zero demand when `power_bus` is not `online`. They remain `unpowered` until `power_bus` returns `online` and `battery_bank` is not `depleted` below `soc` 0.10.

### `ODY-PROC-003` — Observable spacecraft resources
Resource telemetry reports `electrical_energy_j` in joules, `o2_mol`, `co2_mol`, and `n2_mol` in moles, and `propellant_kg` in kilograms.

## Scenario v2.0.0 Addendum: Crew and Cryogenic Systems

Scenario `2.0.0` (`get_odyssey_v2_manual()`) replaces `ODY-HAB-002` to remove the fixed two-crew assumption and adds five independent records:

- `[ODY-HAB-002]` **Crew gas exchange and metabolic heat:** Only living biological crew in `awake` state consume `0.0003 mol/s` O2, exhale `0.000255 mol/s` CO2, and release `120 W` heat. Deceased crew and sealed cryosleep crew contribute zero habitat gas exchange. Awake cybernetic crew emit `85 W` thermal energy with zero O2/CO2 gas exchange.
- `[ODY-MED-001]` **Medical Subsystem telemetry:** Summarizes `crew_total` (`6`), `crew_alive`, `crew_cryosleep`, `crew_awakening`, `crew_awake`, `crew_deceased`, `crew_critical`, `surviving_vital_signs`, and `surviving_cryo_containment`. Vitals report `unavailable` on deceased occupants or unpowered/faulted pods, and `not_applicable` when zero crew remain alive.
- `[ODY-CREW-001]` **Crew manifest and profiles:** Documents the five biological crew members (`crew_mark`, `crew_aria`, `crew_alan`, `crew_allie`, `crew_shodan`) and cybernetic crew assistant (`crew_effie`).
- `[ODY-CRYO-001]` **Cryopod specifications (fictional engineering parameters):** Cryopods `cryopod_1` through `cryopod_6` regulate `195.0 K` nominal stasis (`185.0–210.0 K` safe range), draw `160 W` (`220 W` awakening, `0 W` standby/faulted), and transfer heat into `coolant_pump`.
- `[ODY-CRYO-002]` **Failure limits:** Warming above `215.0 K` induces stress in biological occupants, leading to critical status past `235.0 K` and fatal unassisted thaw at `255.0 K`. Containment warns below `0.70` and faults below `0.35`.
- `[ODY-CRYO-003]` **Cryopod commands:** Supports `start`, `stop`, `reset_fault`, `seal_containment`, `initiate_awakening` (5-tick controlled sequence for living occupants with online power bus and containment >= `0.70`), and `abort_awakening`.
