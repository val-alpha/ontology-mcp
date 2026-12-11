"""Entry point: run the ontology-mcp stdio server."""

from __future__ import annotations


def main() -> None:
    from ontology_mcp.server import run

    run()


if __name__ == "__main__":
    main()
