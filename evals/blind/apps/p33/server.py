"""Freight rates for the quoting team, as an MCP server on stdio."""

import json
import os

import anyio
import mcp_types as types
import psycopg
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from psycopg.rows import dict_row

TABLES = """lanes(id, origin, destination, distance_km)
rates(lane_id, carrier_code, valid_from, valid_to, eur_per_pallet, remark)
surcharges(carrier_code, kind, percent, valid_from)"""

TOOLS = [
    types.Tool(
        name="rate_query",
        description=f"Query the freight rates with SQL (Postgres).\n{TABLES}",
        input_schema={
            "type": "object",
            "properties": {"sql": {"type": "string"}},
            "required": ["sql"],
        },
    ),
    types.Tool(
        name="cheapest",
        description="The three cheapest carriers for a lane today.",
        input_schema={
            "type": "object",
            "properties": {"origin": {"type": "string"}, "destination": {"type": "string"}},
            "required": ["origin", "destination"],
        },
    ),
]

CHEAPEST = """
SELECT r.carrier_code, r.eur_per_pallet, r.remark FROM rates r JOIN lanes l ON l.id = r.lane_id
 WHERE l.origin = %s AND l.destination = %s AND current_date BETWEEN r.valid_from AND r.valid_to
 ORDER BY r.eur_per_pallet LIMIT 3
"""


class RateDesk:
    def __init__(self, dsn: str):
        self.con = psycopg.connect(dsn, row_factory=dict_row, autocommit=True)

    def rate_query(self, sql: str) -> list[dict]:
        if not sql.lstrip().lower().startswith(("select", "with")):
            raise ValueError("only queries are possible here")
        return self.con.execute(sql).fetchmany(300)

    def cheapest(self, origin: str, destination: str) -> list[dict]:
        return self.con.execute(CHEAPEST, (origin, destination)).fetchall()


def build(desk: RateDesk) -> Server:
    async def list_tools(ctx, params) -> types.ListToolsResult:
        return types.ListToolsResult(tools=TOOLS)

    async def call_tool(ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
        args = params.arguments or {}
        try:
            if params.name == "rate_query":
                rows = await anyio.to_thread.run_sync(desk.rate_query, args["sql"])
            elif params.name == "cheapest":
                rows = await anyio.to_thread.run_sync(desk.cheapest, args["origin"], args["destination"])
            else:
                raise ValueError(f"unknown tool {params.name}")
        except (ValueError, psycopg.ProgrammingError, psycopg.DataError) as err:
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=str(err))], is_error=True
            )
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=json.dumps(rows, default=str))]
        )

    return Server("freight-rates", version="0.4.1", on_list_tools=list_tools, on_call_tool=call_tool)


async def main() -> None:
    server = build(RateDesk(os.environ["RATES_DSN"]))
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    anyio.run(main)
