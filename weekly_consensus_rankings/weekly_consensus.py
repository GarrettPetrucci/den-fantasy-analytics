#!/usr/bin/env python3
"""Build saved weekly FantasyPros / Draft Sharks consensus offline.

POS RK averages available valid ranks: FantasyPros ECR, Draft Sharks' corrected
DS Proj points rank. Yahoo is inactive; archived columns remain compatible.
PPR RK averages FantasyPros rankings-page PROJ. FPTS (R2P) and Draft Sharks 3D Proj only.
Archived Yahoo data remains rankings-only and is excluded from current builds.
Missing points stay null; one valid point source is sufficient
by default. All ranks retain precision and use competition ties (1,1,3).
FLEX combines RB/WR/TE by projected-point average; missing points stay unranked.

Default validation requires both active provider files and all six positions,
correct period/scoring/provenance, and unambiguous identities. --allow-partial
explicitly enables historical absent-provider/position rebuilding, with warnings;
invalid existing files still fail. CBS/FFC historical files are left untouched.
Player matching uses position/team/normalized full name, never fuzzy merges.

Output: consensus_rankings.csv, source_comparison.csv, matching_review.csv,
flex_rankings.csv in data/<season>/week_<NN>/. Backups precede replacement;
player-count changes do not prevent replacement. --export-flex-only
continues to support legacy saved consensus without rebuilding its sources.
Run: python weekly_consensus.py --season 2026 --week 1
"""
from __future__ import annotations
import argparse
import csv
import math
import os
import re
import statistics
import sys
import tempfile
import unicodedata
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import urlparse, parse_qs

try:
    from .storage_paths import ROOT, DATA_ROOT
except ImportError:
    from storage_paths import ROOT, DATA_ROOT
try:
    from .source_storage import backup_files, save_json
    from .historical_identity import load_resolutions, resolve_row, load_name_aliases, canonical_name, IdentityError
except ImportError:
    from source_storage import backup_files, save_json
    from historical_identity import load_resolutions, resolve_row, load_name_aliases, canonical_name, IdentityError
POSITIONS = ('QB', 'RB', 'WR', 'TE', 'K', 'DST')
try:
    from . import provider_policy
except ImportError:
    import provider_policy
_SOURCE_FILES = {
    'FantasyPros': 'fantasypros_projections.csv',
    'Draft Sharks': 'draftshark_projections.csv',
    'Yahoo Fantasy': 'yahoo_rankings.csv',
}
SOURCES = {source: _SOURCE_FILES[source] for source in provider_policy.REQUIRED}
ARCHIVED_SOURCES = {source: _SOURCE_FILES[source] for source in provider_policy.INACTIVE}
ALL_SOURCES = {**SOURCES, **ARCHIVED_SOURCES}
POINT_SOURCES = ('FantasyPros', 'Draft Sharks')
NATIVE_RANK = {'FantasyPros': 'FantasyPros Rank', 'Draft Sharks': 'Rank',
               'Yahoo Fantasy': 'Rank'}
WEBSITE_RANK_FIELDS = {'FantasyPros': 'FantasyPros Rank',
                       'Draft Sharks': 'Draft Sharks Rank',
                       'Yahoo Fantasy': 'Yahoo Fantasy Rank'}
ALIASES = {'JAX': 'JAC', 'WSH': 'WAS', 'LVR': 'LV', 'LA': 'LAR'}
# Exact player/position aliases found in the exports. These are not generic
# nickname substitutions and never map unrelated players based on similarity.
PLAYER_ALIASES = {}  # Real-player exceptions stay in the working project.
TEAM_NAMES = dict(zip(
    'ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAC KC LV LAC LAR MIA MIN NE NO NYG NYJ PHI PIT SEA SF TB TEN WAS'.split(),
    ['Arizona Cardinals', 'Atlanta Falcons', 'Baltimore Ravens', 'Buffalo Bills',
     'Carolina Panthers', 'Chicago Bears', 'Cincinnati Bengals', 'Cleveland Browns',
     'Dallas Cowboys', 'Denver Broncos', 'Detroit Lions', 'Green Bay Packers',
     'Houston Texans', 'Indianapolis Colts', 'Jacksonville Jaguars', 'Kansas City Chiefs',
     'Las Vegas Raiders', 'Los Angeles Chargers', 'Los Angeles Rams', 'Miami Dolphins',
     'Minnesota Vikings', 'New England Patriots', 'New Orleans Saints', 'New York Giants',
     'New York Jets', 'Philadelphia Eagles', 'Pittsburgh Steelers', 'Seattle Seahawks',
     'San Francisco 49ers', 'Tampa Bay Buccaneers', 'Tennessee Titans', 'Washington Commanders']))
VALID_TEAMS = set(TEAM_NAMES) | {'FA'}
STATUS = 'Provisional: provider scoring compatibility not verified'
FLEX_POSITIONS = ('RB', 'WR', 'TE')
FLEX_FIELDS = ['FLEX Rank', 'Player Name', 'Position', 'Team',
               'Average Projected PPR Points', 'Season', 'Week']
BASE_FIELDS = ['Rank', 'PPR Rank', 'FLEX Rank', 'Position Rank', 'Average Website Rank',
               'Rank Source Count', 'Draft Sharks Raw Website Rank', 'Draft Sharks Rank Method', 'Player Name', 'Position', 'Team', 'Opponent',
               'Home Away', 'Matchup',
               *WEBSITE_RANK_FIELDS.values(),
               *(source + ' Points' for source in ALL_SOURCES),
               'Average Projected PPR Points', 'Point Source Count', 'Point Sources',
               'Website Count', 'Websites', 'Points Min', 'Points Max', 'Points Range',
               'Points Standard Deviation', 'Eligible', 'Season', 'Week',
               'Average Status', 'FantasyPros Points Included', 'Notes', provider_policy.POLICY_COLUMN]
COMPARISON_FIELDS = list(dict.fromkeys(BASE_FIELDS + [field for source in ALL_SOURCES for field in
    (source + ' Player Name', source + ' Source Rank', source + ' Points Rank',
     source + ' Points', source + ' Points Field', source + ' Updated At',
     source + ' Player ID', source + ' Raw Team', source + ' Raw Opponent',
     source + ' Resolved Team', source + ' Identity Resolution')]))
REVIEW_FIELDS = ['Issue', 'Position', 'Team', 'Player Name', 'Sources',
                 'Possible Match', 'Possible Match Sources', 'Name Similarity']

class ConsensusError(Exception):
    pass


def normalize_name(name):
    name = unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode().lower().strip()
    name = re.sub(r'\b(?:jr|sr|ii|iii|iv|v)\.?\s*$', '', name).strip()
    return re.sub(r'[^a-z0-9]', '', name)


def team_code(value):
    value = str(value or '').strip().upper()
    return ALIASES.get(value, value)


def number(value, label):
    value = str(value if value is not None else '').strip()
    if value in {'', '-', '--', 'N/A'}:
        return None
    try:
        result = Decimal(value.replace(',', ''))
    except InvalidOperation as exc:
        raise ConsensusError(f'{label}: invalid number {value!r}.') from exc
    if not result.is_finite():
        raise ConsensusError(f'{label}: nonfinite number.')
    return result


def integer(value, label):
    n = number(value, label)
    if n is None or n != n.to_integral_value():
        raise ConsensusError(f'{label}: expected an integer.')
    return int(n)


def csv_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as file:
        reader = csv.DictReader(file)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ConsensusError(f'{path.name}: missing or duplicate headers.')
        rows = list(reader)
    if not rows:
        raise ConsensusError(f'{path.name}: empty CSV.')
    return rows


def load_aliases(path):
    aliases = {}
    if path is None:
        return aliases
    for row in csv_rows(path):
        required = ['Source', 'Player Name', 'Position', 'Team', 'Canonical Name']
        if any(not row.get(k, '').strip() for k in required):
            raise ConsensusError('Alias CSV requires: ' + ', '.join(required))
        source = row['Source'].strip()
        position = row['Position'].strip().upper()
        team = team_code(row['Team'])
        if source not in ALL_SOURCES or position not in POSITIONS or team not in VALID_TEAMS:
            raise ConsensusError('Invalid source, position or team in alias CSV.')
        key = (source, position, team, normalize_name(row['Player Name']))
        if key in aliases:
            raise ConsensusError('Duplicate alias mapping.')
        canonical = row['Canonical Name'].strip()
        if not normalize_name(canonical):
            raise ConsensusError('Canonical alias name cannot be empty.')
        aliases[key] = canonical
    return aliases


def load_sources(input_dir, season, week, aliases, allow_partial=False, identity_path=None, *, historical=False,
                 report_missing=True):
    try:
        resolutions = load_resolutions(season, week, identity_path)
        id_aliases = load_name_aliases()
    except (IdentityError, ValueError, OSError) as exc:
        raise ConsensusError(str(exc)) from exc
    source_files = ALL_SOURCES if historical else SOURCES
    missing = [filename for filename in source_files.values() if not (input_dir / filename).is_file()]
    if missing and not allow_partial:
        raise ConsensusError('Run the collectors first. Missing: ' + ', '.join(missing))
    groups, teams_by_name = defaultdict(dict), defaultdict(set)
    for source, filename in source_files.items():
        if not (input_dir / filename).is_file():
            if report_missing:
                print(f'PARTIAL: {source} missing for {season} Week {week}.')
            continue
        rows = csv_rows(input_dir / filename)
        positions_seen = set()
        provider_ids = set()
        for row in rows:
            required = ['Rank', 'Player Name', 'Position', 'Team', 'Opponent',
                        'Source', 'Season', 'Week', 'Dataset Complete', 'Player ID']
            if source in POINT_SOURCES:
                required.append('Projected PPR Points')
            required.extend(['Scoring', 'Source URL'])
            if source == 'FantasyPros':
                required.extend(['FantasyPros Rank', 'Rankings Page Points',
                                 'Projection Source URL', 'Projection Updated At'])
            if source == 'Draft Sharks':
                required.extend(['Draft Sharks Rank', '3D Projected Points', 'DS Projected Points'])
            if source == 'Yahoo Fantasy':
                required.extend(['Ranking Data URL', 'Analyst Filters'])
            if any(k not in row for k in required):
                raise ConsensusError(f'{filename}: required columns missing; use the current collector.')
            if row['Source'] != source:
                raise ConsensusError(f'{filename}: unexpected Source {row["Source"]!r}.')
            if integer(row['Season'], source + ' season') != season or integer(row['Week'], source + ' week') != week:
                raise ConsensusError(f'{filename}: contains another season/week.')
            if row['Dataset Complete'].strip().lower() not in {'true', '1', 'yes'}:
                raise ConsensusError(f'{filename}: preview/incomplete data is not allowed.')
            position = row['Position'].strip().upper()
            player_id = str(row['Player ID']).strip()
            id_key = (position, player_id)
            if not player_id.isdigit() or int(player_id) < 1 or id_key in provider_ids:
                raise ConsensusError(f'{filename}: missing/invalid/repeated provider player ID within position.')
            provider_ids.add(id_key)
            team = team_code(row['Team'])
            opponent = team_code(row['Opponent'])
            if position not in POSITIONS or team not in VALID_TEAMS or (opponent and opponent not in TEAM_NAMES):
                raise ConsensusError(f'{filename}: invalid position/team/opponent.')
            raw_team, raw_opponent = team, opponent
            try:
                team, opponent, identity_resolution = resolve_row(row, source, resolutions, normalize_name, team_code)
            except IdentityError as exc:
                raise ConsensusError(f'{filename}: {exc}') from exc
            if team not in VALID_TEAMS or (opponent and opponent not in TEAM_NAMES):
                raise ConsensusError(f'{filename}: invalid historical resolution team/opponent.')
            url = urlparse(row['Source URL'])
            params = parse_qs(url.query)
            if source == 'FantasyPros':
                slug = ('ppr-' if position in {'RB', 'WR', 'TE'} else '') + position.lower()
                if (url.hostname != 'www.fantasypros.com' or url.path != f'/nfl/rankings/{slug}.php' or
                        params.get('year') != [str(season)] or params.get('week') != [str(week)]):
                    raise ConsensusError(f'{filename}: rankings URL belongs to another period/position.')
                if row['Projection Source URL'] != row['Source URL']:
                    raise ConsensusError(f'{filename}: R2P points must come from the same weekly rankings dataset.')
                update = row['Projection Updated At']
                next_january = week >= 17 and update.startswith(f'{season+1}-01-')
                if not update.startswith(f'{season}-') and not next_january:
                    raise ConsensusError(f'{filename}: projection update belongs to another season.')
            elif source == 'Draft Sharks':
                slug = 'def' if position == 'DST' else position.lower()
                if url.hostname != 'www.draftsharks.com' or url.path != f'/weekly-rankings/{week}/{slug}/ppr':
                    raise ConsensusError(f'{filename}: Draft Sharks URL belongs to another week/position.')
            else:
                data_url = urlparse(row['Ranking Data URL'])
                yp = parse_qs(data_url.query)
                if (url.hostname != 'sports.yahoo.com' or '/fantasy/article/' not in url.path or
                        data_url.hostname != 'partners.fantasypros.com' or
                        data_url.path != '/api/v1/consensus-rankings.php' or
                        yp.get('year') != [str(season)] or yp.get('week') != [str(week)] or
                        yp.get('position') != [position] or yp.get('filters') != [row['Analyst Filters']] or
                        (position in {'RB', 'WR', 'TE'} and yp.get('scoring') != ['PPR'])):
                    raise ConsensusError(f'{filename}: invalid Yahoo ranking provenance.')
            positions_seen.add(position)
            name = row['Player Name'].strip()
            try:
                id_name = canonical_name(row, source, id_aliases, normalize_name)
            except IdentityError as exc:
                raise ConsensusError(f'{filename}: {exc}') from exc
            canonical = aliases.get((source, position, team, normalize_name(name)),
                                    PLAYER_ALIASES.get((position, normalize_name(id_name)), id_name))
            normalized = team if position == 'DST' else normalize_name(canonical)
            if not name or not normalized:
                raise ConsensusError(f'{filename}: empty player name.')
            if position != 'DST':
                teams_by_name[(position, normalized)].add(team)
            key = (position, team, normalized)
            if source in groups[key]:
                raise ConsensusError(f'{filename}: duplicate matched player {name} ({team}, {position}).')
            points = number(row.get('Projected PPR Points', ''), source + ' points')
            if source == 'FantasyPros' and points != number(row['Rankings Page Points'], 'FantasyPros PROJ. FPTS (R2P)'):
                raise ConsensusError(f'{filename}: primary points disagree with rankings-page R2P; no FPTS substitution allowed.')
            if source == 'Draft Sharks':
                projection = number(row['3D Projected Points'], 'Draft Sharks 3D Proj')
                if points != projection:
                    raise ConsensusError(f'{filename}: primary points disagree with 3D Proj; refusing DS Proj substitution.')
                source_rank_points = number(row['DS Projected Points'], 'Draft Sharks DS Proj rank basis')
            if source == 'Yahoo Fantasy' and points is not None:
                raise ConsensusError('Yahoo points must be absent or blank; Yahoo is rankings-only.')
            rank = number(row['Rank'], source + ' rank')
            native = number(row.get(NATIVE_RANK[source], row['Rank']), source + ' native rank')
            for r in [rank, native]:
                if r is not None and (r < 1 or r != r.to_integral_value()):
                    raise ConsensusError(f'{filename}: invalid rank for {name}.')
            if native is None:
                if source != 'Draft Sharks' or source_rank_points is not None:
                    raise ConsensusError(f'{filename}: missing source rank for {name}.')
            field = row.get('Points Field', '').strip()
            allowed = {'FantasyPros': {'rankings:r2p_pts'},
                       'Draft Sharks': {'weekly3dPts (3D Proj)'}}
            if source in allowed and field not in allowed[source]:
                raise ConsensusError(f'{filename}: unexpected points method {field!r}; review before combining.')
            scoring = row.get('Scoring', '').strip()
            if position in {'RB', 'WR', 'TE'} and scoring != 'PPR':
                raise ConsensusError(f'{filename}: non-PPR skill-position row.')
            if position not in {'RB', 'WR', 'TE'} and scoring not in {'STD', 'PPR'}:
                raise ConsensusError(f'{filename}: invalid scoring metadata.')
            groups[key][source] = {'name': name, 'canonical': canonical, 'opponent': opponent,
                                  'raw_team': raw_team, 'raw_opponent': raw_opponent, 'team': team,
                                  'player_id': row.get('Player ID', ''), 'identity_resolution': identity_resolution,
                                  'points': points, 'rank': rank, 'native_rank': native,
                                  'raw_rank': number(row.get('Draft Sharks Rank', ''), 'Draft Sharks raw rank') if source == 'Draft Sharks' else native,
                                  'matchup': row.get('Matchup', '').strip(),
                                  'field': field, 'updated': row.get('Source Updated At UTC', row.get('Source Updated At', ''))}
        if positions_seen != set(POSITIONS) and not allow_partial:
            raise ConsensusError(f'{filename}: one or more positions are missing.')
        if positions_seen != set(POSITIONS):
            print(f'PARTIAL: {source} missing positions: {sorted(set(POSITIONS) - positions_seen)}')
    if not groups:
        raise ConsensusError(f'No validated saved source data for {season} Week {week}.')
    # 3D point ranks are separate from the preserved DS Proj source ranks.
    # POS RK continues to use native_rank; projected-point diagnostics use rank.
    for position in POSITIONS:
        records = [values['Draft Sharks'] for key, values in groups.items()
                   if key[0] == position and 'Draft Sharks' in values]
        ranked = sorted((r for r in records if r['points'] is not None),
                        key=lambda r: (-r['points'], r['name']))
        for record in records:
            record['rank'] = None
        previous, rank = None, 0
        for index, record in enumerate(ranked, 1):
            if record['points'] != previous:
                rank = index
            record['rank'], previous = Decimal(rank), record['points']
    # Same-name players on different teams are separate identities when a
    # provider itself lists both. Never fuzzy-merge them. Disjoint providers
    # reporting conflicting teams remain an error requiring human review.
    conflicts = []
    for (position, name), teams in teams_by_name.items():
        teams = sorted(teams)
        for index, team in enumerate(teams):
            for other in teams[index+1:]:
                if not set(groups[(position, team, name)]).intersection(groups[(position, other, name)]):
                    conflicts.append((position, name, teams))
    if conflicts:
        raise ConsensusError('Conflicting teams for normalized player names; review the collectors/aliases: ' + str(conflicts[:5]))
    for (position, team, name), records in groups.items():
        opponents = {r['opponent'] for r in records.values() if r['opponent']}
        if len(opponents) > 1:
            raise ConsensusError(f'Conflicting opponents for {name} ({team}, {position}): {opponents}')
    return groups


def displayed(value):
    if value is None:
        return ''
    return format(value.normalize(), 'f')


def assign_flex_ranks(rows):
    """Rank RB/WR/TE together using exported averages; preserve every other field.

    Every supplied numeric average qualifies, independent of position-rank source
    eligibility. Missing points stay blank; ties use competition ranks (1,1,3).
    Using the saved precision makes historical and new exports reproducible.
    """
    candidates = []
    for row in rows:
        row['FLEX Rank'] = ''
        if row['Position'] in FLEX_POSITIONS:
            points = number(row['Average Projected PPR Points'], 'FLEX average points')
            if points is not None:
                candidates.append((points, row))
    candidates.sort(key=lambda item: (-item[0], item[1]['Player Name'], item[1]['Team']))
    previous, rank = None, 0
    for index, (points, row) in enumerate(candidates, 1):
        if points != previous:
            rank = index
        row['FLEX Rank'] = rank
        previous = points
    return rows


def flex_rows(rows):
    return sorted((r for r in rows if r['Position'] in FLEX_POSITIONS),
                  key=lambda r: (r['FLEX Rank'] == '', r['FLEX Rank'] or 0,
                                 r['Player Name'], r['Team']))


def export_saved_flex(input_dir, output_dir, season, week):
    """Add a FLEX sidecar without replacing historical consensus/source outputs."""
    rows = csv_rows(input_dir / 'consensus_rankings.csv')
    seen = set()
    for row in rows:
        if any(field not in row or row[field] is None for field in FLEX_FIELDS if field != 'FLEX Rank'):
            raise ConsensusError('Saved consensus lacks required FLEX fields.')
        if integer(row['Season'], 'season') != season or integer(row['Week'], 'week') != week or row['Position'] not in POSITIONS:
            raise ConsensusError('Saved consensus contains another period or unknown position.')
        identity = (row['Position'], row['Team'], row['Player Name'])
        if not row['Player Name'] or identity in seen:
            raise ConsensusError('Saved consensus has duplicate or empty identities.')
        seen.add(identity)
    results = flex_rows(assign_flex_ranks(rows))
    # Refuse a changed sidecar instead of overwriting historical FLEX data.
    existing = output_dir / 'flex_rankings.csv'
    if existing.exists():
        expected = [{field: str(r[field]) for field in FLEX_FIELDS} for r in results]
        if csv_rows(existing) != expected:
            raise ConsensusError('Historical FLEX export differs; refusing overwrite.')
    else:
        write_outputs([('flex_rankings.csv', FLEX_FIELDS, results)], output_dir)
    return results


def combine(groups, season, week, minimum, include_fp, *, historical=False):
    accepted = ALL_SOURCES if historical else SOURCES
    groups = {key: {s: r for s, r in values.items() if s in accepted} for key, values in groups.items()}
    groups = {key: values for key, values in groups.items() if values}
    active_sources = ['Draft Sharks']
    if include_fp:
        active_sources.insert(0, 'FantasyPros')
    # Reuse published matchup markers across all players on a team. Never guess
    # venue when no collector supplies a recognizable matchup for that team.
    venues = {}
    for (position, team, identity), records in groups.items():
        for record in records.values():
            raw = record.get('matchup', '').strip().upper()
            away = raw.startswith('@') or raw.startswith('AT ')
            cleaned = re.sub(r'^(?:@|AT\s+|VS\.?\s*)', '', raw).strip()
            if not record['opponent'] or team_code(cleaned) != record['opponent']:
                continue
            key = (team, record['opponent'])
            venue = 'Away' if away else 'Home'
            if key in venues and venues[key] != venue:
                raise ConsensusError(f'Conflicting home/away matchups for {team}.')
            venues[key] = venue
    for (team, opponent), venue in list(venues.items()):
        reverse = 'Home' if venue == 'Away' else 'Away'
        if (opponent, team) in venues and venues[(opponent, team)] != reverse:
            raise ConsensusError(f'Conflicting home/away matchups for {team} and {opponent}.')
        venues[(opponent, team)] = reverse
    results = []
    for (position, team, identity), records in groups.items():
        records = {s: r for s, r in records.items() if s in (ALL_SOURCES if historical else SOURCES)}
        if not records:
            continue
        preferred = next(records[s] for s in ALL_SOURCES if s in records)
        name = TEAM_NAMES.get(team, preferred['canonical']) if position == 'DST' else preferred['canonical']
        values = {s: records[s]['points'] for s in active_sources if s in records and records[s]['points'] is not None}
        points = list(values.values())
        average = sum(points, Decimal(0)) / len(points) if points else None
        eligible = bool(points) and len(points) >= minimum
        ranks = [r['native_rank'] for r in records.values() if r['native_rank'] is not None]
        rank_average = sum(ranks, Decimal(0)) / len(ranks) if ranks else None
        opponent = next((r['opponent'] for r in records.values() if r['opponent']), '')
        notes = []
        resolved = [source + ': ' + record['identity_resolution'] for source, record in records.items()
                    if record.get('identity_resolution')]
        if resolved:
            notes.append('Historical roster metadata correction: ' + ' | '.join(resolved))
        renamed = [s + ': ' + r['name'] + ' -> ' + r['canonical']
                   for s, r in records.items() if r['name'] != r['canonical']]
        if renamed:
            notes.append('Name alias: ' + ' | '.join(renamed))
        if not eligible:
            notes.append(f'Below minimum of {minimum} point sources')
        if not include_fp and 'FantasyPros' in records and records['FantasyPros']['points'] is not None:
            notes.append('FantasyPros projection-page points shown, excluded from mean')
        if points and max(points) - min(points) >= Decimal('8'):
            notes.append('Point-source spread >=8; review projections/scoring')
        venue = venues.get((team, opponent), '')
        row = {'Rank': '', 'PPR Rank': '', 'Position Rank': '',
               'Average Website Rank': displayed(rank_average), 'Rank Source Count': len(ranks),
               'Draft Sharks Raw Website Rank': displayed(records['Draft Sharks']['raw_rank']) if 'Draft Sharks' in records else '',
               'Draft Sharks Rank Method': 'DS Proj points rank within position' if 'Draft Sharks' in records else '',
               'Home Away': venue, 'Matchup': ('@' if venue == 'Away' else '') + opponent,
               '_rank_average': rank_average, 'Player Name': name, 'Position': position, 'Team': team,
               'Opponent': opponent, 'Average Projected PPR Points': displayed(average),
               'Point Source Count': len(points), 'Point Sources': ' | '.join(values),
                'Website Count': len(records), 'Websites': ' | '.join(s for s in ALL_SOURCES if s in records),
               'Points Min': displayed(min(points)) if points else '',
               'Points Max': displayed(max(points)) if points else '',
               'Points Range': displayed(max(points) - min(points)) if points else '',
               'Points Standard Deviation': round(statistics.pstdev(float(p) for p in points), 4) if len(points) >= 2 else '',
               'Eligible': eligible, 'Season': season, 'Week': week,
               'Average Status': STATUS, 'FantasyPros Points Included': include_fp,
                'Notes': '; '.join(notes), '_average': average,
                provider_policy.POLICY_COLUMN: '' if historical else provider_policy.POLICY_ID}
        for source in ALL_SOURCES:
            record = records.get(source)
            row[WEBSITE_RANK_FIELDS[source]] = displayed(record['native_rank']) if record else ''
            row[source + ' Player Name'] = record['name'] if record else ''
            row[source + ' Source Rank'] = displayed(record['native_rank']) if record else ''
            row[source + ' Points Rank'] = displayed(record['rank']) if record and source in POINT_SOURCES else ''
            row[source + ' Points'] = displayed(record['points']) if record else ''
            row[source + ' Points Field'] = record['field'] if record else ''
            row[source + ' Updated At'] = record['updated'] if record else ''
            row[source + ' Player ID'] = record.get('player_id', '') if record else ''
            row[source + ' Raw Team'] = record.get('raw_team', '') if record else ''
            row[source + ' Raw Opponent'] = record.get('raw_opponent', '') if record else ''
            row[source + ' Resolved Team'] = record.get('team', '') if record else ''
            row[source + ' Identity Resolution'] = record.get('identity_resolution', '') if record else ''
        results.append(row)
    ordered = []
    for position in POSITIONS:
        rank_group = sorted((r for r in results if r['Position'] == position and r['Rank Source Count'] >= 1),
                            key=lambda r: (r['_rank_average'], r['Player Name']))
        previous, rank = None, 0
        for index, row in enumerate(rank_group, 1):
            if row['_rank_average'] != previous:
                rank = index
            row['Position Rank'], previous = rank, row['_rank_average']
        group = sorted((r for r in results if r['Position'] == position), key=lambda r: (
            not r['Eligible'], r['_average'] is None,
            -r['_average'] if r['_average'] is not None else Decimal(0), r['Player Name']))
        rank, previous, eligible_index = 0, None, 0
        for row in group:
            if row['Eligible']:
                eligible_index += 1
                if row['_average'] != previous:
                    rank = eligible_index
                row['Rank'], previous = rank, row['_average']
            row['PPR Rank'] = row['Rank']
            row.pop('_average')
            row.pop('_rank_average')
            ordered.append(row)
    return assign_flex_ranks(ordered)


def matching_review(groups):
    review = []
    buckets = defaultdict(list)
    for key, records in groups.items():
        if key[0] != 'DST':
            buckets[key[:2]].append((key, records))
    for (position, team), identities in buckets.items():
        for i, (key, records) in enumerate(identities):
            for other_key, other in identities[i + 1:]:
                # Overlapping sources indicate separate players, not spelling variants.
                if set(records) & set(other):
                    continue
                ratio = SequenceMatcher(None, key[2], other_key[2]).ratio()
                if ratio < .78:
                    continue
                review.append({'Issue': 'Possible name variant; not merged', 'Position': position,
                               'Team': team, 'Player Name': next(iter(records.values()))['name'],
                               'Sources': ' | '.join(records),
                               'Possible Match': next(iter(other.values()))['name'],
                               'Possible Match Sources': ' | '.join(other), 'Name Similarity': round(ratio, 3)})
    return review


def validate_replacement(old, results, season, week, migrate_legacy=False, complete_sources=False):
    """Keep period and retired-format safeguards, never compare player counts."""
    if any(integer(r['Season'], 'previous season') != season or integer(r['Week'], 'previous week') != week
           for r in old):
        raise ConsensusError('Previous output belongs to another season/week; refusing replacement.')
    if any(r.get('Yahoo Fantasy Rank', '') for r in old) and not any(r.get('Yahoo Fantasy Rank', '') for r in results):
        raise ConsensusError('Historical three-provider output is preserved; use a separate candidate output directory.')
    legacy = ('Yahoo Fantasy Rank' not in old[0] and
              {'CBS Rank', 'Fantasy Football Calculator Rank'}.issubset(old[0]))
    migration = migrate_legacy and legacy and complete_sources
    if migrate_legacy and not migration:
        raise ConsensusError('Legacy migration requires a legacy CBS/FFC output and complete strict source coverage.')
    if not migration:
        return None
    new_keys = {(r['Position'], r['Team'], normalize_name(r['Player Name'])) for r in results}
    return {'season': season, 'week': week, 'reason': 'Explicit migration from retired CBS/FFC/rankings:r2p_pts policy',
            'previous_players': len(old), 'replacement_players': len(results),
            'removed_legacy_rows': [{k:r.get(k,'') for k in ('Player Name','Position','Team','Rank','Point Sources','Websites')}
                                    for r in old if (r['Position'],r['Team'],normalize_name(r['Player Name'])) not in new_keys],
            'coverage': {p:{'previous_ranked':sum(r['Position']==p and r['Rank']!='' for r in old),
                           'replacement_ranked':sum(r['Position']==p and r['Rank']!='' for r in results)} for p in POSITIONS}}


def write_outputs(outputs, directory):
    # Stage every file before replacing any output; inputs were all validated.
    directory.mkdir(parents=True, exist_ok=True)
    staged = []
    try:
        for filename, fields, rows in outputs:
            with tempfile.NamedTemporaryFile('w', encoding='utf-8-sig', newline='',
                                             dir=directory, suffix='.tmp', delete=False) as file:
                temporary = Path(file.name)
                staged.append((temporary, directory / filename))
                writer = csv.DictWriter(file, fieldnames=fields, extrasaction='ignore')
                writer.writeheader()
                writer.writerows(rows)
        backup = backup_files([final for _, final in staged])
        installed = []
        try:
            for temporary, final in staged:
                os.replace(temporary, final)
                installed.append(final)
        except BaseException:
            import shutil
            for final in installed:
                if backup and (backup / final.name).exists():
                    shutil.copy2(backup / final.name, final)
                else:
                    final.unlink(missing_ok=True)
            raise
        return backup
    finally:
        for temporary, _ in staged:
            if temporary.exists():
                temporary.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--season', type=int)
    parser.add_argument('--week', type=int)
    parser.add_argument('--data-dir', type=Path, default=DATA_ROOT)
    parser.add_argument('--input-dir', type=Path)
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--export-flex-only', action='store_true',
                        help='Export FLEX from the saved consensus CSV without changing historical outputs or running collectors.')
    parser.add_argument('--min-sources', type=int, default=1)
    parser.add_argument('--allow-partial', action='store_true',
                        help='Retired compatibility flag; current publication rejects partial coverage.')
    parser.add_argument('--migrate-legacy-output', action='store_true',
                        help='Explicit, backed-up migration of old CBS/FFC outputs after strict active-provider validation.')
    fp_options = parser.add_mutually_exclusive_group()
    fp_options.add_argument('--include-fantasypros-points', dest='include_fantasypros_points', action='store_true')
    fp_options.add_argument('--exclude-fantasypros-points', dest='include_fantasypros_points', action='store_false')
    parser.set_defaults(include_fantasypros_points=True)
    parser.add_argument('--aliases', type=Path)
    args = parser.parse_args()
    try:
        season = args.season if args.season is not None else int(input('NFL season (e.g. 2026): '))
        week = args.week if args.week is not None else int(input('NFL week (1-18): '))
        if not 2000 <= season <= 2100 or not 1 <= week <= 18:
            raise ConsensusError('Invalid season/week.')
        available = 2 if args.include_fantasypros_points else 1
        if not 1 <= args.min_sources <= available:
            raise ConsensusError(f'--min-sources must be 1-{available} with this source configuration.')
        input_dir = args.input_dir or args.data_dir / str(season) / f'week_{week:02d}'
        output_dir = args.output_dir or input_dir
        if args.export_flex_only:
            results = export_saved_flex(input_dir, output_dir, season, week)
            print(f'Saved FLEX: {sum(r["FLEX Rank"] != "" for r in results)} ranked / {len(results)} present in {output_dir.resolve()}')
            return 0
        aliases = load_aliases(args.aliases)
        if args.allow_partial:
            raise ConsensusError('Current publication requires both providers and all six positions; partial publication is disabled.')
        groups = load_sources(input_dir, season, week, aliases, args.allow_partial)
        results = combine(groups, season, week, args.min_sources, args.include_fantasypros_points)
        coverage = {source: sorted({key[0] for key, records in groups.items() if source in records}) for source in SOURCES}
        gaps = [f'{source}: missing {", ".join(p for p in POSITIONS if p not in positions)}'
                for source, positions in coverage.items() if set(positions) != set(POSITIONS)]
        if gaps:
            for row in results:
                row['Notes'] = (row['Notes'] + '; HISTORICAL PARTIAL COVERAGE: ' + '; '.join(gaps)).strip('; ')
        previous = output_dir / 'consensus_rankings.csv'
        migration = None
        if previous.is_file():
            old = csv_rows(previous)
            migration = validate_replacement(old, results, season, week, args.migrate_legacy_output,
                                             not args.allow_partial and not gaps)
        review = matching_review(groups)
        backup = write_outputs([('consensus_rankings.csv', BASE_FIELDS, results),
                       ('source_comparison.csv', COMPARISON_FIELDS, results),
                       ('flex_rankings.csv', FLEX_FIELDS, flex_rows(results)),
                       ('matching_review.csv', REVIEW_FIELDS, review)], output_dir)
        save_json(output_dir / 'provider_policy.json', provider_policy.export_evidence(output_dir))
        if migration:
            migration['backup_folder'] = str(backup)
            save_json(output_dir / 'legacy_migration.json', migration)
        print(f'Saved {len(results)} matched players in {output_dir.resolve()}')
        for position in POSITIONS:
            subset = [r for r in results if r['Position'] == position]
            print(f'  {position}: {sum(r["Eligible"] for r in subset)} ranked / {len(subset)} present')
        flex = flex_rows(results)
        print(f'  FLEX: {sum(r["FLEX Rank"] != "" for r in flex)} ranked / {len(flex)} present')
        print(f'Matching review: {len(review)} possible name variants (not auto-merged).')
        represented = [source for source in POINT_SOURCES if any(
            source in row['Point Sources'].split(' | ') for row in results)]
        print('Point sources represented: ' + ' + '.join(represented))
        print(STATUS)
        return 0
    except (ConsensusError, ValueError, OSError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('\nCancelled.', file=sys.stderr)
        return 130


if __name__ == '__main__':
    sys.exit(main())
