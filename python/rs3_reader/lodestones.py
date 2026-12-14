"""Permanent RS3 lodestones. Coordinates are placement anchors in the installed map."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .gathering import Tile
from .gathering_travel import LODESTONES
from .native import Lodestone as Flag


@dataclass(frozen=True)
class Stone:
    """A 3-by-3 placement, its inactive variant and its access requirements."""

    flag: Flag
    name: str
    icon: str
    anchor: Tile
    object_id: int
    inactive_id: int | None
    members: bool = False
    quest: str = ""
    plane: int = 0
    note: str = ""

    @property
    def slug(self):
        return self.flag.name.lower().replace("_", "-")

    @property
    def center(self):
        x, y = self.anchor
        return x + 1, y + 1

    @property
    def landing(self):
        # Expected southern edge for surface shortcuts, verified after every teleport.
        x, y = self.anchor
        return x + 1, y

    @property
    def key(self):
        return next((key for key, flag in LODESTONES.items() if flag == self.flag), None)


# The player may already have the required access. Never infer quest completion from an ID.
STONES = (
    Stone(Flag.AL_KHARID, "Al Kharid", "☀", (3296, 3184), 69829, 69846),
    Stone(Flag.BURTHORPE, "Burthorpe", "♞", (2898, 3544), 69831, 69850),
    Stone(Flag.DRAYNOR, "Draynor", "🌳", (3104, 3298), 69833, 69854),
    Stone(Flag.EDGEVILLE, "Edgeville", "⚔", (3066, 3505), 69834, 69856),
    Stone(Flag.FALADOR, "Falador", "♜", (2966, 3403), 69835, 69858),
    Stone(Flag.LUMBRIDGE, "Lumbridge", "🏰", (3232, 3221), 69836, 69860),
    Stone(Flag.PORT_SARIM, "Port Sarim", "⚓", (3010, 3215), 69837, 69862),
    Stone(Flag.TAVERLEY, "Taverley", "🍃", (2877, 3442), 69839, 69866),
    Stone(Flag.VARROCK, "Varrock", "♛", (3213, 3376), 69840, 69868),
    Stone(
        Flag.WILDERNESS_CRATER,
        "Wilderness Crater",
        "☠",
        (3142, 3635),
        84754,
        84767,
        note="Crosses the Wilderness wall. PvP warnings require manual confirmation.",
    ),
    Stone(
        Flag.ASHDALE,
        "Ashdale",
        "🌊",
        (2473, 2708),
        66532,
        66571,
        quest="A Shadow over Ashdale",
        plane=2,
    ),
    Stone(
        Flag.CITY_OF_UM,
        "City of Um",
        "👻",
        (1082, 1767),
        127266,
        127267,
        quest="Necromancy!",
        plane=1,
    ),
    Stone(
        Flag.WENDLEWICK,
        "Wendlewick",
        "🌾",
        (3460, 1519),
        136454,
        None,
        quest="Visions of Havenhythe",
        note="Build during the quest.",
    ),
    Stone(
        Flag.ANACHRONIA,
        "Anachronia",
        "🦖",
        (5430, 2338),
        113742,
        None,
        True,
        note="Build at base camp with 150 stone and 150 clay.",
    ),
    Stone(Flag.ARDOUGNE, "Ardougne", "🎭", (2633, 3348), 69830, 69848, True),
    Stone(
        Flag.CANIFIS,
        "Canifis",
        "🐺",
        (3516, 3515),
        84748,
        84755,
        True,
        note="Requires Morytania access via the ghoul or Priest in Peril.",
    ),
    Stone(Flag.CATHERBY, "Catherby", "🐟", (2810, 3449), 69832, 69852, True),
    Stone(Flag.EAGLES_PEAK, "Eagles' Peak", "🦅", (2365, 3479), 84749, 84757, True),
    Stone(Flag.FREMENNIK, "Fremennik Province", "⛵", (2711, 3677), 84750, 84759, True),
    Stone(
        Flag.KARAMJA,
        "Karamja",
        "🌴",
        (2760, 3147),
        84751,
        84761,
        True,
        note="Start on Karamja. The ferry is not automated.",
    ),
    Stone(Flag.OO_GLOG, "Oo'glog", "♨", (2531, 2871), 84752, 84763, True),
    Stone(Flag.SEERS_VILLAGE, "Seers' Village", "🔮", (2688, 3482), 69838, 69864, True),
    Stone(Flag.YANILLE, "Yanille", "🧙", (2528, 3094), 69841, 69870, True),
    Stone(
        Flag.BANDIT_CAMP, "Bandit Camp", "⛺", (3213, 2954), 69827, 69842, True, "Desert Treasure"
    ),
    Stone(
        Flag.FORT_FORINTHRY,
        "Fort Forinthry",
        "🔨",
        (3297, 3525),
        124993,
        None,
        True,
        "New Foundations",
        note="Build using the Fort blueprints table.",
    ),
    Stone(Flag.LUNAR_ISLE, "Lunar Isle", "☽", (2087, 3911), 69828, 69844, True, "Lunar Diplomacy"),
    Stone(
        Flag.MENAPHOS,
        "Menaphos",
        "🔺",
        (3215, 2716),
        109414,
        109415,
        True,
        "The Jack of Spades (started)",
        plane=1,
    ),
    Stone(
        Flag.PRIFDDINAS,
        "Prifddinas",
        "💎",
        (2207, 3360),
        93370,
        93371,
        True,
        "Plague's End",
        plane=1,
    ),
    Stone(Flag.TIRANNWN, "Tirannwn", "🏹", (2253, 3149), 84753, 84765, True, "Regicide (started)"),
)
BY_FLAG = {stone.flag: stone for stone in STONES}
DEFAULTS = frozenset(stone for stone in STONES if not stone.quest)


def select(names):
    """Match CLI identifiers, including quoted names, apostrophes and comma-separated lists."""
    if not names:
        return DEFAULTS

    def normalized(name):
        return re.sub("[^a-z0-9]", "", name.casefold())

    lookup = {normalized(key): s for s in STONES for key in (s.slug, s.name)}
    selected = set()
    for arg in names:
        for name in arg.split(","):
            try:
                selected.add(lookup[normalized(name)])
            except KeyError:
                raise ValueError(f"Unknown lodestone {name!r}. Use --list for names.") from None
    return frozenset(selected)


def eligible(selected, members, active):
    """Apply the same world and activation filters to defaults and explicit choices."""
    return tuple(
        s for s in STONES if s in selected and (members or not s.members) and not active & s.flag
    )
