# Smart Factory Robotic Arm Digital Twin

**Python · SimPy · Discrete-event simulation**

A simulation of a factory that charges and tests electronic devices using a single robotic arm. Developed for SSW 345 at Stevens Institute of Technology (Fall 2026) to study how resource scheduling and station capacity affect factory throughput.

## System design

```mermaid
flowchart LR
    A[Idle rack] -->|Arm transfer| B[24 charging bays]
    B -->|Arm transfer| C[20 test benches]
    C -->|Arm transfer| D[Done rack]
```

| Component | Configuration |
| --- | --- |
| Robotic arm | 1 device at a time |
| Charging | 24 bays, 30-minute mean duration |
| Testing | 20 benches, 20-minute mean duration |
| Simulation | 480 minutes (8-hour shift) |
| Travel | Manhattan distance with randomized travel time |

Each device runs as a SimPy process. The controller reserves the destination before requesting a transfer, prevents double-booking of stations, and releases a station once the arm removes its device. A single SimPy resource serializes arm movements. The event log records arrivals, transfers, charging, testing and completion.

## Results

Two eight-hour runs from the project presentation:

| Metric | Baseline | Higher demand |
| --- | ---: | ---: |
| Mean time between arrivals | 8 min | 4 min |
| Devices completed | 37 | 37 |
| Average wait (completed devices) | ~21 min | ~166 min |
| Arm utilization | ~84% | ~99% |

Doubling the arrival rate increased congestion but did not increase completed devices. The arm, rather than charging or testing capacity, was the bottleneck in these runs. This suggests that improving transfer scheduling or adding arm capacity would be more useful to investigate than simply adding stations.

## Run locally

Requires Python 3, SimPy and pandas (for experiment mode).

```bash
pip install simpy pandas
python factory_simulation.py --quiet
python factory_simulation.py --arrival-gap 4 --quiet
```

Omit `--quiet` to view the timestamped event log. Adjust `--minutes`, `--arrival-gap` and `--seed` to explore other configurations.

For a multi-seed comparison (10 seeds per arrival rate), run:

```bash
python factory_simulation.py --experiment --csv experiment_results.csv
```

The simulation reports throughput, turnaround, waiting time, utilization, and checks for tests starting before charging is complete.

## Scope

This is a software model rather than a live hardware integration. Charging and testing times are randomized, all devices are assumed to pass testing, and equipment failures are not modeled. The two-run comparison above illustrates the bottleneck in the original experiment; results can vary by seed.

