"""Local JS5 terrain and A* walking. No saved routes or screen coordinates.

Format references: skillbert/rsmv a92b8920, mapsquare_tiles_nxt, mapsquare_locations
and locs. Each map searches one plane. Game interaction and arrival checks
remain necessary because the local map cannot account for every live obstacle.
"""

from __future__ import annotations

import heapq
from functools import lru_cache

from .cache_definitions import Archive, ByteReader, DecodeError
from .gathering import distance

SQUARE = 64
SQUARES_PER_ROW = 128
GRID = SQUARE + 2
MAP_ARCHIVE = 5
OBJECT_ARCHIVE = 16
SURFACE_FILE = 5
LOCATIONS_FILE = 0
VISIBLE, BLOCKED, BRIDGE, WATER = 1, 2, 4, 16
FINE_HEIGHT_SCALE = 32
MAX_SEARCH_TILES = 65_536
DIRECTIONS = ((-1, 0), (0, 1), (1, 0), (0, -1))
DIAGONALS = ((-1, 1), (1, 1), (1, -1), (-1, -1))


class RouteUnavailableError(RuntimeError):
    """The search found no usable route from the current tile."""


def _smart(reader):
    first = reader.read_unsigned()
    return first if first < 128 else ((first - 128) << 8) | reader.read_unsigned()


def _surface(data, plane=0):
    reader = ByteReader(data)
    if reader.read_bytes(5) != b"jagx\x01":
        raise DecodeError("Unknown NXT terrain format")
    layers = {}
    while reader.position < len(data):
        layer = reader.read_unsigned()
        if layer > 3 or layer in layers:
            raise DecodeError("Invalid NXT layer")
        grid = []
        for _ in range(GRID * GRID):
            flags = reader.read_unsigned()
            height = reader.read_unsigned(2)
            if flags & VISIBLE:
                if flags & WATER:
                    height = reader.read_unsigned(2)
                if _smart(reader):
                    reader.read_bytes(2)
                overlay = _smart(reader)
                if flags & WATER:
                    _smart(reader)
                if overlay:
                    reader.read_bytes(1)
                    if flags & WATER:
                        _smart(reader)
            grid.append((flags, height))
        layers[layer] = grid
        if layer >= max(plane, 1) and 0 in layers:
            break
    if 0 not in layers:
        raise DecodeError("No surface terrain")
    if not plane:
        return layers[0], layers.get(1)
    if plane not in layers:
        return None, None
    # Upper levels store heights relative to each lower plane.
    return [
        (
            flags,
            height
            + sum(max(0, grid[index][1] - 1) for level, grid in layers.items() if level < plane),
        )
        for index, (flags, height) in enumerate(layers[plane])
    ], None


def _locations(data):
    reader = ByteReader(data)
    object_id = -1
    while True:
        delta = _smart(reader)
        if not delta:
            reader.require_end()
            return
        while delta == 32767:
            object_id += delta
            delta = _smart(reader)
        object_id += delta
        coordinate = 0
        while True:
            step = _smart(reader)
            if not step:
                break
            coordinate += step - 1
            if coordinate >= 4 * SQUARE * SQUARE:
                raise DecodeError("Location outside map square")
            placement = reader.read_unsigned()
            if placement & 128:
                flags = reader.read_unsigned()
                reader.read_bytes(8 * (flags & 1) + 2 * bin(flags >> 1).count("1"))
            yield (
                object_id,
                (coordinate >> 6) & 63,
                coordinate & 63,
                coordinate >> 12,
                (placement >> 2) & 31,
                placement & 3,
            )


def _footprint(data):
    """Read only the ordered shape prefix. Unknown solids remain routing penalties."""
    reader = ByteReader(data)
    width = length = 1
    solid_floor = False
    while reader.position < len(data):
        opcode = reader.read_unsigned()
        if opcode in (14, 15):
            size = reader.read_unsigned()
            if not 1 <= size <= SQUARE:
                raise DecodeError("Invalid location extent")
            if opcode == 14:
                width = size
            else:
                length = size
        elif opcode == 17:
            return None
        elif opcode == 27:
            solid_floor = True
        elif opcode in (19, 28, 29, 39):
            reader.read_bytes(1)
        elif opcode not in (18, 21, 22, 23, 64, 73, 88):
            break
    return width, length, solid_floor


class SurfaceMap:
    """Load only map squares visited by the search, from the local read-only cache."""

    def __init__(self, plane=0):
        if plane not in range(4):
            raise ValueError("Invalid map plane")
        self.plane = plane
        self.maps = Archive(MAP_ARCHIVE)
        self.objects = Archive(OBJECT_ARCHIVE)
        self.squares = set()
        self.heights = {}
        self.bridges = set()
        self.obstacles = set()
        self.walls = set()
        self.footprint = lru_cache(maxsize=4096)(
            lambda identifier: _footprint(self.objects.read_file(identifier, 8))
        )

    def close(self):
        """Close both read-only SQLite connections."""
        self.maps.close()
        self.objects.close()

    def _load(self, sx, sy):
        if not (0 <= sx < SQUARES_PER_ROW and 0 <= sy < 256):
            return
        key = sx + sy * SQUARES_PER_ROW
        if key in self.squares:
            return
        if key not in self.maps.group_files or SURFACE_FILE not in self.maps.group_files[key]:
            self.squares.add(key)
            return
        group = self.maps.read_group(key)
        ground, upper = _surface(group[SURFACE_FILE], self.plane)
        if ground is None:
            self.squares.add(key)
            return
        for x in range(SQUARE):
            for y in range(SQUARE):
                index = (x + 1) * GRID + y + 1
                tile = (sx * SQUARE + x, sy * SQUARE + y)
                bridge = upper and upper[index][0] & BRIDGE
                if bridge:
                    self.bridges.add(tile)
                layer = upper if bridge else ground
                flags = layer[index][0]
                if not flags & VISIBLE or flags & BLOCKED:
                    continue
                corners = (index, index + 1, index + GRID, index + GRID + 1)
                # The upper deck height is relative to the terrain below it.
                total = sum(layer[i][1] for i in corners)
                if bridge:
                    total += sum(max(0, ground[i][1] - 1) for i in corners)
                self.heights[tile] = total * FINE_HEIGHT_SCALE // 4
        for identifier, x, y, plane, kind, rotation in _locations(group.get(LOCATIONS_FILE, b"\0")):
            tile = (sx * SQUARE + x, sy * SQUARE + y)
            if plane != self.plane + int(tile in self.bridges) or 4 <= kind <= 8:
                continue
            shape = self.footprint(identifier)
            if shape is None:
                continue
            width, length, solid_floor = shape
            if kind in (0, 2):
                for turn in range(2 if kind == 2 else 1):
                    dx, dy = DIRECTIONS[(rotation + turn) % 4]
                    other = (tile[0] + dx, tile[1] + dy)
                    self.walls.update(((tile, other), (other, tile)))
            elif 9 <= kind <= 21 or (kind == 22 and solid_floor):
                if rotation % 2:
                    width, length = length, width
                self.obstacles.update(
                    (tile[0] + dx, tile[1] + dy) for dx in range(width) for dy in range(length)
                )
        self.squares.add(key)

    def height(self, tile):
        """Approximate fine height for a potential walking tile, None for blocked terrain."""
        self._load(tile[0] // SQUARE, tile[1] // SQUARE)
        return self.heights.get(tile)

    def neighbors(self, tile):
        """Return plausible moves and costs. Discourage scenery, walls and tight corners."""
        x, y = tile
        for dx, dy in DIRECTIONS + DIAGONALS:
            other = x + dx, y + dy
            if self.height(other) is None:
                continue
            diagonal = bool(dx and dy)
            if diagonal and (self.height((x + dx, y)) is None or self.height((x, y + dy)) is None):
                continue
            cost = 14 if diagonal else 10
            if other in self.obstacles:
                cost += 120
            if (tile, other) in self.walls or (
                diagonal
                and any(
                    edge in self.walls
                    for edge in (
                        (tile, (x + dx, y)),
                        (tile, (x, y + dy)),
                        ((x + dx, y), other),
                        ((x, y + dy), other),
                    )
                )
            ):
                cost += 180
            yield other, cost


def route(surface, start, goal, radius, avoid=frozenset()):
    """Find a low-cost route from the actual player tile to any usable arrival tile."""

    def heuristic(tile):
        dx, dy = (max(0, abs(a - b) - radius) for a, b in zip(tile, goal))
        return 10 * max(dx, dy) + 4 * min(dx, dy)

    queue = [(heuristic(start), 0, start)]
    costs = {start: 0}
    parents = {}
    while queue and len(costs) <= MAX_SEARCH_TILES:
        _, current_cost, current = heapq.heappop(queue)
        if current_cost != costs[current]:
            continue
        if distance(current, goal) <= radius:
            path = []
            while current != start:
                path.append(current)
                current = parents[current]
            return path[::-1]
        for neighbor, cost in surface.neighbors(current):
            if neighbor in avoid:
                continue
            total = current_cost + cost
            if total < costs.get(neighbor, float("inf")):
                parents[neighbor] = current
                costs[neighbor] = total
                heapq.heappush(queue, (total + heuristic(neighbor), total, neighbor))
    raise RouteUnavailableError(f"No surface route found from {start} to {goal}")
