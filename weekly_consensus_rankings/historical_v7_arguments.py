"""Evidence-owned argument choices. Local AI composes; unsupported prose cannot enter."""
from .analyst_evidence import PRIMARY


SECONDARY = {"QB": "rush_yards", "RB": "targets", "WR": "target_share", "TE": "target_share",
             "K": "pata", "DST": "takeaways"}


def fmt(v, percent=False):
    if v is None:
        return "unavailable"
    value = float(v) * (100 if percent else 1)
    text = f"{value:.1f}".rstrip("0").rstrip(".") if value != int(value) else str(int(value))
    return text + ("%" if percent else "")

VERSION='v7-evidence-arguments-1'
IMPLICATIONS={
 'carries':('Rushing volume supplies repeated chances to accumulate yardage, rather than requiring a touchdown to provide every scoring opportunity.','That rushing work creates a yardage path to points, although carries do not all have the same scoring value.'),
 'targets':('Receiving involvement provides opportunities for catches as well as yardage in PPR scoring.','Those chances to catch the ball provide a separate PPR scoring path; targets themselves do not award points.'),
 'target_share':('This measures his share of the offense’s receiving chances, rather than simply how often the team throws.','That receiving role matters because his opportunities occupy a measurable part of the team’s passing game.'),
 'receptions':('Catches have already contributed directly to PPR output, rather than representing unconverted target volume.','That is realized PPR production, while future catch totals still depend on continued involvement.'),
 'snaps':('Participation puts him on the field, but it is not a substitute for actual carries or targets.','That playing time provides context; it does not turn every offensive snap into a touch.'),
 'red_zone':('Access near the end zone adds a different scoring route from open-field volume, without guaranteeing a touchdown.','Scoring-zone work gives the role another route to fantasy points; these opportunities are not automatic scores.'),
 'red_zone_targets':('Targets near the end zone add scoring chances to the receiving role without guaranteeing touchdowns.','That is useful scoring access alongside receiving volume, rather than proof of a repeatable touchdown total.'),
 'pass_attempts':('Passing volume supplies chances to accumulate yards and touchdowns, while efficiency and turnovers can still change the result.','That measures how many passing chances he had; it does not by itself establish passing efficiency.'),
 'passing_yards':('That is realized passing production, rather than a promise that the same total will recur.','Passing yardage has supplied a measurable scoring contribution alongside any rushing value.'),
 'rush_yards':('Rushing production provides another scoring path when passing alone is less productive.','Those rushing yards supplement the passing game; they are production, not a count of designed running plays.'),
 'fga':('Field-goal opportunities offer a scoring route beyond extra points, but attempts are not guaranteed makes.','That is a measure of kicking chances, not a claim about superior accuracy or future attempts.'),
 'pata':('Extra-point chances add scoring opportunities alongside field goals, without implying that the offense will sustain the same output.','Those opportunities complement field-goal work, although they are not interchangeable with longer successful kicks.'),
 'fg':('These are successful kicks, not a stable accuracy grade derived from a limited attempt total.','That is recorded kicking production; it does not prove a superior underlying success rate.'),
 'sacks':('Sacks have supplied scoring events without requiring a defensive touchdown.','That pass-rush production gives the fantasy score a path beyond return or recovery touchdowns.'),
 'takeaways':('These are interceptions plus opponent fumbles recovered, rather than every forced fumble.','Turnovers gained contributed to the result, but the observed recovery total is not guaranteed to repeat.'),
 'points_allowed':('Lower is favorable here: this is DST-charged points allowed under the scoring rules, not the opponent’s final scoreboard total.','This scoring measure rewards lower charged points allowed; it must not be read as the opponent’s final score.'),
 'fpts':('The total includes the retained defensive scoring components, rather than defense-versus-position scrimmage scoring.','This is full DST fantasy scoring under the existing rules, not a defense-versus-position matchup rating.')}

def catalog(p):
    pos=p['identity']['position'];name=p['identity']['name'];m=p['metrics'];primary=PRIMARY[pos];secondary=SECONDARY[pos]
    facts={};claims={}
    def fact(key,value,definition,source,**extra):
        entry=dict(value=value,definition=definition,observation_window=p['completed_window'],observed_weeks=p['observed_weeks'],games=p['games'],qualification=p['qualification'],source=source)
        entry.update(extra);facts[key]=entry;return key
    def claim(key,kind,variants,refs,**extra):
        claims[key]=dict(kind=kind,variants=variants,fact_ids=refs,**extra);return key
    fact('ranking',dict(position_rank=p['ranking']['pos_rank'],board_rank=p['ranking']['ppr_rank'],tier=p['tier'],projection=p['ranking']['projection']), 'Saved consensus position rank is distinct from PPR board order and measured opportunity rank.',p['source_context']['ranking_snapshot'])
    facts['ranking'].update(observation_window=[p['ranking_week']],observed_weeks=[],games=None,qualification='authenticated_ranking_snapshot')
    for metric,r in m.items():fact(metric,{k:r[k] for k in ['value','rank','tied','cohort','percentile']},r['definition'],r['source'],unit=r['label'])
    if p['production']:fact('production',p['production'],p['production']['definition'],'Authenticated 2001 exact-score ledgers')
    for metric,r in p['team'].items():fact('team_'+metric,r,r['definition'],'cohorts6912.teams',games=r['team_games'],observed_weeks=r['team_observed_weeks'],qualification='authenticated_calendar_team_contribution')
    football_meaningful=bool(primary in m and (m[primary]['value']>0 or m.get(secondary,{}).get('value',0)>0 or pos=='DST'))
    if not football_meaningful:
        if p['qualification']=='no_appearance':reason='No source-qualified appearance in the completed observation window; absence is not filled with invented zeros.'
        elif p['metrics']:reason='The recorded positional activity does not establish an offensive workload; measured zeros are preserved.'
        else:reason=' '.join(p['limitations']) or 'Verified compatible current-period evidence is unavailable.'
        argument=f"The saved ranking places {name} at {pos}{p['ranking']['pos_rank']}. {reason} The ranking can be displayed, but the available evidence does not support a confident explanation of its football basis."
        return dict(version=VERSION,key=p['key'],model_eligible=False,reason=reason,facts=facts,claims={},fallback=dict(argument=argument,concern='A player-specific football risk cannot be established from the qualified evidence.',outlook='Insufficient verified evidence to confirm or challenge this ranking.',stance='insufficient'),identity=p['identity'])
    chosen_peer=next((q for q in p['nearby_peers'] if q['distance']<=8),p['nearby_peers'][0] if p['nearby_peers'] else None)
    if p.get('cross_tier_peer') and m[primary]['band']=='strong':chosen_peer=p['cross_tier_peer']
    # A narrow football risk is selected from facts, never from generic sample-size boilerplate.
    risks=[]
    def risk(weight,key,text,refs):risks.append((weight,key,text,refs))
    if pos=='RB' and 'targets' in m and m['targets']['value']<=1:
        v=fmt(m['targets']['value']);risk(90,'limited_receiving',f'Only {v} targets per observed game limits the receiving contribution; that makes rushing production and scoring access more important to the ranking case.',['targets'])
    if pos in ['WR','TE'] and 'targets' in m and m['targets']['band']=='low':
        risk(87,'thin_target_role',f"At {fmt(m['targets']['value'])} targets per observed game, the receiving workload offers limited support for dependable catch-driven PPR production.",['targets'])
    zone='red_zone' if pos=='RB' else 'red_zone_targets'
    if pos in ['RB','WR','TE'] and zone in m and m[zone]['value']==0:
        risk(83,'no_zone_access','No recorded '+('red-zone carries or targets' if pos=='RB' else 'red-zone targets')+' in the observed games leaves scoring-zone support unproven; open-field work has to carry more of the case.',[zone])
    if pos=='RB' and all(k in m for k in ['inside10_carries','inside10_targets']) and m['inside10_carries']['value']+m['inside10_targets']['value']==0:
        risk(85,'no_inside10','No inside-the-10 carries or targets were recorded. The observed role therefore has not established that close-range scoring route.',['inside10_carries','inside10_targets'])
    if pos=='QB' and p.get('turnovers'):
        fact('turnovers',p['turnovers'],'Interceptions plus fumbles lost in the exact observed-game 2001 ledgers.','Authenticated 2001 exact-score ledgers')
        risk(91,'turnovers',f"{fmt(p['turnovers'])} interceptions and fumbles lost in these observed games reduced the scoring return; volume alone cannot cancel those mistakes.",['turnovers'])
    production=p['production']
    if production:
        tdkeys=['defensive_touchdowns','special_teams_touchdowns'] if pos=='DST' else ['rush_td','rec_td']
        tdpoints=sum(production['components'].get(k,0) for k in tdkeys);total=sum(x['points'] for x in production['weekly'])
        if tdpoints>0 and total>0 and (tdpoints/total>=.4 or pos=='DST'):
            fact('touchdown_points',dict(touchdown_points=tdpoints,total_points=total),'Awarded touchdown fantasy points / total points over exactly the selected observed games; no repeatability is assumed.','Authenticated 2001 components')
            risk(92 if tdpoints/total>=.4 else 75,'touchdown_concentration',f"Touchdowns supplied {fmt(tdpoints)} of the {fmt(total)} recorded fantasy points. That portion of production should not be treated as an assured weekly foundation.",['touchdown_points'])
        if p['games']>=2 and production['mean']<float(p['ranking']['projection'])*.65:
            risk(60,'production_gap',f"The {fmt(production['mean'])} recent fantasy points per game trails the saved {fmt(p['ranking']['projection'])} projection. The observed output alone does not close that gap.",['production','ranking'])
    if pos in ['RB','WR','TE'] and len(p.get('usage_weekly',[]))>=2:
        values=[r['receptions'] for r in p['usage_weekly']]
        if all(v is not None for v in values) and values[0]>values[-1] and values[0]>0 and values[-1]<=values[0]*.6:
            fact('reception_sequence',[dict(week=r['week'],receptions=r['receptions']) for r in p['usage_weekly']],'Recorded receptions in observed chronological games; not a prediction of an ongoing trend.',p['source_context']['usage_generation'])
            risk(65,'receiving_variation',f"Receptions fell from {fmt(values[0])} to {fmt(values[-1])} between the first and last observed games. The rushing or target case is firmer than assuming the earlier catch total every week.",['reception_sequence'])
        targets=[r['targets'] for r in p['usage_weekly']]
        if len(targets)>=3 and all(v is not None for v in targets) and all(a>=b for a,b in zip(targets,targets[1:])) and targets[-1]<targets[0]*.75:
            fact('target_sequence',[dict(week=r['week'],targets=r['targets']) for r in p['usage_weekly']],'Recorded target counts in chronological observed games; no future trend is extrapolated.',p['source_context']['usage_generation'])
            risk(70,'target_decline',f"Targets decreased from {fmt(targets[0])} to {fmt(targets[-1])} across the observed games. The early target peak is therefore a less secure assumption than the overall receiving role.",['target_sequence'])
    if pos=='K' and p.get('special'):
        v=[r['values']['fga'] for r in p['special']['weekly']]
        if max(v)>min(v):
            fact('fga_range',dict(low=min(v),high=max(v)),'Range of actual per-game field-goal attempts, not projected opportunities.','special6913.weekly')
            risk(80,'chance_variation',f"Field-goal attempts ranged from {fmt(min(v))} to {fmt(max(v))} across the observed games. The ranking depends on opportunities that were not supplied evenly.",['fga_range'])
        attempts=p['special']['totals']['fga'];makes=p['special']['totals']['fg']
        if attempts>makes:
            fact('missed_kicks',dict(attempts=attempts,makes=makes),'Field-goal makes and attempts; descriptive counts, not a stable skill or accuracy grade.','special6913.totals')
            risk(75,'unconverted_kicks',f"Only {fmt(makes)} of {fmt(attempts)} field-goal attempts became makes. Those are lost scoring chances, not enough evidence to assign a definitive accuracy skill grade.",['missed_kicks'])
    if pos=='DST' and 'points_allowed' in m and m['points_allowed']['band']=='low':
        risk(88,'charged_points',f"The defense was charged with {fmt(m['points_allowed']['value'])} points per game under DST scoring. That unfavorable allowance can offset sacks and takeaways.",['points_allowed'])
    if chosen_peer and secondary in m and secondary in chosen_peer['metrics'] and chosen_peer['consensus_rank']>p['ranking']['pos_rank'] and m[primary]['value']<chosen_peer['metrics'][primary]['value'] and m[secondary]['value']<chosen_peer['metrics'][secondary]['value']:
        risk(89,'peer_shortfall',f"{chosen_peer['name']} ranks lower in the consensus but recorded more on both matched comparison measures. These observed routes alone do not explain the higher fantasy slot.",['peer'])
    risks.sort(reverse=True)
    concern=risks[0] if risks else (0,'no_distinct_weakness','No distinct football weakness is established by the qualified observations; that is not a guarantee of future results.',[])
    strong=sum(m[k]['band']=='strong' and (m[k]['value']>0 or m[k]['direction']=='lower') for k in [primary,secondary,zone] if k in m)
    stance='supports' if m[primary]['band']=='strong' and strong>=2 and concern[0]<83 and p['games']>=2 else 'fragile' if m[primary]['band']=='low' and p['tier'] in ['A','B'] else 'mixed'
    if p['games']==1:stance='provisional'
    elif m[primary]['band']=='strong' and strong>=2 and p['tier'] in ['C','D','F'] and concern[0]<83 and p.get('cross_tier_peer') and secondary in p['cross_tier_peer']['metrics'] and m.get(secondary,{}).get('value',-1)>=p['cross_tier_peer']['metrics'][secondary]['value']:stance='upside'
    if pos=='RB' and len(p.get('usage_weekly',[]))>=2 and p['usage_weekly'][0].get('carries')==0 and p['usage_weekly'][-1].get('carries',0)>0 and stance in ['supports','upside']:stance='mixed'
    openings={
     'supports':('The evidence gives this ranking a concrete foundation: volume is supported by more than one path to fantasy scoring.','This ranking has measurable support because the role offers complementary sources of fantasy production, rather than one isolated result.'),
     'mixed':('The ranking has a defensible football case, but the measured role has strengths and trade-offs that deserve separate weight.','The useful question at this ranking is which parts of the observed role can support points, and which parts need more evidence.'),
     'fragile':('This high display tier asks for more than the main workload measure alone establishes; the supporting evidence needs to do meaningful work.','The ranking looks more fragile when its main opportunity measure is separated from the other ways the player can score.'),
     'upside':('The measured role supplies a reason to look beyond this modest display tier, without treating one workload measure as a new ranking.','There is a workload-based case for upside at this display tier, but the different scoring routes still need to be weighed together.'),
     'provisional':('This is a provisional account of one observed game: useful for describing the role on display, not for declaring a settled workload.','The one observed game shows how fantasy points could be produced here, while leaving the longer-term role unresolved.')}
    role=None
    if pos=='RB':
        sequence=[r.get('carries') for r in p.get('usage_weekly',[])]
        if len(sequence)>=2 and sequence[0]==0 and sequence[-1] and sequence[-1]>0:
            role=('The central question is whether the later rushing involvement describes his role; the earlier observed zero still matters.','The rushing case changed between observations, so the latest involvement deserves context rather than being treated as a settled workload.')
        elif m.get('targets',{}).get('value',0)<=1:
            role=('This is a rushing-led ranking case with limited receiving support, making carries and scoring-zone access especially consequential.','The role depends more on rushing than catches, so its yardage and scoring opportunities carry most of the argument.')
        elif m[primary]['band']=='strong' and m.get(secondary,{}).get('band')=='strong':
            role=('The ranking rests on complementary rushing and receiving roles, giving the observed workload more than one PPR scoring path.','Substantial rushing work and receiving involvement reinforce each other here; the ranking case is broader than a single weekly score.')
    elif pos in ['WR','TE']:
        if m[primary]['band']=='strong' and m.get('target_share',{}).get('band')=='strong':
            role=('Concentrated receiving chances are the strongest ranking argument: both target volume and share of the passing game matter here.','The receiving role has support from both volume and team involvement, rather than relying on offensive participation alone.')
        elif m.get(zone,{}).get('value',1)==0:
            role=('The receiving case rests on open-field involvement, with no recorded red-zone targets adding support in these observations.','Catch-driven production has to carry this receiving case because the observed games supplied no red-zone target route.')
    elif pos=='QB':
        if m.get('rush_yards',{}).get('band')=='strong':role=('Rushing production gives the quarterback ranking a second scoring route, so passing volume alone would miss part of the case.','The rushing contribution changes how to read this ranking: there is more to the observed production than passing opportunities.')
        else:role=('The quarterback case is primarily about passing opportunities and their scoring return; volume and mistakes need separate weight.','Passing work supplies the core of this quarterback argument, while realized output and turnovers determine how persuasive that work has been.')
    elif pos=='K':role=('The kicking case starts with available chances, separating field-goal opportunities from extra points and avoiding a premature accuracy verdict.','Opportunity supply is the basis for this kicker ranking argument; observed makes should not be turned into a definitive skill grade.')
    elif pos=='DST':role=('The defense’s fantasy case needs its scoring components separated: sacks, takeaways and charged points allowed do different jobs.','Defensive fantasy output is more useful when its sources are separated, rather than treating the latest point total as repeatable.')
    if role:openings[stance]=role
    if p['games']==1:openings[stance]=tuple('One-game observation: '+v[0].lower()+v[1:] for v in openings[stance])
    claim('opening','opening',list(openings[stance]),['ranking',primary]+([secondary] if secondary in m else []),stance=stance)
    supports=[]
    allowed=([primary,secondary,'passing_yards'] if pos=='QB' else [primary,secondary,zone,'receptions','snaps']) if pos not in ['K','DST'] else [primary,secondary,'fg' if pos=='K' else 'points_allowed','fpts']
    for metric in dict.fromkeys(allowed):
        if metric not in m or metric not in IMPLICATIONS:continue
        r=m[metric];percent=metric in ['target_share','snaps'];label=r['label'].replace(' / game',' per game').replace('/G',' per game').replace('Charged PA/G ↓','DST-charged points allowed per game')
        tied='joint ' if r['tied'] else ''
        number=fmt(r['value'],percent);group=pos+' comparison cohort'
        leads={
          'carries':f'Rushing workload averaged {number} carries per game',
          'targets':f'Receiving work averaged {number} targets per game',
          'target_share':f'The share of team targets was {number}',
          'snaps':f'Mean offensive snap share was {number}',
          'receptions':f'Catches averaged {number} per game',
          'red_zone':f'Red-zone carries plus targets averaged {number} per game',
          'red_zone_targets':f'Red-zone targets averaged {number} per game',
          'pass_attempts':f'Passing volume averaged {number} attempts per game',
          'passing_yards':f'Passing production averaged {number} yards per game',
          'rush_yards':f'Rushing production averaged {number} yards per game',
          'fga':f'Field-goal chances averaged {number} attempts per game',
          'pata':f'Extra-point chances averaged {number} attempts per game',
          'fg':f'Successful field goals averaged {number} per game',
          'sacks':f'Scoring sacks averaged {number} per game',
          'takeaways':f'Takeaways averaged {number} per game',
          'points_allowed':f'DST-charged points allowed averaged {number} per game',
          'fpts':f'Full DST fantasy scoring averaged {number} points per game'}
        implications=IMPLICATIONS[metric]
        if r['value']==0 and r['direction']!='lower':implications=('No such work was recorded, so this scoring route cannot supply positive support for the ranking.','That verified zero is evidence of an absent observed contribution, not an invented missing-game value.')
        refs=[metric]
        own_team=p['team'].get(primary)
        if metric==primary and own_team and own_team.get('rank')==1 and r['rank']>1 and r['percentile']>=.5 and p['tier'] in ['C','D','F']:
            team=p['identity']['team']
            implications=(f'That leads {team}’s calendar team table, but leading his own team is different from leading the qualified NFL group.',f'First on {team}’s calendar team table is a team-role finding, not a claim of league-leading opportunity volume.')
            refs.append('team_'+primary)
        variants=[f"{leads[metric]} ({tied}No. {r['rank']} of {r['cohort']} qualified {pos}s). {implications[0]}",f"{leads[metric]}, ranking {tied}No. {r['rank']} of {r['cohort']} qualified {pos}s. {implications[1]}"]
        supports.append(claim('metric_'+metric,'support',variants,refs,metric=metric))
    # Preserve the earlier observed zero when an apparently large last-game workload is concentrated.
    if pos=='RB' and len(p.get('usage_weekly',[]))>=2:
        values=[r['carries'] for r in p['usage_weekly']]
        if all(v is not None for v in values) and values[0]==0 and values[-1]>0:
            fact('carry_sequence',[dict(week=r['week'],carries=r['carries']) for r in p['usage_weekly']],'Actual observed carries in chronological games; a verified zero remains in the average.',p['source_context']['usage_generation'])
            supports.append(claim('role_change','support',[f"The first and last observed games recorded {fmt(values[0])} and {fmt(values[-1])} carries. The later outing shows a rushing path, while the earlier real zero still belongs in the average.",f"Rushing work changed from {fmt(values[0])} carries in the first observation to {fmt(values[-1])} in the last. That makes the later role worth watching without erasing the earlier zero."],['carry_sequence'],metric='role_change'))
    if production:
        supports.append(claim('production','support',[f"The same observed games produced {fmt(production['mean'])} fantasy points per game against a saved {fmt(p['ranking']['projection'])} projection. That separates realized scoring from the forward-looking consensus expectation.",f"Recent fantasy output averaged {fmt(production['mean'])}, while the saved projection is {fmt(p['ranking']['projection'])}. The projection is a separate expectation, not an extension of that measured average."],['production','ranking'],metric='production'))
    # A team-leading role is explicitly kept separate from the positional opportunity rank.
    team=p['team'].get(primary)
    if team and team.get('rank')==1 and m[primary]['percentile']<.5:
        supports.append(claim('team_vs_nfl','support',[f"Leading {p['identity']['team']}’s calendar {primary.replace('_',' ')} table does not make the workload league-leading: the qualified positional rate is still No. {m[primary]['rank']} of {m[primary]['cohort']}.",f"The team table puts him first in calendar {primary.replace('_',' ')} contribution, while the NFL positional rate ranks No. {m[primary]['rank']} of {m[primary]['cohort']}. Team leadership and league-wide volume answer different questions."],['team_'+primary,primary],metric='team_context'))
    peer=chosen_peer
    if peer:
        q=peer['metrics'][primary];mine=m[primary];both=secondary in peer['metrics'] and secondary in m
        fact('peer',dict(name=peer['name'],position=pos,rank=peer['consensus_rank'],tier=peer['tier'],primary=primary,own=mine['value'],peer_value=q['value'],secondary=secondary,own_secondary=m.get(secondary,{}).get('value'),peer_secondary=peer['metrics'].get(secondary,{}).get('value')), 'Direct peer rates require the same true position, exact observed weeks, game count and metric definition.','Existing retained 3001 cohort tables',peer_weeks=peer['weeks'],peer_games=peer['games'])
        label=m[primary]['label'].replace(' / game',' per game').replace('/G',' per game')
        units={'carries':'carries per game','targets':'targets per game','pass_attempts':'pass attempts per game','fga':'field-goal attempts per game','sacks':'sacks per game','rush_yards':'rushing yards per game','target_share':'of team targets','pata':'extra-point attempts per game','takeaways':'takeaways per game'}
        if both:
            suffix=f" and {fmt(m[secondary]['value'],secondary in ['snaps','target_share'])} versus {fmt(peer['metrics'][secondary]['value'],secondary in ['snaps','target_share'])} {units[secondary]}."
        else:suffix='.'
        comparison=f"Against {peer['name']} ({pos}{peer['consensus_rank']}, Tier {peer['tier']}) in the same observed games, the figures are {fmt(mine['value'])} versus {fmt(q['value'])} {units[primary]}"+suffix
        explanation='One rate alone does not settle their ranking difference.'
        if both:
            d1=mine['value']-q['value'];d2=m[secondary]['value']-peer['metrics'][secondary]['value']
            routes={'RB':('rushing volume','receiving involvement'),'WR':('target volume','team target share'),'TE':('target volume','team target share'),'QB':('passing volume','rushing production'),'K':('field-goal chances','extra-point chances'),'DST':('sacks','takeaways')}
            first,second=routes[pos]
            if abs(d1)<1e-9 and abs(d2)>1e-9:explanation=f'Equal {first} makes {second} the useful separator.'
            elif d1>0 and d2<0:explanation=f'More {first} comes with less {second}, a real trade-off.'
            elif d1<0 and d2>0:explanation=f'The {second} partly offsets the smaller {first} figure.'
            elif d1>0 and d2>0:explanation='Both observed figures are larger, although they do not settle every scoring component.'
            elif d1<0 and d2<0:explanation=f'The smaller {first} and {second} leave more of the ranking case to other evidence.'
            elif abs(d1)<1e-9 and abs(d2)<1e-9:explanation='Those measures do not separate the roles; other scoring components still matter.'
        claim('peer','peer',[comparison+' '+explanation,comparison+' '+explanation],['peer'],peer_key=peer['key'])
    conclusions={
     'supports':('Taken together, the measured scoring routes support the ranking more clearly than any single weekly point total.','The combined role is the reason to support this slot; no one metric needs to carry the whole argument.'),
     'mixed':('The most defensible reading is to credit the established role while keeping its weaker scoring routes in view.','This supports a qualified ranking argument, rather than a claim that every part of the role is equally secure.'),
     'fragile':('That balance makes the ranking more conditional than its display tier alone might suggest.','The available evidence calls for a cautious reading of the tier, rather than assuming its workload is already settled.'),
     'upside':('Those complementary opportunities make an upside argument possible without assigning a new rank or inventing a ceiling.','The role merits attention relative to the tier, while differences beyond workload still limit any direct ranking upgrade.'),
     'provisional':('The case is descriptive and provisional; these observed routes to points need further confirmation.','It is evidence of what happened in the observed game, rather than proof of a settled future role.')}
    inference_facts=['ranking',primary]+([secondary] if secondary in m else [])+([zone] if zone in m else [])
    claim('closing','closing',list(conclusions[stance]),inference_facts,stance=stance)
    claim('concern','concern',[concern[2],concern[2]],concern[3],risk=concern[1])
    outlooks={
      'supports':'The complementary measured role strongly supports this ranking; future point totals remain uncertain.',
      'mixed':'The evidence supplies partial support, but does not independently prove this exact ranking slot.',
      'fragile':'The ranking is fragile relative to the observed opportunity profile; stronger support is still needed.',
      'upside':'The role suggests upside relative to the display tier, without proving a specific higher ranking.',
      'provisional':'There is insufficient evidence for a confident ongoing-role conclusion; the observed-game case remains provisional.'}
    claim('outlook','outlook',[outlooks[stance],outlooks[stance]],inference_facts,stance=stance)
    # Very short catalogues stay honest rather than forcing a full argument.
    eligible=len(supports)>=3
    fallback=dict(argument=' '.join([claims['opening']['variants'][0],claims['metric_'+primary]['variants'][0],claims['closing']['variants'][0]]),concern=concern[2],outlook=outlooks[stance],stance=stance)
    strong_supports=['metric_'+id for id in dict.fromkeys([secondary,zone]) if id in m and m[id]['band']=='strong' and (m[id]['value']>0 or m[id]['direction']=='lower')]
    return dict(version=VERSION,key=p['key'],identity=p['identity'],ranking=p['ranking'],facts=facts,claims=claims,support_ids=supports,strong_support_ids=strong_supports,primary_id='metric_'+primary,peer_id='peer' if peer else None,model_eligible=eligible,stance=stance,fallback=fallback,reason=None if eligible else 'Insufficient complementary verified facts for a full narrative.')
