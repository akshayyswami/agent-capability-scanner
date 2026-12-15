from dataclasses import dataclass


@dataclass(frozen=True)
class Zone:
    crop: str
    topic: str
    coldest: float
    warmest: float
    water_minutes: int


ZONES = {
    "tomato-north": Zone("tomatoes", "gh/1", 16.0, 26.0, 12),
    "tomato-south": Zone("tomatoes", "gh/2", 16.0, 26.0, 12),
    "lettuce": Zone("lettuce", "gh/3", 8.0, 20.0, 6),
    "seedlings": Zone("seedlings", "gh/4", 18.0, 24.0, 3),
}
