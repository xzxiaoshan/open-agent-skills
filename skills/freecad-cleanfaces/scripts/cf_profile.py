# -*- coding: utf-8 -*-
"""Extract the planar profile loops of a faceted 2.5D mesh and its side bands.

A profile edge at level z is a mesh edge whose end points both lie on z and
whose two adjacent facets are not coplanar, so triangulation diagonals inside
a flat region are left out.  A side band is a connected set of non-horizontal
facets; each band runs from one profile loop up to the next one, whatever
intermediate vertices the tessellator scattered over it.

A level is clean when every vertex of its profile edges has exactly two
neighbours; then the edges form closed loops.  Tiny steps or ledges on a
profile (hull fragments, offsets that avoid coplanar faces) branch it or
leave loose ends; the helpers here tell such a level from a clean one.
"""
import math
from collections import Counter, defaultdict
from typing import Any

EPS = 1e-7
Z_KEY_DIGITS = 6
LEVEL_TOL = 1e-6
COPLANAR_DEG = 0.2      # facets meeting under a smaller angle are one flat region (noise is ~0.02 deg)
COPLANAR_DOT = 1.0 - 2.0 * math.sin(math.radians(COPLANAR_DEG) / 2.0) ** 2
HORIZONTAL_TOL = 1e-6   # |normal.z| above 1 - this marks a horizontal facet

MeshTopology = tuple[list[Any], list[tuple[int, int, int]], dict[tuple[int, int], list[int]]]


def unit_normal(p1: Any, p2: Any, p3: Any) -> Any | None:
    """Unit normal of triangle p1-p2-p3, or None when it is degenerate."""
    normal = (p2 - p1).cross(p3 - p1)
    length = normal.Length
    if length <= EPS:
        return None
    return normal.multiply(1.0 / length)


def load_mesh_topology(mesh: Any) -> MeshTopology:
    """Return (points, facets, edge_facets); edge keys are (i, j) with i < j."""
    points, facets = mesh.Topology
    edge_facets: dict[tuple[int, int], list[int]] = defaultdict(list)
    for fi, (ia, ib, ic) in enumerate(facets):
        for a, b in ((ia, ib), (ib, ic), (ic, ia)):
            edge_facets[(a, b) if a < b else (b, a)].append(fi)
    return points, facets, edge_facets


def vertex_levels(points: list[Any]) -> dict[float, list[int]]:
    """Group vertex indices by rounded z."""
    levels: dict[float, list[int]] = defaultdict(list)
    for index, point in enumerate(points):
        levels[round(point.z, Z_KEY_DIGITS)].append(index)
    return levels


def facet_normals(points: list[Any], facets: list[tuple[int, int, int]]) -> list[Any | None]:
    return [unit_normal(points[ia], points[ib], points[ic]) for ia, ib, ic in facets]


def _coplanar(n1: Any | None, n2: Any | None) -> bool:
    if n1 is None or n2 is None:
        return False
    return abs(n1.dot(n2)) >= COPLANAR_DOT


def profile_edges_at_level(
    points: list[Any],
    edge_facets: dict[tuple[int, int], list[int]],
    normals: list[Any | None],
    level: float,
) -> list[tuple[int, int]]:
    """Return the profile edges (undirected vertex index pairs) lying on z == level."""
    edges: list[tuple[int, int]] = []
    for (a, b), fis in edge_facets.items():
        if abs(points[a].z - level) > LEVEL_TOL or abs(points[b].z - level) > LEVEL_TOL:
            continue
        if len(fis) != 2:
            edges.append((a, b))
        elif not _coplanar(normals[fis[0]], normals[fis[1]]):
            edges.append((a, b))
    return edges


def side_components(
    facets: list[tuple[int, int, int]],
    edge_facets: dict[tuple[int, int], list[int]],
    normals: list[Any | None],
) -> list[dict[str, set[Any]]]:
    """Connected bands of non-horizontal facets, each with the set of mesh edges they use."""
    side = {i for i, n in enumerate(normals) if n is not None and abs(n.z) < 1.0 - HORIZONTAL_TOL}
    adjacency: dict[int, list[int]] = defaultdict(list)
    for fis in edge_facets.values():
        members = [f for f in fis if f in side]
        if len(members) == 2:
            adjacency[members[0]].append(members[1])
            adjacency[members[1]].append(members[0])
    bands: list[dict[str, set[Any]]] = []
    seen: set[int] = set()
    for start in sorted(side):
        if start in seen:
            continue
        group: set[int] = {start}
        stack = [start]
        seen.add(start)
        while stack:
            for neighbour in adjacency[stack.pop()]:
                if neighbour not in seen:
                    seen.add(neighbour)
                    group.add(neighbour)
                    stack.append(neighbour)
        edges: set[tuple[int, int]] = set()
        for f in group:
            ia, ib, ic = facets[f]
            for a, b in ((ia, ib), (ib, ic), (ic, ia)):
                edges.add((a, b) if a < b else (b, a))
        bands.append({"facets": group, "edges": edges})
    return bands


def has_odd_vertex(edges: list[tuple[int, int]]) -> bool:
    """True when a vertex of these profile edges has other than two neighbours, so no closed loop can be chained."""
    count: dict[int, int] = {}
    for a, b in edges:
        count[a] = count.get(a, 0) + 1
        count[b] = count.get(b, 0) + 1
    return any(n != 2 for n in count.values())


def edge_components(edges: list[tuple[int, int]]) -> list[list[tuple[int, int]]]:
    """The connected parts of an edge list; on a clean level every part is one closed loop."""
    adjacency: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for edge in edges:
        a, b = edge
        adjacency[a].append(edge)
        adjacency[b].append(edge)
    parts: list[list[tuple[int, int]]] = []
    seen: set[int] = set()
    for start in sorted(adjacency):
        if start in seen:
            continue
        part: set[tuple[int, int]] = set()
        reached = {start}
        stack = [start]
        while stack:
            vertex = stack.pop()
            for a, b in adjacency[vertex]:
                part.add((a, b) if a < b else (b, a))
                other = b if a == vertex else a
                if other not in reached:
                    reached.add(other)
                    stack.append(other)
        seen |= reached
        parts.append(sorted(part))
    return parts


STEPPED_PROFILE = "tiny steps or ledges on the profile cause this"
OPEN_PROFILE = (
    "a row of mesh vertices covers only part of this level (a tessellation ring on a curved face), "
    "coordinates too far from the origin for single precision, or a damaged mesh"
)


def has_branch_point(edges: list[tuple[int, int]]) -> bool:
    """True when a vertex of these profile edges has more than two neighbours: only a step or a ledge does that."""
    count: dict[int, int] = {}
    for a, b in edges:
        count[a] = count.get(a, 0) + 1
        count[b] = count.get(b, 0) + 1
    return any(n > 2 for n in count.values())


def broken_profile_text(points: list[Any], level: float, edges: list[tuple[int, int]], branched: bool) -> str:
    """Why the profile part on one level is not a closed loop, and where: the level and one offending vertex.

    `branched` says whether some broken part of the whole mesh has a branch point.  A step or a ledge
    leaves loose ends on its neighbouring levels too, so every broken part gets the same explanation as
    soon as there is a branch anywhere.
    """
    neighbours: dict[int, set[int]] = defaultdict(set)
    for a, b in edges:
        neighbours[a].add(b)
        neighbours[b].add(a)
    odd = {vertex: len(near) for vertex, near in neighbours.items() if len(near) != 2}
    by_degree = Counter(odd.values())
    counts = ["%d with %d" % (n, degree) for degree, n in sorted(by_degree.items())]
    if counts:  # the first entry names what is counted: "2 vertices with 1 profile edge, 36 with 3"
        degree, n = min(by_degree.items())
        counts[0] = "%s with %s" % (_count(n, "vertex", "vertices"), _count(degree, "profile edge", "profile edges"))
    where = points[min(odd)]
    cause = STEPPED_PROFILE if branched else OPEN_PROFILE
    return (
        "z=%.6g: the profile is not a closed loop: %s (exactly 2 expected at every vertex), "
        "the first at (%.3f, %.3f); %s" % (level, ", ".join(counts), where.x, where.y, cause)
    )


def _count(n: int, singular: str, plural: str) -> str:
    return "%d %s" % (n, singular if n == 1 else plural)


def lies_on_flat_face(
    loop: list[int], edge_facets: dict[tuple[int, int], list[int]], normals: list[Any | None]
) -> bool:
    """True when an edge of the loop borders a horizontal facet: the loop is the rim of a flat face."""
    count = len(loop)
    for k in range(count):
        a, b = loop[k], loop[(k + 1) % count]
        for f in edge_facets.get((a, b) if a < b else (b, a), ()):
            if normals[f] is not None and abs(normals[f].z) > 1.0 - HORIZONTAL_TOL:
                return True
    return False


def chain_loops(edges: list[tuple[int, int]]) -> list[list[int]]:
    """Chain undirected edges into closed loops (lists of vertex indices)."""
    adjacency: dict[int, list[int]] = defaultdict(list)
    unused: set[tuple[int, int]] = set()
    for a, b in edges:
        adjacency[a].append(b)
        adjacency[b].append(a)
        unused.add((a, b) if a < b else (b, a))
    for vertex, neighbours in adjacency.items():
        if len(neighbours) != 2:
            raise ValueError(
                "vertex %d has %d profile neighbours (expected 2); the mesh is not a clean 2.5D solid"
                % (vertex, len(neighbours))
            )
    loops: list[list[int]] = []
    while unused:
        a, b = unused.pop()
        loop = [a, b]
        prev, cur = a, b
        while True:
            nxt = adjacency[cur][0] if adjacency[cur][0] != prev else adjacency[cur][1]
            unused.discard((cur, nxt) if cur < nxt else (nxt, cur))
            if nxt == loop[0]:
                break
            loop.append(nxt)
            prev, cur = cur, nxt
        loops.append(loop)
    return loops


def loop_signed_area(points: list[Any], loop: list[int]) -> float:
    """Signed area of the closed polygon (positive when walked counter-clockwise)."""
    area = 0.0
    count = len(loop)
    for k in range(count):
        p = points[loop[k]]
        q = points[loop[(k + 1) % count]]
        area += p.x * q.y - q.x * p.y
    return area / 2.0
