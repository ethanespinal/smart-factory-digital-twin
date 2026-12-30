import argparse
import random
from statistics import mean

import simpy


class Device:
    def __init__(self, number, arrival_time):
        self.name = f"D{number:03}"
        self.arrival_time = arrival_time
        self.waiting_time = 0
        self.charge_finished_at = None
        self.completion_time = None
        self.state = "waiting to charge"


class Station:
    def __init__(self, name, position):
        self.name = name
        self.position = position
        self.occupied_since = None
        self.occupied_time = 0

    def load(self, now):
        self.occupied_since = now

    def unload(self, now):
        self.occupied_time += now - self.occupied_since
        self.occupied_since = None

    def time_occupied(self, now):
        if self.occupied_since is None:
            return self.occupied_time
        return self.occupied_time + now - self.occupied_since


class ChargingBay(Station):
    pass


class TestBench(Station):
    pass


class Rack:
    def __init__(self, name, position):
        self.name = name
        self.position = position


class TestGrid:
    def __init__(self):
        self.benches = []
        for row in range(4):
            for column in range(5):
                name = f"T({row + 1}-{column + 1})"
                position = (column + 5, row + 4)
                self.benches.append(TestBench(name, position))


class Arm:
    def __init__(self, env, rng, start_position):
        self.env = env
        self.rng = rng
        self.position = start_position
        self.resource = simpy.Resource(env, capacity=1)
        self.busy_since = None
        self.busy_time = 0

    def travel(self, destination):
        x, y = self.position
        target_x, target_y = destination
        distance = abs(target_x - x) + abs(target_y - y)
        travel_time = distance * 0.18 * self.rng.uniform(0.95, 1.05)
        yield self.env.timeout(travel_time)
        self.position = destination

    def time_busy(self):
        if self.busy_since is None:
            return self.busy_time
        return self.busy_time + self.env.now - self.busy_since


class Controller:
    def __init__(self, env, rng, arrival_gap, show_events):
        self.env = env
        self.rng = rng
        self.arrival_gap = arrival_gap
        self.show_events = show_events
        self.idle_rack = Rack("Idle rack", (0, 0))
        self.done_rack = Rack("Done rack", (12, 7))
        self.arm = Arm(env, rng, self.idle_rack.position)
        self.chargers = [
            ChargingBay(f"C{index + 1}", (index % 12 + 1, index // 12 + 1))
            for index in range(24)
        ]
        self.test_grid = TestGrid()
        self.open_chargers = simpy.Store(env)
        self.open_test_benches = simpy.Store(env)
        for charger in self.chargers:
            self.open_chargers.put(charger)
        for bench in self.test_grid.benches:
            self.open_test_benches.put(bench)
        self.arrived = 0
        self.completed = []
        self.test_starts_checked = 0
        self.safety_violations = 0

    def log(self, device, action):
        if self.show_events:
            print(f"{self.env.now:7.2f} min | {device.name} | {action}")

    def arrivals(self):
        while True:
            yield self.env.timeout(self.rng.expovariate(1 / self.arrival_gap))
            self.arrived += 1
            device = Device(self.arrived, self.env.now)
            self.log(device, "Arrived at Idle rack")
            self.env.process(self.process_device(device))

    def transfer(self, device, source, destination, ready_time, source_pool=None):
        with self.arm.resource.request() as request:
            yield request
            device.waiting_time += self.env.now - ready_time
            self.arm.busy_since = self.env.now
            device.state = "moving"
            self.log(device, f"Move started: {source.name} to {destination.name}")

            yield from self.arm.travel(source.position)
            yield self.env.timeout(0.20)
            if source_pool is not None:
                source.unload(self.env.now)
                yield source_pool.put(source)

            yield from self.arm.travel(destination.position)
            yield self.env.timeout(0.20)
            if destination is not self.done_rack:
                destination.load(self.env.now)
            self.log(device, f"Placed at {destination.name}")

            self.arm.busy_time += self.env.now - self.arm.busy_since
            self.arm.busy_since = None

    def process_device(self, device):
        charger = yield self.open_chargers.get()
        yield from self.transfer(device, self.idle_rack, charger, device.arrival_time)
        device.state = "charging"
        self.log(device, f"Charging started at {charger.name}")
        yield self.env.timeout(self.rng.expovariate(1 / 30))
        device.charge_finished_at = self.env.now
        device.state = "waiting to test"
        self.log(device, f"Charging finished at {charger.name}")

        bench = yield self.open_test_benches.get()
        yield from self.transfer(
            device, charger, bench, device.charge_finished_at, self.open_chargers
        )
        self.check_test_start(device)
        device.state = "testing"
        self.log(device, f"Testing started at {bench.name}")
        yield self.env.timeout(self.rng.expovariate(1 / 20))
        tested_at = self.env.now
        device.state = "waiting for pickup"
        self.log(device, f"Testing finished at {bench.name}")

        yield from self.transfer(device, bench, self.done_rack, tested_at, self.open_test_benches)
        device.state = "done"
        device.completion_time = self.env.now
        self.completed.append(device)
        self.log(device, "Completed")

    def check_test_start(self, device):
        self.test_starts_checked += 1
        if device.charge_finished_at is None or self.env.now < device.charge_finished_at:
            self.safety_violations += 1
            self.log(device, "Safety violation: testing started before charging finished")

    def results(self):
        duration = self.env.now
        finished = len(self.completed)
        charger_time = sum(bay.time_occupied(duration) for bay in self.chargers)
        bench_time = sum(bench.time_occupied(duration) for bench in self.test_grid.benches)

        turnaround = None
        waiting = None
        if self.completed:
            turnaround = mean(
                device.completion_time - device.arrival_time for device in self.completed
            )
            waiting = mean(device.waiting_time for device in self.completed)
        return {
            "arrival_gap_min": self.arrival_gap,
            "duration_min": duration,
            "arrived": self.arrived,
            "completed": finished,
            "remaining": self.arrived - finished,
            "throughput_per_hour": finished / duration * 60,
            "avg_turnaround_min": turnaround,
            "avg_wait_min": waiting,
            "arm_utilization_pct": self.arm.time_busy() / duration * 100,
            "charger_utilization_pct": charger_time / (len(self.chargers) * duration) * 100,
            "bench_utilization_pct": bench_time / (len(self.test_grid.benches) * duration) * 100,
            "test_starts_checked": self.test_starts_checked,
            "safety_violations": self.safety_violations,
        }


def run_simulation(minutes, arrival_gap, seed, show_events=False):
    env = simpy.Environment()
    controller = Controller(env, random.Random(seed), arrival_gap, show_events)
    env.process(controller.arrivals())
    env.run(until=minutes)
    return {"seed": seed, **controller.results()}


def show_results(results):
    print(f"\nSimulation summary ({results['duration_min']:g} minutes)")
    print(f"Arrived: {results['arrived']}")
    print(f"Completed: {results['completed']}")
    print(f"Still in the factory: {results['remaining']}")
    print(f"Throughput: {results['throughput_per_hour']:.2f} devices/hour")
    for label, metric in (
        ("Average turnaround time", "avg_turnaround_min"),
        ("Average waiting time", "avg_wait_min"),
    ):
        value = results[metric]
        if value is None:
            print(f"{label}: N/A")
        else:
            print(f"{label}: {value:.2f} min")
    print(f"Arm utilization: {results['arm_utilization_pct']:.1f}%")
    print(f"Charging bay utilization: {results['charger_utilization_pct']:.1f}%")
    print(f"Test bench utilization: {results['bench_utilization_pct']:.1f}%")
    print(f"Test starts checked: {results['test_starts_checked']}")
    print(f"Safety violations: {results['safety_violations']}")


def run_experiments(minutes, csv_path):
    import pandas as pd

    runs = []
    for arrival_gap in (8, 4):
        for seed in range(42, 52):
            runs.append(run_simulation(minutes, arrival_gap, seed))

    data = pd.DataFrame(runs)
    data.to_csv(csv_path, index=False)
    summary = data.groupby("arrival_gap_min", sort=False).agg(
        arrivals=("arrived", "mean"),
        completed=("completed", "mean"),
        remaining=("remaining", "mean"),
        throughput_per_hour=("throughput_per_hour", "mean"),
        avg_turnaround_min=("avg_turnaround_min", "mean"),
        avg_wait_min=("avg_wait_min", "mean"),
        arm_utilization_pct=("arm_utilization_pct", "mean"),
        charger_utilization_pct=("charger_utilization_pct", "mean"),
        bench_utilization_pct=("bench_utilization_pct", "mean"),
        test_starts_checked=("test_starts_checked", "sum"),
        safety_violations=("safety_violations", "sum"),
    )
    print(summary.T.round(2).to_string())
    print(f"\nSaved {len(data)} runs to {csv_path}")


def main():
    parser = argparse.ArgumentParser(description="Simulate a factory with one robotic arm.")
    parser.add_argument("--minutes", type=float, default=480, help="Length of the run")
    parser.add_argument("--arrival-gap", type=float, default=8, help="Mean minutes between arrivals")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    parser.add_argument("--quiet", action="store_true", help="Print the summary only")
    parser.add_argument("--experiment", action="store_true", help="Compare 8- and 4-minute gaps")
    parser.add_argument("--csv", default="experiment_results.csv", help="Experiment output file")
    args = parser.parse_args()

    if not 0 < args.minutes < float("inf") or not 0 < args.arrival_gap < float("inf"):
        parser.error("Minutes and arrival gap must be positive and finite.")

    if args.experiment:
        run_experiments(args.minutes, args.csv)
    else:
        results = run_simulation(args.minutes, args.arrival_gap, args.seed, not args.quiet)
        show_results(results)


if __name__ == "__main__":
    main()
