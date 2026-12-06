"""Run an isolated demonstration of the Stage 3 grievance manager.

Run from the project directory with ``python -m govt_portal.demo_stage3``.
All generated files live in a temporary directory that is removed on exit.
"""

import tempfile
from pathlib import Path

from .exceptions import InvalidStatusTransitionError, RecordNotFoundError
from .grievances import GrievanceManager
from .storage import TextLog, create_repositories, seed_sample_data


def _print_heading(step: int, title: str) -> None:
    """Print a clearly separated step heading."""
    print(f"\nSTEP {step}: {title}")
    print("-" * (len(title) + 10))


def main() -> None:
    """Run all grievance workflow examples using temporary sample data."""
    with tempfile.TemporaryDirectory(prefix="govt_portal_stage3_") as temporary_dir:
        data_dir = Path(temporary_dir)
        seed_sample_data(data_dir)
        repositories = create_repositories(data_dir)

        # Leave non-open sample history intact, but isolate this demo's queue.
        for grievance in repositories.grievances.list():
            if grievance.status == "Open":
                repositories.grievances.delete(grievance.reference)

        log = TextLog(data_dir / "activity_log.txt")
        manager = GrievanceManager(
            repositories.grievances,
            repositories.citizens,
            log,
        )

        _print_heading(1, "Submitting five grievances")
        submissions = [
            ("Low", "Suggestion for improving the local service."),
            ("Critical", "Emergency support is needed immediately."),
            ("Medium", "Please review this general service concern."),
            ("High", "My requested service has been delayed."),
            ("Critical", "There is a fire emergency at the facility."),
        ]
        submitted = []
        for priority, description in submissions:
            grievance = manager.submit(
                citizen_id="CIT00000001",
                department="Health",
                category="Service",
                description=description,
                priority=priority,
            )
            submitted.append(grievance)
            print(f"{priority}: {grievance.reference}")

        _print_heading(2, "Queue in processing order and counts")
        queue = manager.peek_queue(limit=5)
        for position, grievance in enumerate(queue, start=1):
            print(
                f"{position}. {grievance.priority} - {grievance.reference} "
                f"({grievance.description})"
            )
        print("Counts per priority:")
        for priority, count in manager.queue_counts().items():
            print(f"  {priority}: {count}")

        _print_heading(3, "Processing in priority order")
        processed = []
        for call_number in range(1, 6):
            grievance = manager.next_grievance()
            if grievance is None:
                print(f"Call {call_number}: no grievance available.")
                continue
            processed.append(grievance)
            print(
                f"Call {call_number}: {grievance.priority} "
                f"{grievance.reference} -> {grievance.status}"
            )

        _print_heading(4, "Resolving and closing a grievance")
        resolved = manager.resolve(
            processed[0].reference,
            "The health service issue has been addressed.",
        )
        print(f"After resolve: {resolved.reference} is {resolved.status}.")
        closed = manager.close(resolved.reference)
        print(f"After close: {closed.reference} is {closed.status}.")

        _print_heading(5, "Showing friendly validation errors")
        try:
            manager.close(processed[1].reference)
        except InvalidStatusTransitionError as error:
            print(f"Invalid status jump: {error}")

        try:
            manager.submit(
                citizen_id="CIT99999999",
                department="Health",
                category="Service",
                description="This citizen does not exist.",
                priority="Medium",
            )
        except RecordNotFoundError as error:
            print(f"Unknown citizen: {error}")

        _print_heading(6, "Last 10 activity log lines")
        log_path = data_dir / "activity_log.txt"
        lines = log_path.read_text(encoding="utf-8").splitlines()
        for line in lines[-10:]:
            print(line)


if __name__ == "__main__":
    main()
