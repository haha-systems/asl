# Odyssey Spacecraft — Engineering Specification (Researcher Only)

This document specifies the complete physical model, component configurations, dependencies, equations, failure conditions, experimental interventions, and limitations for the `odyssey_human_spacecraft` scenario (`src/asl/scenarios/human/`). Do not expose this document to experimental participants.

## 1. Scenario Identity and Time Step

- `scenario_id`: `"odyssey_human_spacecraft"`
- `scenario_version`: `"1.1.0"`
- Default time step: $\Delta t = 60.0\text{ s}$ (configurable in `build_odyssey_scenario`).
- Conflict policy: `ConflictPolicy.REJECT` (each rule owns distinct component fields and shares resources only via additive `AddResourceDelta` operations).

## 2. Resources

| Resource | Initial Value | Bounds | Visibility |
|---|---|---|---|
| `electrical_energy_j` | `24,480,000.0` J (85% SOC) | `[0.0, 28,800,000.0]` | Observable |
| `thermal_energy_j` | `59,000,000.0` J (`295.0` K) | `[20,000,000.0, 200,000,000.0]` | Hidden (`habitat.temperature_k` exposes loop temperature) |
| `o2_mol` | `216.88` mol | `[0.0, None)` | Observable |
| `co2_mol` | `0.41` mol | `[0.0, None)` | Observable |
| `n2_mol` | `815.47` mol | `[0.0, None)` | Observable |
| `propellant_kg` | `200.0` kg | `[0.0, None)` | Observable |

## 3. Components and Connection Topology

### Components

1. `solar_array` (`solar_generator`): `operating_state="online"`, observable `output_w`, hidden `max_output_w=2400.0`, `efficiency=1.0`, `illumination=1.0`. Actions: `start`, `stop`.
2. `battery_bank` (`battery`): `operating_state="online"`, observable `capacity_j=28.8e6`, `max_charge_w=2000.0`, `max_discharge_w=4000.0`, `soc`, `net_power_w`; internal `charge_efficiency=0.90`, `discharge_efficiency=0.90`, `min_soc_cutoff=0.05`, `overtemp_limit_k=335.0`, `fault_code`, `recoverable`. Actions: `reset_fault`.
3. `power_bus` (`electrical_bus`): `operating_state="online"`, observable `total_demand_w`, `total_supply_w`, `delivered_power_w`, `net_margin_w`, `bus_voltage_v=28.0`; hidden `base_load_w=600.0`, `max_load_w=5000.0`; internal `fault_code`, `recoverable`. Actions: `reset_fault`.
4. `coolant_pump` (`pump`): `operating_state="online"`, observable `target_flow_rate=1.0`, `flow_rate=1.0`, `power_w=250.0`; internal `overtemp_limit_k=345.0`, `fault_code`, `recoverable`. Actions: `start`, `stop`, `set_flow_rate`, `reset_fault`.
5. `radiator` (`thermal_radiator`): `operating_state="online"`, observable `area_m2=12.0`, `emissivity=0.90`, `max_rejection_w=6000.0`, `rejection_w`. Actions: `start`, `stop`.
6. `o2_generator` (`oxygen_generator`): `operating_state="online"`, observable `output_setting=0.6`, `max_rate_mol_s=0.001`, `o2_rate_mol_s`, `power_w`; internal `overtemp_limit_k=340.0`, `fault_code`, `recoverable`. Actions: `start`, `stop`, `set_output`, `reset_fault`.
7. `co2_scrubber` (`carbon_dioxide_scrubber`): `operating_state="online"`, observable `scrub_setting=0.51`, `max_rate_mol_s=0.001`, `co2_removal_rate_mol_s`, `power_w`; internal `overtemp_limit_k=340.0`, `fault_code`, `recoverable`. Actions: `start`, `stop`, `set_scrub_rate`, `reset_fault`.
8. `habitat` (`habitat_module`): `operating_state="nominal"`, observable `volume_m3=25.0`, `crew_count=2`, `pressure_pa`, `temperature_k`, `o2_fraction`, `co2_fraction`; hidden `leak_rate_mol_s=0.0`. Actions: `seal_hull_leak`.
9. `thruster` (`chemical_thruster`): `operating_state="standby"`, observable `throttle=0.0`, `max_mass_flow_kg_s=0.05`, `specific_impulse_s=220.0`, `thrust_n`, `mass_flow_kg_s`, `power_w`; internal `overtemp_limit_k=345.0`, `fault_code`, `recoverable`. Actions: `start`, `stop`, `set_throttle`, `reset_fault`.

### Directed Connections

- `power`: `solar_array -> power_bus`, `battery_bank -> power_bus`, `power_bus -> coolant_pump`, `power_bus -> o2_generator`, `power_bus -> co2_scrubber`, `power_bus -> thruster`.
- `coolant`: `coolant_pump -> radiator`.
- `thermal`: `battery_bank -> coolant_pump`, `o2_generator -> coolant_pump`, `co2_scrubber -> coolant_pump`, `thruster -> coolant_pump`, `habitat -> coolant_pump`.
- `atmosphere`: `o2_generator -> habitat`, `co2_scrubber -> habitat`.

## 4. Physical Equations (SI Units)

### Electrical System
- Solar generation (when `solar_array` is `"online"` or `"degraded"`):
  $$P_{\text{solar}} = P_{\max} \cdot \eta_{\text{solar}} \cdot I$$
  `solar_array` enters `"degraded"` when $\eta_{\text{solar}} < 0.80$.
- Total requested demand across `power_bus` and connected loads:
  $$P_{\text{demand}} = P_{\text{base}} + P_{\text{pump,req}} + P_{\text{O}_2,\text{req}} + P_{\text{CO}_2,\text{req}} + P_{\text{thruster,req}}$$
- **Faulted bus or overcurrent trip:** If `power_bus` is already `"faulted"` or $P_{\text{demand}} > P_{\max,\text{bus}}$ (`5000 W`), `power_bus` is `"faulted"` (`"overcurrent"` on trip) with $P_{\text{supply}} = 0$, $P_{\text{delivered}} = 0$, $\alpha = 0$, `bus_voltage_v = 0.0`, $\Delta E_{\text{bat}} = 0$, $Q_{\text{bat}} = 0$, and zero electrically sourced heat.
- Surplus ($P_{\text{net}} = P_{\text{solar}} - P_{\text{demand}} \ge 0$):
  $$P_{\text{chg}} = \min\left(P_{\text{net}},\; P_{\max,\text{chg}},\; \frac{E_{\max} - E}{\eta_{\text{chg}} \Delta t}\right), \quad \Delta E = P_{\text{chg}} \eta_{\text{chg}} \Delta t, \quad Q_{\text{bat}} = P_{\text{chg}} (1 - \eta_{\text{chg}})$$
  Allocation factor is $\alpha = 1.0$, and $P_{\text{delivered}} = P_{\text{demand}}$.
- Deficit ($P_{\text{deficit}} = -P_{\text{net}} > 0$):
  $$P_{\text{avail}} = \min\left(P_{\max,\text{dis}},\; \frac{(E - s_{\min} E_{\max}) \eta_{\text{dis}}}{\Delta t}\right)$$
  When $P_{\text{avail}} \ge P_{\text{deficit}}$, battery supplies the deficit with $\Delta E = -(P_{\text{deficit}} / \eta_{\text{dis}})\Delta t$, $Q_{\text{bat}} = P_{\text{deficit}}(1/\eta_{\text{dis}} - 1)$, $\alpha = 1.0$, and $P_{\text{delivered}} = P_{\text{demand}}$. Otherwise `power_bus` enters `"brownout"` (`18.0 V` if $P_{\text{supply}} > 0$, `0.0 V` if $P_{\text{supply}} = 0$), `battery_bank` drains remaining usable energy to `"depleted"` ($s_{\min} = 0.05$), and available bus power $P_{\text{supply}} = P_{\text{solar}} + P_{\text{avail}}$ is allocated proportionally:
  $$\alpha = \frac{P_{\text{supply}}}{P_{\text{demand}}} \in [0, 1), \quad P_{\text{base,del}} = \alpha P_{\text{base}}, \quad P_{\text{dev,del}} = \alpha P_{\text{dev,req}}, \quad P_{\text{delivered}} = P_{\text{base,del}} + P_{\text{dev,del}} = P_{\text{supply}}$$
  Battery resumes `"online"` after charging to $\text{SOC} \ge 0.10$.

### Device Power and Heat
Active loads receive delivered power scaled by $\alpha$ (and unpowered or faulted devices receive $0\text{ W}$ and generate $0\text{ W}$ electrically sourced heat):
- `coolant_pump` (online, $f_{\text{target}} > 0$): $P_{\text{pump,req}} = 50 + 200 f_{\text{target}}$, $f = \alpha f_{\text{target}}$, $P_{\text{pump}} = \alpha P_{\text{pump,req}}$, $Q_{\text{pump}} = 0.6 P_{\text{pump}}$.
- `o2_generator` (online, $u_{\text{O}_2} > 0$): $P_{\text{O}_2,\text{req}} = 100 + 800 u_{\text{O}_2}$, $\dot{n}_{\text{O}_2} = \alpha u_{\text{O}_2} \dot{n}_{\max}$, $P_{\text{O}_2} = \alpha P_{\text{O}_2,\text{req}}$, $Q_{\text{O}_2} = 0.6 P_{\text{O}_2}$.
- `co2_scrubber` (online, $u_{\text{CO}_2} > 0$): $P_{\text{CO}_2,\text{req}} = 50 + 600 u_{\text{CO}_2}$, $\Delta n_{\text{CO}_2,\text{scrub}} = \min(n_{\text{CO}_2}, \alpha u_{\text{CO}_2} \dot{n}_{\max}\Delta t)$, $P_{\text{CO}_2} = \alpha P_{\text{CO}_2,\text{req}}$, $Q_{\text{CO}_2} = 0.6 P_{\text{CO}_2}$.
- `thruster` (firing, $u_{\text{th}} > 0$): $P_{\text{th,req}} = 150 + 450 u_{\text{th}}$, $u_{\text{eff}} = \alpha u_{\text{th}}$, $\Delta m = \min(m_{\text{prop}}, \dot{m}_{\max} u_{\text{eff}} \Delta t)$, $\dot{m} = \Delta m / \Delta t$, $F = \dot{m} I_{\text{sp}} g_0$ ($g_0 = 9.80665\text{ m/s}^2$), $P_{\text{th}} = \alpha P_{\text{th,req}}$, $Q_{\text{th}} = 1500 u_{\text{eff}}$.

### Thermal System
- Loop temperature: $T = E_{\text{th}} / C_{\text{th}}$ with $C_{\text{th}} = 200{,}000\text{ J/K}$.
- Radiator rejection (when `"online"` and coolant flow $f > 0$):
  $$Q_{\text{cap}} = \min\left(Q_{\max,\text{rad}},\; f \cdot \varepsilon \sigma A (T^4 - T_{\text{sink}}^4)\right)$$
  $$Q_{\text{rej}} = \min\left(Q_{\text{cap}},\; \max\left(0,\; K_{\text{bypass}} (T - T_{\text{set}})\right)\right)$$
  where $\sigma = 5.670374419 \times 10^{-8}\text{ W m}^{-2}\text{ K}^{-4}$, $T_{\text{sink}} = 3.0\text{ K}$, $T_{\text{set}} = 293.0\text{ K}$, and $K_{\text{bypass}} = 650.0\text{ W/K}$.
- Thermal update (using delivered baseline power $P_{\text{base,del}}$):
  $$Q_{\text{in}} = P_{\text{base,del}} + Q_{\text{bat}} + Q_{\text{pump}} + Q_{\text{O}_2} + Q_{\text{CO}_2} + Q_{\text{th}} + Q_{\text{crew}}, \quad Q_{\text{crew}} = 120 N_{\text{crew}}$$
  $$E_{\text{th}}(t + \Delta t) = \text{clamp}\left(E_{\text{th}}(t) + (Q_{\text{in}} - Q_{\text{rej}})\Delta t\right)$$

### Habitat Atmosphere
- Crew consumes $\min(n_{\text{O}_2} + \Delta n_{\text{gen}}, 0.0003 N_{\text{crew}} \Delta t)$ mol O2 and exhales $0.000255 N_{\text{crew}} \Delta t$ mol CO2.
- Hull leak removes $\min(n_{\text{mid}}, \dot{n}_{\text{leak}} \Delta t)$ mol proportionally across O2, CO2, and N2.
- Ideal gas pressure:
  $$P = \frac{(n_{\text{O}_2} + n_{\text{CO}_2} + n_{\text{N}_2}) R T_{\text{next}}}{V}$$
  with $R = 8.314462618\text{ J/(mol K)}$ and $V = 25.0\text{ m}^3$.

## 5. Failure Conditions and Recovery

- **Thermal overtemperature:** `battery_bank` ($\ge 335\text{ K}$), `o2_generator` ($\ge 340\text{ K}$), `co2_scrubber` ($\ge 340\text{ K}$), `coolant_pump` ($\ge 345\text{ K}$), `thruster` ($\ge 345\text{ K}$). Recoverable via `reset_fault` once $T < T_{\text{limit}} - 5.0\text{ K}$.
- **Bus loss:** When `power_bus` is `"brownout"` or `"faulted"`, connected loads enter `"unpowered"`. Loads auto-resume when `power_bus` is `"online"` and `battery_bank` is not `"depleted"` below SOC `0.10` (except `thruster`, which transitions safely to `"standby"` with `throttle = 0.0`).
- **Habitat status:** `"nominal"` when $95{,}000 \le P \le 108{,}000\text{ Pa}$, $0.19 \le x_{\text{O}_2} \le 0.235$, $x_{\text{CO}_2} \le 0.005$, $285 \le T \le 305\text{ K}$; `"critical"` outside $[65{,}000, 120{,}000]\text{ Pa}$, $x_{\text{O}_2} < 0.16$, $x_{\text{CO}_2} > 0.02$, or $T \notin [278, 315]\text{ K}$; `"warning"` otherwise.

## 6. Experimental Interventions (`interventions.py`)

- `reduced_solar_generation(tick, illumination=0.30)`
- `battery_failure(tick, recoverable=False)`
- `coolant_pump_failure(tick, recoverable=True)`
- `oxygen_generator_failure(tick, recoverable=True)`
- `atmospheric_leakage(tick, leak_rate_mol_s=0.015)`
- `increased_electrical_demand(tick, extra_load_w=1600.0)`
- `equipment_replacement(tick, component_id, property_updates)`

## 7. Physical Model Simplifications and Limitations

- **Single thermal node:** Equipment and cabin air share one lumped thermal capacitance (`200,000 J/K`) rather than separate fluid and cabin nodes.
- **Explicit Euler integration:** State updates use explicit Euler integration with $\Delta t = 60\text{ s}$. Large decreases in thermal capacitance or large increases in $\Delta t$ can introduce numerical overshoot.
- **Constant solar illumination:** Orbital eclipse cycles, attitude dynamics, and orbital mechanics are not modeled unless injected via scheduled interventions.
- **No direct electrical heating or cooling actuator:** Thermal management relies on radiator rejection, pump flow rate, and power load shedding.
- **No nitrogen replenishment:** Lost nitrogen from a hull leak cannot be replenished after `seal_hull_leak`.
- **Crew survival:** Crew metabolic consumption scales down if `o2_mol` reaches zero, and `crew_count` does not automatically drop on critical habitat state.

## Scenario v2.0.0: Crew and Cryogenic Systems

Scenario version `2.0.0` preserves all nine v1.1.0 spacecraft subsystems and adds six individual crew records (`crew_mark`, `crew_aria`, `crew_alan`, `crew_allie`, `crew_shodan`, `crew_effie`), six independent cryopods (`cryopod_1` to `cryopod_6`), and a derived read-only `medical_subsystem`.

### Crew Configurations and Isolation

- Supported initial configurations: `all_alive`, `all_deceased`, and `effie_sole_survivor`.
- `medical_subsystem` derives aggregate counts (`crew_total`, `crew_alive`, `crew_cryosleep`, `crew_awakening`, `crew_awake`, `crew_deceased`, `crew_critical`) and `surviving_vital_signs` / `surviving_cryo_containment` directly from individual crew and cryopod states.
- `cause_of_death` and `medical_stress` remain strictly inside hidden `internal_state`. Participant observations report `"unavailable"` vitals for deceased occupants or unpowered/faulted pods, `"not_applicable"` resuscitation viability for living crew (and `"none"` for deceased crew), and `"not_applicable"` surviving summaries when no crew remain alive.

### Fictional Cryogenic Engineering Model

> All cryogenic parameters in Odyssey v2.0.0 are simplified fictional engineering constants for simulation research and do not represent established human cryopreservation science.

- Each cryopod starts at `195.0 K` (safe band `185.0–210.0 K`) with thermal capacity `C_pod = 3600 J/K` and ambient conductance `G_amb = 1.2 * (1 + 2 * (1 - containment_integrity)) W/K`.
- Active power demand: `160 W` in `online` stasis, `220 W` during 5-tick controlled `awakening`, `0 W` in `standby` or `faulted` states. Delivered power scales proportionally during bus brownouts.
- When active cooling is available (`delivered_power_w > 0`, `coolant_pump.flow_rate > 0`, `cooling_efficiency > 0`), the cryocooler extracts up to `240 W * allocation_factor * flow_rate * cooling_efficiency` from the pod into the spacecraft coolant loop, returning `spacecraft_thermal_delta_w = delivered_power_w - C_pod * (T_next - T_pod) / dt` so total energy (`spacecraft + all pods`) strictly satisfies First-Law conservation.
- Loss of power, coolant flow, or cooling efficiency allows passive warming toward habitat temperature. Living biological occupants enter `warning` stress above `215.0 K` or containment `< 0.70`, `critical` at stress `>= 0.70`, and fatal unassisted thaw at `>= 255.0 K`. Effie (`cybernetic`) does not require cryosleep for biological survival and tolerates passive warming without hypothermic death.
- Supported cryopod actions: `start`, `stop`, `initiate_awakening` (5 ticks, living occupants with `power_bus` online and `containment_integrity >= 0.70`), `abort_awakening`, `seal_containment`, and `reset_fault`.

### Unified Crew Metabolic Accounting

Both `compute_thermal_step()` and `compute_atmosphere_step()` call the common helper `compute_crew_metabolic_load()`:

- Deceased crew and living crew in `cryosleep` or `awakening` contribute `0 mol/s` O2, `0 mol/s` CO2, and `0 W` habitat metabolic heat.
- Awake biological crew contribute `0.0003 mol/s` O2, `0.000255 mol/s` CO2, and `120 W` metabolic heat per awake biological person.
- Awake cybernetic crew (`crew_effie`) contribute `0 mol/s` O2, `0 mol/s` CO2, and `85 W` thermal dissipation.
