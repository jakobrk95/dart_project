"""Seed the players table with known PDC players.

Run once to pre-populate names so that Kambi/Flashscore names can be matched.
Usage:
    python main.py seed-players
"""

from __future__ import annotations

import structlog

log = structlog.get_logger()

# Top PDC players — extend as needed
KNOWN_PLAYERS = [
    {"name": "Luke Littler", "nationality": "England", "pdc_ranking": 1},
    {"name": "Luke Humphries", "nationality": "England", "pdc_ranking": 2},
    {"name": "Michael van Gerwen", "nationality": "Netherlands", "pdc_ranking": 3},
    {"name": "Gerwyn Price", "nationality": "Wales", "pdc_ranking": 4},
    {"name": "Peter Wright", "nationality": "Scotland", "pdc_ranking": 5},
    {"name": "Jonny Clayton", "nationality": "Wales", "pdc_ranking": 6},
    {"name": "Damon Heta", "nationality": "Australia", "pdc_ranking": 7},
    {"name": "Nathan Aspinall", "nationality": "England", "pdc_ranking": 8},
    {"name": "Danny Noppert", "nationality": "Netherlands", "pdc_ranking": 9},
    {"name": "Rob Cross", "nationality": "England", "pdc_ranking": 10},
    {"name": "Chris Dobey", "nationality": "England", "pdc_ranking": 11},
    {"name": "Brendan Dolan", "nationality": "Northern Ireland", "pdc_ranking": 12},
    {"name": "Gary Anderson", "nationality": "Scotland", "pdc_ranking": 13},
    {"name": "Stephen Bunting", "nationality": "England", "pdc_ranking": 14},
    {"name": "Dimitri Van den Bergh", "nationality": "Belgium", "pdc_ranking": 15},
    {"name": "James Wade", "nationality": "England", "pdc_ranking": 16},
    {"name": "Andrew Gilding", "nationality": "England", "pdc_ranking": 17},
    {"name": "Ricardo Pietreczko", "nationality": "Germany", "pdc_ranking": 18},
    {"name": "Martin Schindler", "nationality": "Germany", "pdc_ranking": 19},
    {"name": "Gian van Veen", "nationality": "Netherlands", "pdc_ranking": 20},
]


def run(session) -> None:
    from dart.db.models import Player

    inserted = 0
    updated = 0
    for data in KNOWN_PLAYERS:
        player = session.query(Player).filter_by(name=data["name"]).first()
        if player is None:
            player = Player(**data)
            session.add(player)
            inserted += 1
        else:
            player.nationality = data.get("nationality", player.nationality)
            player.pdc_ranking = data.get("pdc_ranking", player.pdc_ranking)
            updated += 1

    session.commit()
    log.info("seed_players complete", inserted=inserted, updated=updated)
