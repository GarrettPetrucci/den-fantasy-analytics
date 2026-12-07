"""Pure parsers for bounded public NFL narrative indexes; never status authority."""
from datetime import datetime
from copy import deepcopy
import json
import re
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
from .injury_common import normalize
from .player_identity import display_names
from .research_providers.base import canonical_url, OFFICIAL_TEAMS

SURFACES = {
    'NBC Sports / Rotoworld': ('https://www.nbcsports.com/fantasy/football/player-news',
                             'https://www.nbcsports.com/fantasy/football/player-news?p=2'),
    'CBS Sports': ('https://www.cbssports.com/fantasy/football/players/news/all/',
                   'https://www.cbssports.com/fantasy/football/players/news/all/2/'),
}
ARTICLE_CAP = 8
ROWS_PER_PAGE = 10
ENTRIES_PER_PLAYER = 2
CONTEXT_LIMIT = 8000
PARSER_VERSION = 1


def timestamp(value):
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return stamp.isoformat() if stamp.tzinfo and len(value) > 10 else None
    except (AttributeError, ValueError, TypeError):
        return None


def allowed_url(url, source, *, article=False):
    p = urlparse(url)
    host = 'www.nbcsports.com' if source == 'NBC Sports / Rotoworld' else 'www.cbssports.com'
    if p.scheme != 'https' or p.hostname != host or p.username or p.password or p.port not in (None, 443) or p.fragment:
        return False
    if article:
        pattern = (r'/fantasy/football/player-news/\d{4}-\d{2}-\d{2}/[a-z0-9-]+'
                   if source == 'NBC Sports / Rotoworld' else r'/fantasy/football/news/[a-z0-9-]+/')
        return not p.query and bool(re.fullmatch(pattern, p.path))
    return url in SURFACES[source]


def text(node, selector):
    tag = node.select_one(selector)
    return tag.get_text(' ', strip=True) if tag else ''


def surface_updates(body, url, source):
    if not allowed_url(url, source):
        raise ValueError('Unexpected narrative index redirect')
    soup = BeautifulSoup(body, 'html.parser')
    if soup.select_one('.is-paywalled, .subscription-required'):
        raise ValueError('Public narrative page unavailable')
    nodes = soup.select('.PlayerNewsPost' if source == 'NBC Sports / Rotoworld' else '#playerNewsContent > li')
    if not nodes:
        raise ValueError('Narrative index structure unavailable; no generic text fallback')
    updates = []
    for node in nodes[:ROWS_PER_PAGE]:
        if source == 'NBC Sports / Rotoworld':
            name, team = text(node, '.PlayerNewsPost-name'), text(node, '.PlayerNewsPost-team-abbr')
            position = {'Quarterback':'QB','Running Back':'RB','Wide Receiver':'WR','Tight End':'TE'}.get(text(node,'.PlayerNewsPost-position'))
            headline = text(node, '.PlayerNewsPost-headline')
            share = node.select_one('[data-share-url]')
            link = share.get('data-share-url', '') if share else ''
            date = node.select_one('.PlayerNewsPost-date')
            published = timestamp(date.get('data-date')) if date else None
            byline = text(node, '.PlayerNewsPost-author a') or None
            original = node.select_one('.PlayerNewsPost-source a')
            origin = original.get('href') if original else None
            provider = 'NBC Sports / Rotoworld'
            analysis = node.select_one('.PlayerNewsPost-analysis')
            if analysis:
                for author in analysis.select('.PlayerNewsPost-author'): author.decompose()
            news, prose = headline, analysis.get_text(' ', strip=True) if analysis else ''
        else:
            name = text(node, '.players-annotated a')
            match = re.fullmatch(r'\s*(QB|RB|WR|TE)\s*\|\s*([A-Z]{2,3})\s*', text(node,'.players-annotated span'))
            position, team = match.groups() if match else (None, None)
            headline = text(node, '.player-news-desc h4')
            anchor = node.select_one('.player-news-desc h4 a')
            link = urljoin(url, anchor.get('href','')) if anchor else ''
            byline = text(node, '.byline').removeprefix('By ').strip() or None
            provider = 'RotoWire' if byline and 'rotowire' in byline.casefold() else 'CBS Sports'
            paragraphs = [p.get_text(' ',strip=True) for p in node.select('.latest-updates p')]
            news, prose = (paragraphs[0] if paragraphs else ''), ' '.join(paragraphs[1:])
            published, origin = None, None  # Relative age is never article chronology.
        if not name or team not in OFFICIAL_TEAMS or not position or not headline or not allowed_url(link,source,article=True):
            continue
        if not news or len(news) + len(prose) > 6000 or re.search(r'subscribe (?:now|to read)|sign in to read',news+' '+prose,re.I):
            continue
        updates.append(dict(name=name,team=team,position=position,headline=headline,source_url=canonical_url(link),
                            published_at=published,updated_at=None,byline=byline,provider=provider,
                            reported_origin_url=origin,news=news,analysis=prose))
    return updates


def article_metadata(body, url):
    """CBS chronology from the actual article, not index age or retrieval time."""
    soup = BeautifulSoup(body, 'html.parser')
    if soup.select_one('.is-paywalled, .subscription-required'):
        raise ValueError('Publisher marks article as subscription content')
    for script in soup.select('script[type="application/ld+json"]'):
        try: rows = json.loads(script.get_text())
        except (ValueError,TypeError): continue
        rows = rows if isinstance(rows,list) else [rows]
        rows = [node for row in rows if isinstance(row,dict)
                for node in (row['@graph'] if isinstance(row.get('@graph'),list) else [row]) if isinstance(node,dict)]
        for row in rows:
            kinds = row.get('@type',[])
            kinds = kinds if isinstance(kinds,list) else [kinds]
            if not set(kinds).intersection({'Article','NewsArticle','SportsArticle'}): continue
            identity = row.get('url') or row.get('mainEntityOfPage',{})
            identity = identity.get('@id') if isinstance(identity,dict) else identity
            if not isinstance(identity,str) or canonical_url(identity) != canonical_url(url): continue
            published = timestamp(row.get('datePublished'))
            if not published: continue
            author = row.get('author') or {}
            author = author if isinstance(author,list) else [author]
            byline = ', '.join(a.get('name','') if isinstance(a,dict) else str(a) for a in author).strip(', ') or None
            provider = row.get('provider') or row.get('publisher') or {}
            provider = provider.get('name') if isinstance(provider,dict) else str(provider)
            body_node = soup.select_one('.Article-bodyContent, [itemprop="articleBody"]')
            paragraphs = [p.get_text(' ',strip=True) for p in body_node.select('p')] if body_node else []
            if not paragraphs or sum(map(len,paragraphs)) > 6000:
                raise ValueError('Bounded public article body unavailable')
            return dict(published_at=published,updated_at=timestamp(row.get('dateModified')),
                        byline=byline,provider='RotoWire' if byline and 'rotowire' in byline.casefold() else provider,
                        headline=row.get('headline'),news=paragraphs[0],analysis=' '.join(paragraphs[1:]))
    raise ValueError('Absolute publisher article timestamp unavailable')


def context_items(update, player, roster, role_extractor):
    """Normalize unverified reporting and predictions into existing item types."""
    primary = update['headline'] + '. ' + update['news']
    # Include body-only coaching/practice context, excluding clauses about teammates.
    teammates = [p for p in roster if p['team']==player['team'] and normalize(p['name'])!=normalize(player['name'])]
    clauses = [s for s in re.split(r'(?<=[.!?;])\s+',update['analysis'])
               if not any(re.search(r'(?<!\w)'+re.escape(p['name'])+r'(?!\w)',s,re.I) for p in teammates)]
    outlook = primary + ' ' + ' '.join(clauses)
    evidence_clauses = re.split(r'(?<=[.!?;])(?<!No\.)\s+',update['news']+' '+update['analysis'])
    items = []
    def add(context, value, summary, **extra):
        kinds = {'STATUS_CONTEXT':('FACT_CANDIDATE','latest_status'),
                 'PRACTICE_CONTEXT':('FACT_CANDIDATE','practice_status'),
                 'EXPECTATION':('ANALYST_INTERPRETATION','expected_role')}
        kind, claim_type = kinds[context]
        items.append(dict(type=kind,context_type=context,claim_type=claim_type,value=value,
                          summary=summary,authority='narrative_only',**extra))
    if re.search(r'not expected to play|unlikely to play|won.t play|will not play',outlook,re.I):
        add('EXPECTATION','not_expected_to_play','Participation is not expected according to secondary reporting; not an official designation.')
    elif re.search(r'expected to play|expects (?:him|\w+) to play|set to play|will play|ready to play|good to go',outlook,re.I):
        add('EXPECTATION','expected_to_play','Participation is expected according to secondary reporting; official status is unchanged.')
    if re.search(r'(?<!not )cleared|not on [^.!?;]{0,65}injury report|no (?:injury )?designation|does(?: not|n.t) (?:have|carry) (?:an? )?(?:injury )?designation|fades injury tag',primary,re.I):
        add('STATUS_CONTEXT','reported_cleared','Secondary reporting describes injury-report clearance; official verification is still required.')
    elif re.search(r'ruled out|\bout for (?:week|sunday)|will not play|won.t play',primary,re.I):
        add('STATUS_CONTEXT','reported_out','Secondary reporting describes an absence; official designation is unchanged.')
    elif re.search(r'\bquestionable\b',primary,re.I):
        add('STATUS_CONTEXT','reported_questionable','Secondary reporting describes a questionable designation; official verification is required.')
    elif re.search(r'\bdoubtful\b',primary,re.I):
        add('STATUS_CONTEXT','reported_doubtful','Secondary reporting describes a doubtful designation; official verification is required.')
    for pattern,value,label in [(r'full participant|practiced fully|full practice|practiced in full','Full','Full practice participation'),
                                (r'limited (?:participant|practice)|limited (?:in |at )?practic|limited (?:Monday|Tuesday|Wednesday|Thursday|Friday)','Limited','Limited practice participation'),
                                (r'did not practice|didn.t practice|missed practice|non.participant','DNP','Practice absence')]:
        for clause in re.split(r'(?<=[.!?;])\s+',outlook):
            if re.search(pattern,clause,re.I):
                days = list(dict.fromkeys(re.findall(r'\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b',clause)))
                item = dict(type='FACT_CANDIDATE',context_type='PRACTICE_CONTEXT',claim_type='practice_status',
                            value=value,summary=label+' is reported; requires official verification.',
                            authority='narrative_only',reported_days=days)
                if item not in items: items.append(item)
    body_parts = sorted(set(re.findall(r'\b(?:hamstring|ankle|knee|shoulder|concussion|foot|groin|ribs|calf|chest|thigh|hip|hand|wrist|elbow|toe|achilles)\b',primary,re.I)))
    if re.search(r'\bback (?:injury|issue|soreness|spasm|pain)|\(back\)',primary,re.I):body_parts.append('back')
    for part in body_parts:
        items.append(dict(type='FACT_CANDIDATE',context_type='INJURY_CONTEXT',claim_type='body_part',value=part.lower(),
                          summary='Reported '+part.lower()+' injury context; not independently verified.',authority='narrative_only'))
    if re.search(r'normal workload|usual workload|normal role',outlook,re.I):
        items.append(dict(type='ANALYST_INTERPRETATION',context_type='ROLE_CONTEXT',claim_type='expected_role',
                          value='normal_workload',summary='Secondary reporting anticipates the injured player\'s usual workload; not a projection.',
                          authority='narrative_only'))
    # Keep the existing conservative teammate-role extractor. It never selects
    # a beneficiary or supplies eligibility, market baseline or projections.
    for sentence in re.split(r'(?<=[.!?;])(?<!No\.)\s+',update['analysis']+' '+update['news']):
        # A named No. 1 receiver is a reported lead role; context only.
        role_prose = re.sub(r'\bNo\.\s*1 (?:wideout|wide receiver|receiver|receiving option)\b','lead role',sentence,flags=re.I)
        for item in role_extractor(dict(news='',analysis=role_prose),player,roster):
            if item['type'] not in {'ROLE_EXPECTATION','FANTASY_IMPACT_ANALYSIS'}:continue
            # A teammate mentioned as a condition or passer is not the predicted
            # replacement. Require that player's name to introduce the outlook.
            person = next(p for p in roster if p['name']==item['related_player'])
            suffix = r'(?:\s*\([^)]{0,30}\))?\s+(?:(?:is|was|seems|appears|looks|now|still|also|potentially)\s+){0,3}(?:would|could|may|will not|will|should|likely|unlikely|not expected|expected|won.t)\b'
            subject = next((m for name in display_names(person['name'],person['position'])
                            if (m:=re.search(r'(?<!\w)'+re.escape(name)+r'(?!\w)'+suffix,role_prose,re.I))),None)
            if not subject:continue
            # The injured player's negative outlook in an earlier clause must
            # not negate the replacement's own conditional opportunity.
            prediction = re.split(r'\b(?:if|unless)\b|[,;]',role_prose[subject.start():],maxsplit=1,flags=re.I)[0]
            negative=bool(re.search(r'unlikely|not expected|won.t|will not|less|fewer|decrease',prediction,re.I))
            lead=item['type']=='ROLE_EXPECTATION'
            item=dict(item,direction='down' if negative else 'up',
                      summary=f"Analyst {'questions' if negative else 'anticipates'} a conditional {'replacement role' if lead else 'opportunity increase'} for {person['name']}.",
                      source_excerpt=sentence[:480],excerpt_truncated=len(sentence)>480)
            items.append(dict(item,context_type='ROLE_CONTEXT' if item['type']=='ROLE_EXPECTATION' else 'OPPORTUNITY_CONTEXT',
                              claim_type='expected_role' if item['type']=='ROLE_EXPECTATION' else 'usage_change',
                              value=item['direction'],authority='narrative_only'))
    patterns = {'expected_to_play':r'expected to play|expects .{1,30}to play|set to play|will play|ready to play|good to go',
                'not_expected_to_play':r'not expected to play|unlikely to play|won.t play|will not play',
                'reported_cleared':r'cleared|injury report|designation|injury tag',
                'reported_out':r'ruled out|out for|will not play|won.t play',
                'reported_questionable':r'questionable','reported_doubtful':r'doubtful',
                'Full':r'full participant|practiced fully|full practice|practiced in full',
                'Limited':r'limited','DNP':r'did not practice|didn.t practice|missed practice|non.participant',
                'normal_workload':r'normal workload|usual workload|normal role'}
    for item in items:
        if item.get('source_excerpt'):continue
        pattern = re.escape(item['related_player']) if item.get('related_player') else patterns.get(item['value'],re.escape(item['value']))
        excerpt = next((s for s in evidence_clauses if re.search(pattern,s,re.I)),update['headline'])
        item['source_excerpt']=excerpt[:480]
        item['excerpt_truncated']=len(excerpt)>480
    # Explicit priority: participation outlook/status, practice, injury, own role,
    # then teammate opportunity. Full bounded article records remain in the cache.
    return items[:8]


def deduplicate(entries):
    """Identical publisher paragraphs share context but keep every provenance."""
    result, seen = [], {}
    for entry in entries:
        # A repeated update on another day remains its own chronological record.
        identity = (entry['content_sha256'],entry.get('update_date')) if entry.get('content_sha256') else None
        provenance = {k:entry.get(k) for k in ('source','source_url','provider','byline','published_at','updated_at','update_date',
                                              'source_ids','origin_id','headline','snippet','retrieved_at','reported_origin_url')}
        if identity and identity in seen:
            target = seen[identity]
            target.setdefault('provenance_sources', []).append(provenance)
            target['source_ids'] = list(dict.fromkeys(target['source_ids'] + entry['source_ids']))
            for item in entry['items']:
                if item not in target['items']: target['items'].append(item)
        else:
            target = deepcopy(entry)
            target['provenance_sources'] = [provenance]
            result.append(target)
            if identity: seen[identity] = target
    return result


def compact_context(entries, selected, reconciliation, impacts=()):
    """Small prompt view; all claims/provenance remain in canonical enrichment."""
    names = {c['player']['name'] for c in selected}
    compact = dict(entries=[],impacts=[{k:v for k,v in impact.items() if k in
                   {'player_id','player','python_relationship','confidence'}} for impact in impacts],
                   authority='narrative_only; official status and Python selections unchanged')
    # Newest useful reporting first. Restrict opportunity text to Python's names.
    for entry in sorted(entries,key=lambda e:e.get('update_date') or '',reverse=True):
        items = [i for i in entry['items'] if not i.get('related_player') or i['related_player'] in names]
        if not items: continue
        row = dict(source=entry['source'],provider=entry.get('provider'),update_date=entry['update_date'],
                   published_at=entry.get('published_at'),updated_at=entry.get('updated_at'),items=[{k:v for k,v in i.items()
                   if k in {'type','context_type','value','summary','related_player','direction','reported_days'}} for i in items[:6]],
                   provenance_sources=[{k:v for k,v in p.items() if k in {'source','provider','published_at'}}
                                       for p in entry.get('provenance_sources',[])[:4]])
        trial = dict(compact,entries=compact['entries']+[row])
        if len(json.dumps(trial,ensure_ascii=True)) > CONTEXT_LIMIT: continue
        compact['entries'].append(row)
        if len(compact['entries']) >= 8: break
    # Reconciliation labels only: do not duplicate quotes/audit structures.
    labels = list(dict.fromkeys(p['category'] for p in reconciliation.get('pairs',[])))
    compact['reconciliation_categories'] = labels
    while len(json.dumps(compact,ensure_ascii=True)) > CONTEXT_LIMIT and compact['entries']:
        compact['entries'].pop()
    if len(json.dumps(compact,ensure_ascii=True)) > CONTEXT_LIMIT:
        raise ValueError('Python-selected impact context exceeds bounded input capacity')
    return compact
