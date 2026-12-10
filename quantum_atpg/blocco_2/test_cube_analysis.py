from __future__ import annotations

from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from itertools import combinations
from typing import Iterable, Sequence


@dataclass(frozen=True)
class TestCube:
    value: int
    fixed_mask: int
    width: int

    @property
    def dimension(self) -> int:
        return self.width - self.fixed_mask.bit_count()

    @property
    def size(self) -> int:
        return 1 << self.dimension

    def matches(self, assignment: int) -> bool:
        return assignment & self.fixed_mask == self.value

    def pattern(self, input_names: Sequence[str]) -> str:
        if len(input_names) != self.width:
            raise ValueError(
                f"Attesi {self.width} nomi di ingresso, ricevuti {len(input_names)}."
            )
        return "".join(
            "-"
            if not (self.fixed_mask >> index) & 1
            else str((self.value >> index) & 1)
            for index in range(self.width)
        )

    def to_json(self, input_names: Sequence[str]) -> dict[str, object]:
        pattern = self.pattern(input_names)
        return {
            "pattern": pattern,
            "dimension": self.dimension,
            "size": self.size,
            "dont_care_inputs": [
                input_names[index]
                for index, value in enumerate(pattern)
                if value == "-"
            ],
        }


def enumerate_test_cubes(
    n_variables: int,
    solution_assignments: Iterable[int],
) -> list[TestCube]:
    """Return all maximal cubes whose complete expansion is in the solution set."""

    if not isinstance(n_variables, int) or isinstance(n_variables, bool):
        raise TypeError("n_variables deve essere un intero.")
    if n_variables < 1:
        raise ValueError("n_variables deve essere positivo.")

    limit = 1 << n_variables
    solutions = set(solution_assignments)
    if any(
        not isinstance(value, int)
        or isinstance(value, bool)
        or value < 0
        or value >= limit
        for value in solutions
    ):
        raise ValueError(
            f"Ogni assegnamento deve appartenere all'intervallo [0, {limit - 1}]."
        )
    if not solutions:
        return []

    full_mask = limit - 1
    current = {(value, full_mask) for value in solutions}
    prime_cubes: set[tuple[int, int]] = set()

    while current:
        used: set[tuple[int, int]] = set()
        combined: set[tuple[int, int]] = set()

        for value, fixed_mask in current:
            bits = fixed_mask
            while bits:
                bit = bits & -bits
                sibling = (value ^ bit, fixed_mask)
                if sibling in current:
                    used.add((value, fixed_mask))
                    used.add(sibling)
                    new_mask = fixed_mask ^ bit
                    combined.add((value & new_mask, new_mask))
                bits ^= bit

        prime_cubes.update(current - used)
        current = combined

    cubes = [
        TestCube(value, fixed_mask, n_variables)
        for value, fixed_mask in prime_cubes
    ]
    cubes.sort(key=lambda cube: (cube.dimension, cube.pattern(("",) * n_variables)))

    covered = {
        assignment
        for assignment in solutions
        if any(cube.matches(assignment) for cube in cubes)
    }
    if covered != solutions:
        raise AssertionError("I cubi massimali non coprono tutte le soluzioni.")

    return cubes


def analyze_solution_geometry(
    n_variables: int,
    solution_assignments: Iterable[int],
    cubes: Sequence[TestCube],
) -> dict[str, object]:
    """Measure undirected Hamming adjacency between solutions and test cubes."""

    solutions = set(solution_assignments)
    solution_edges: list[tuple[int, int]] = []
    degrees = {assignment: 0 for assignment in solutions}

    for assignment in solutions:
        for bit in range(n_variables):
            neighbor = assignment ^ (1 << bit)
            if neighbor in solutions and assignment < neighbor:
                solution_edges.append((assignment, neighbor))
                degrees[assignment] += 1
                degrees[neighbor] += 1

    components = 0
    remaining = set(solutions)
    while remaining:
        components += 1
        queue = deque([remaining.pop()])
        while queue:
            assignment = queue.popleft()
            for bit in range(n_variables):
                neighbor = assignment ^ (1 << bit)
                if neighbor in remaining:
                    remaining.remove(neighbor)
                    queue.append(neighbor)

    cube_membership: dict[int, list[int]] = defaultdict(list)
    for cube_index, cube in enumerate(cubes):
        for assignment in solutions:
            if cube.matches(assignment):
                cube_membership[assignment].append(cube_index)

    overlapping_cube_pairs: set[tuple[int, int]] = set()
    adjacent_cube_pairs: set[tuple[int, int]] = set()
    for members in cube_membership.values():
        overlapping_cube_pairs.update(combinations(members, 2))
    for left, right in solution_edges:
        for left_cube in cube_membership[left]:
            for right_cube in cube_membership[right]:
                if left_cube != right_cube:
                    adjacent_cube_pairs.add(
                        tuple(sorted((left_cube, right_cube)))
                    )

    dimension_counts = Counter(cube.dimension for cube in cubes)
    degree_counts = Counter(degrees.values())
    return {
        "solution_graph": {
            "vertices": len(solutions),
            "undirected_edges": len(solution_edges),
            "connected_components": components,
            "isolated_vertices": sum(value == 0 for value in degrees.values()),
            "average_degree": (
                sum(degrees.values()) / len(degrees) if degrees else 0.0
            ),
            "degree_distribution": {
                str(degree): count
                for degree, count in sorted(degree_counts.items())
            },
        },
        "test_cubes": {
            "maximal_cube_count": len(cubes),
            "dimension_distribution": {
                str(dimension): count
                for dimension, count in sorted(dimension_counts.items())
            },
            "overlapping_cube_pairs": len(overlapping_cube_pairs),
            "adjacent_cube_pairs": len(adjacent_cube_pairs),
        },
    }
