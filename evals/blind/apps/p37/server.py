"""Climate of the greenhouses: read the sensors, change set points, water a zone."""

import time
from functools import cache

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from bus import Bus
from zones import ZONES, Zone

WATER_PAUSE = 4 * 3600

server = MCPServer("greenhouse-climate")
last_watered: dict[str, float] = {}
bus = cache(Bus)


def zone(name: str) -> Zone:
    try:
        return ZONES[name]
    except KeyError:
        raise ToolError(f"zones are: {', '.join(ZONES)}") from None


@server.tool()
def climate() -> dict[str, dict]:
    """Last temperature, humidity and soil moisture of every zone."""
    return {name: bus().readings.get(z.topic, {}) | {"crop": z.crop} for name, z in ZONES.items()}


@server.tool()
def set_temperature(zone_name: str, celsius: float) -> str:
    """Set the target temperature of a zone."""
    z = zone(zone_name)
    if not z.coldest <= celsius <= z.warmest:
        raise ToolError(f"{z.crop} need between {z.coldest} and {z.warmest} degrees")
    bus().publish(f"{z.topic}/target", {"celsius": round(celsius, 1)})
    return f"{zone_name} is set to {celsius:.1f} degrees"


@server.tool()
def water(zone_name: str) -> str:
    """Water a zone once, for as long as its crop needs."""
    z = zone(zone_name)
    waited = time.time() - last_watered.get(zone_name, 0)
    if waited < WATER_PAUSE:
        raise ToolError(f"{zone_name} was watered {waited / 60:.0f} minutes ago")
    last_watered[zone_name] = time.time()
    bus().publish(f"{z.topic}/water", {"minutes": z.water_minutes, "at": int(time.time())})
    return f"watering {zone_name} for {z.water_minutes} minutes"


if __name__ == "__main__":
    server.run()
