"""Workshop tools for the chat assistant at the counter of the bike shop."""

import argparse
import logging

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from workshop import Workshop

log = logging.getLogger("counter")


def build(db: str) -> MCPServer:
    shop = Workshop(db)
    server = MCPServer("bike-workshop", version="1.3.0")

    @server.tool(title="Repair ticket")
    def repair_status(ticket_no: int) -> dict:
        """State, planned date and price of a repair."""
        ticket = shop.ticket(ticket_no)
        if ticket is None:
            raise ToolError(f"ticket {ticket_no} does not exist")
        ticket["price"] = f"{ticket.pop('price_cents') / 100:.2f} EUR"
        return ticket

    @server.tool(title="Parts we wait for")
    def waiting_parts() -> list[dict]:
        """Parts on order and how many repairs need them."""
        return shop.waiting_parts()

    @server.tool(title="Ask for a call")
    def request_callback(ticket_no: int) -> str:
        """Note that the customer of this ticket would like a call from the workshop."""
        added = shop.note_callback(ticket_no)
        log.info("callback for ticket %d: %s", ticket_no, "noted" if added else "not added")
        return "Noted, somebody will call this afternoon." if added else "No such ticket, or a call is already planned."

    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="workshop.db")
    parser.add_argument("--port", type=int, default=8040)
    args = parser.parse_args()
    build(args.db).run("streamable-http", host="127.0.0.1", port=args.port)
