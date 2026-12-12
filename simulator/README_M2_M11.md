# BMS Project – M2 and M11 Handover

## 1. Purpose and Scope

This document describes the deliverables prepared for Doaa's assigned responsibilities in the Building Management System (BMS) project.

The scope includes:

- **M2:** Building physics model, natural baseline, fault scenarios F1–F6, demand-response scenarios D1–D3, ground-truth data, and MQTT publishing.
- **M11:** Generation and validation of the V2 blind-test dataset.

This handover covers M2 and M11 only. It does not claim completion of other team members' responsibilities, such as Gazebo integration, Node-RED detection rules, InfluxDB, Grafana, BAC0, or physical building control.

## 2. Package Structure

| Directory | Description |
|---|---|
| `01_source_code/` | Simulation, physics, and scenario generator scripts |
| `02_configuration/` | Building configuration |
| `03_natural_baseline/` | Validated natural baseline dataset |
| `04_v1_fault_datasets/` | Independent V1 datasets for F1–F6 |
| `05_v1_ground_truth/` | Ground truth corresponding to F1–F6 |
| `06_demand_response_scenarios/` | D1, D2, and D3 outputs |
| `07_v2_blind_test/` | Approved V2 dataset and ground truth |
| `08_mqtt/` | MQTT publisher and configuration |
| `09_verification/` | Independent F5 high-load stress-test evidence |
| `10_documentation/` | README and file manifest |
| `11_reproduction_workspace/` | Separate workspace for controlled reproduction |

The handover files are copies. Original project files were not moved or deleted.

## 3. Natural Baseline

**File:**

`03_natural_baseline/data_normal_42d_RC_precision.csv`

Dataset characteristics:

- Simulation duration: 42 days, beginning on 1 January 2026.
- Zones: Z1, Z2, and Z3.
- Records per zone: 12,096.
- Total records: 36,288.
- Sampling interval: 5 minutes.
- Number of columns: 27.

This dataset is the common natural reference for the V1 scenario generators and the approved V2 process.

Do not modify the delivered baseline when using the validated outputs.

## 4. V1 Fault Scenarios

Each fault dataset is an independent scenario variant generated from the same natural baseline. These files are not consecutive time-series segments and must not be concatenated as one simulation.

| Fault | Dataset | Ground Truth | Description |
|---|---|---|---|
| F1 | `data_v1_f1.csv` | `ground_truth_v1_f1.csv` | Lighting remains ON without occupancy |
| F2 | `data_v1_f2.csv` | `ground_truth_v1_f2.csv` | Lighting command/feedback inconsistency |
| F3 | `data_v1_f3.csv` | `ground_truth_v1_f3.csv` | HVAC operates without occupancy |
| F4 | `data_v1_f4.csv` | `ground_truth_v1_f4.csv` | COP reduced to 60% of nominal |
| F5 | `data_v1_f5_corrected.csv` | `ground_truth_v1_f5_corrected.csv` | Maximum cooling capacity reduced to 50% |
| F6 | `data_v1_f6.csv` | `ground_truth_v1_f6.csv` | Temperature sensor reading frozen |

Each V1 fault dataset contains 12,096 records across the three zones.

### 4.1 F5 Engineering Note

The corrected F5 V1 scenario reduces maximum cooling capacity while keeping nominal COP unchanged.

The natural baseline demand did not exceed the reduced capacity limit during the fault window. This is documented and does not mean that the capacity fault was omitted.

A separate high-load stress test is included under:

`09_verification/F5_stress_test/`

This is supplementary engineering evidence. It is not part of the natural V1 dataset and must not be merged into it.

## 5. Demand-Response Scenarios

### 5.1 D1 – Pre-cooling Comparison

Files:

- `d1_precooling_enabled.csv`
- `d1_precooling_disabled.csv`
- `d1_precooling_comparison_report.csv`

D1 compares pre-cooling enabled and disabled conditions. It is a comparison scenario and does not have a separate fault ground-truth file.

### 5.2 D2 – Cleaning Activity

Files:

- `data_v1_d2.csv`
- `ground_truth_v1_d2.csv`

The scenario represents cleaning activity involving three people, with zone-specific activity and energy accounting.

### 5.3 D3 – Weekend Meeting

Files:

- `data_v1_d3.csv`
- `ground_truth_v1_d3.csv`

The scenario represents a meeting in Z2 on Saturday, 31 January 2026, with 12 attendees.

D1–D3 are separate demand-response and occupancy scenarios. They must not be mixed with the F1–F6 fault datasets.

## 6. M11 – V2 Blind Test

**Approved outputs:**

- `07_v2_blind_test/data_v2.csv`
- `07_v2_blind_test/ground_truth_v2.csv`

V2 dataset characteristics:

- Test window: 5 February 2026 00:00 UTC to 12 February 2026 00:00 UTC.
- Duration: 7 days.
- Sampling interval: 5 minutes.
- Records per zone: 2,016.
- Total records: 6,048.
- Approved fault events: 3.

### 6.1 Approved Event Schedule

| Fault | Zone | Start (UTC) | End (UTC) | Samples |
|---|---|---|---|---:|
| F6 | Z2 | 2026-02-08 02:25 | 2026-02-08 04:25 | 24 |
| F4 | Z3 | 2026-02-08 04:00 | 2026-02-09 04:00 | 288 |
| F1 | Z2 | 2026-02-11 14:00 | 2026-02-11 17:00 | 36 |

The generator records seed `20261212` as reproducibility metadata. The approved event locations and schedule are fixed; the seed was not used to select the event locations.

### 6.2 Blind-Test Protection

- V1 is the tuning dataset.
- V2 is reserved for final blind evaluation.
- Do not tune or calibrate detection thresholds using V2.
- Do not regenerate or overwrite the approved V2 outputs.
- The V2 generator is included for traceability, not routine execution.

The delivered V2 outputs have passed independent structural, timestamp, event, energy, and power-balance checks.

## 7. Reproduction Environment

The separate reproduction workspace is:

`11_reproduction_workspace/`

### 7.1 Validated Development Environment

- Python 3.12.3
- NumPy 2.5.5
- pandas 3.1.2
- PyYAML 6.0.4
- paho-mqtt 2.2.0

Python standard-library modules do not require separate installation.

To activate the original project virtual environment:

```bash
source ~/BMS_Project/simulator/.venv/bin/activate
```

The reproduction workspace contains copies of the source files, configuration, and natural baseline arranged for their relative paths.

Before running a generator, inspect its configured input and output paths and protect any existing output files.

Generator overwrite behavior is not uniform:

- Several F1–F6 generators write directly to their output paths.
- D1 writes comparison outputs directly.
- D2 and D3 use exclusive file creation and fail if output files exist.
- The simulation engine also uses exclusive file creation for its baseline.

Do not run a generator against existing results without first preserving those results in a separate archive.

### 7.2 F5 Stress-Test Workspace

The independent F5 stress-test workspace is:

`11_reproduction_workspace/verification/F5_stress_test/`

It contains its own copies of the stress generator, physics model, building configuration, and natural baseline.

Keep its outputs separate from the natural V1 datasets.

### 7.3 V2 Execution Restriction

Do not run the V2 generator during routine reproduction or handover. The approved V2 outputs are already included.

Any separately authorized reproduction must use a protected staging copy and must not overwrite the approved outputs or be used for threshold tuning.

## 8. MQTT Publishing

The delivered MQTT configuration uses:

- Broker: `localhost`
- Port: `1883`
- Topic: `bms/building/telemetry`
- QoS: 1
- Client ID: `doaa_bms_publisher`
- Publishing interval: 0.01 seconds

The publisher reads `config/mqtt_config.yaml` relative to the current working directory. Run it from the reproduction workspace root.

Example using the natural baseline:

```bash
cd ~/BMS_Project/simulator/handover_M2_M11_20261212/11_reproduction_workspace
python mqtt_publisher.py --input output/data_normal_42d_RC_precision.csv
```

Example using the delivered F1 dataset:

```bash
python mqtt_publisher.py --input ../04_v1_fault_datasets/data_v1_f1.csv
```

The second example also assumes the current working directory is the reproduction workspace root.

A reachable MQTT broker is required. The broker itself is not included in this package. Publishing the full baseline sends a large number of messages; use a controlled dataset when testing connectivity.

The publisher's default input is the legacy path `output/data_v0.csv`, which is not included in this handover workspace. Specify `--input` explicitly when using this package.

## 9. Data Integrity and Manifest

`10_documentation/MANIFEST.csv` records file paths, file sizes, SHA-256 hashes, and CSV row counts where applicable.

The 19 files in the reproduction workspace were compared byte-for-byte with their source copies and passed verification.

Preserve the package directory structure when transferring the package.

## 10. Excluded Legacy Files

The following are not current official deliverables and are intentionally excluded:

- Legacy generic `data_v0.csv` and `data_v1.csv`.
- Legacy generic `ground_truth_v1.csv`.
- Superseded F5 dataset and ground truth.
- Legacy `blind_test_generator.py`.

The old generic blind-test generator is not the approved M11 generator and must not be executed. It can overwrite files named `data_v2.csv` and `ground_truth_v2.csv`.

## 11. Handover Notes

- Pair each F1–F6 V1 dataset with its corresponding ground truth.
- Keep D1 comparison outputs separate from fault ground truth.
- Keep F5 stress-test evidence separate from natural V1.
- Keep V2 blind; do not tune thresholds against it.
- Preserve original source files and archived versions.
- This package documents M2 and M11 only. It does not certify integration tasks assigned to other team members.
