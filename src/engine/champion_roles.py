"""Transparent, editable public League of Legends champion-role priors.

Purely general public game knowledge (no GRID proprietary data).
Weights represent approximate relative role likelihoods and sum to ~1.0
across {TOP, JUNGLE, MID, BOT, SUPPORT}. Used by `roles.infer_player_role_profiles`
because GRID LoL payloads ship with empty `roles: []` arrays.
"""

from __future__ import annotations

ROLES: tuple[str, ...] = ("TOP", "JUNGLE", "MID", "BOT", "SUPPORT")

CHAMPION_ROLE_PRIORS: dict[str, dict[str, float]] = {
    # TOP / Flex
    "Aatrox": {"TOP": 0.95, "MID": 0.05},
    "Ambessa": {"TOP": 0.85, "MID": 0.15},
    "Camille": {"TOP": 0.90, "SUPPORT": 0.10},
    "Cho'Gath": {"TOP": 0.85, "MID": 0.15},
    "Gnar": {"TOP": 1.00},
    "Gragas": {"TOP": 0.55, "JUNGLE": 0.25, "MID": 0.20},
    "Gwen": {"TOP": 0.90, "JUNGLE": 0.10},
    "Jax": {"TOP": 0.90, "JUNGLE": 0.10},
    "Jayce": {"TOP": 0.60, "MID": 0.40},
    "K'Sante": {"TOP": 0.95, "MID": 0.05},
    "Malphite": {"TOP": 0.90, "MID": 0.05, "SUPPORT": 0.05},
    "Ornn": {"TOP": 0.95, "SUPPORT": 0.05},
    "Renekton": {"TOP": 0.95, "MID": 0.05},
    "Rumble": {"TOP": 0.80, "MID": 0.20},
    "Sion": {"TOP": 0.95, "MID": 0.05},
    "Yorick": {"TOP": 1.00},
    # JUNGLE / Flex
    "Amumu": {"JUNGLE": 0.70, "SUPPORT": 0.30},
    "Jarvan IV": {"JUNGLE": 0.95, "TOP": 0.05},
    "Lee Sin": {"JUNGLE": 0.95, "TOP": 0.05},
    "Lillia": {"JUNGLE": 0.95, "TOP": 0.05},
    "Maokai": {"JUNGLE": 0.55, "SUPPORT": 0.35, "TOP": 0.10},
    "Naafiri": {"JUNGLE": 0.60, "MID": 0.40},
    "Nidalee": {"JUNGLE": 1.00},
    "Nocturne": {"JUNGLE": 0.95, "MID": 0.05},
    "Pantheon": {"JUNGLE": 0.45, "SUPPORT": 0.30, "MID": 0.15, "TOP": 0.10},
    "Poppy": {"JUNGLE": 0.45, "SUPPORT": 0.35, "TOP": 0.20},
    "Sejuani": {"JUNGLE": 0.85, "TOP": 0.15},
    "Skarner": {"JUNGLE": 0.90, "TOP": 0.10},
    "Trundle": {"JUNGLE": 0.85, "TOP": 0.15},
    "Vi": {"JUNGLE": 0.95, "MID": 0.05},
    "Viego": {"JUNGLE": 1.00},
    "Wukong": {"JUNGLE": 0.85, "TOP": 0.15},
    "Xin Zhao": {"JUNGLE": 1.00},
    # MID / Flex
    "Ahri": {"MID": 1.00},
    "Akali": {"MID": 0.85, "TOP": 0.15},
    "Annie": {"MID": 0.80, "SUPPORT": 0.20},
    "Aurora": {"MID": 0.70, "TOP": 0.30},
    "Azir": {"MID": 1.00},
    "Galio": {"MID": 0.80, "SUPPORT": 0.20},
    "Hwei": {"MID": 0.80, "SUPPORT": 0.15, "BOT": 0.05},
    "LeBlanc": {"MID": 0.95, "SUPPORT": 0.05},
    "Orianna": {"MID": 1.00},
    "Ryze": {"MID": 0.95, "TOP": 0.05},
    "Sylas": {"MID": 0.80, "TOP": 0.15, "JUNGLE": 0.05},
    "Syndra": {"MID": 1.00},
    "Taliyah": {"MID": 0.75, "JUNGLE": 0.25},
    "Tristana": {"MID": 0.50, "BOT": 0.50},
    "Twisted Fate": {"MID": 0.90, "TOP": 0.10},
    "Viktor": {"MID": 1.00},
    "Yasuo": {"MID": 0.85, "TOP": 0.10, "BOT": 0.05},
    "Yone": {"MID": 0.60, "TOP": 0.40},
    "Zed": {"MID": 0.85, "JUNGLE": 0.15},
    "Zilean": {"MID": 0.55, "SUPPORT": 0.45},
    "Zoe": {"MID": 1.00},
    # BOT / Flex
    "Aphelios": {"BOT": 1.00},
    "Ashe": {"BOT": 0.80, "SUPPORT": 0.20},
    "Caitlyn": {"BOT": 1.00},
    "Corki": {"BOT": 0.65, "MID": 0.35},
    "Ezreal": {"BOT": 1.00},
    "Jhin": {"BOT": 1.00},
    "Jinx": {"BOT": 1.00},
    "Kai'Sa": {"BOT": 1.00},
    "Kalista": {"BOT": 0.95, "TOP": 0.05},
    "Lucian": {"BOT": 0.75, "MID": 0.25},
    "Miss Fortune": {"BOT": 0.95, "SUPPORT": 0.05},
    "Samira": {"BOT": 1.00},
    "Senna": {"BOT": 0.60, "SUPPORT": 0.40},
    "Sivir": {"BOT": 1.00},
    "Smolder": {"BOT": 0.65, "MID": 0.30, "TOP": 0.05},
    "Varus": {"BOT": 0.95, "MID": 0.05},
    "Xayah": {"BOT": 1.00},
    "Zeri": {"BOT": 1.00},
    # SUPPORT / Flex
    "Alistar": {"SUPPORT": 1.00},
    "Bard": {"SUPPORT": 1.00},
    "Braum": {"SUPPORT": 1.00},
    "Karma": {"SUPPORT": 0.70, "MID": 0.25, "TOP": 0.05},
    "Leona": {"SUPPORT": 1.00},
    "Lulu": {"SUPPORT": 0.95, "MID": 0.05},
    "Nami": {"SUPPORT": 1.00},
    "Nautilus": {"SUPPORT": 0.95, "MID": 0.05},
    "Neeko": {"SUPPORT": 0.60, "MID": 0.40},
    "Pyke": {"SUPPORT": 1.00},
    "Rakan": {"SUPPORT": 1.00},
    "Rell": {"SUPPORT": 0.95, "JUNGLE": 0.05},
    "Renata Glasc": {"SUPPORT": 1.00},
    "Seraphine": {"SUPPORT": 0.60, "BOT": 0.30, "MID": 0.10},
    "Thresh": {"SUPPORT": 1.00},
    "Yuumi": {"SUPPORT": 1.00},
}


def get_champion_role_priors(champion: str) -> dict[str, float]:
    """Return role weight distribution for a champion (empty dict if unknown)."""
    return dict(CHAMPION_ROLE_PRIORS.get(champion, {}))
