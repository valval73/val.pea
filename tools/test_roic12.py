"""Test du 14/12/2026 : que donnerait un seuil de ROIC 10 ans a 12 % au lieu de 15 % ?

On prend les actions refusees UNIQUEMENT parce que leur ROIC 10 ans (controle Baggr)
est entre 12 et 15 %, on les fait passer ce seul critere, puis on leur applique
toutes les autres regles du screener (qualite 4 ans, prix, rendement attendu,
rendement sans changement de multiple, moat, regularite, concurrents...).
Rien n'est ecrit dans data.js : resultat dans backtests/test_roic12.json.
"""
import json, re, sys, time
sys.path.insert(0, '.')
import fetch_fundamentals as ff

PAT = re.compile(r'ROIC 10 ans (1[234],\d+) % \(< 15 %\)')
band, autres = {}, {}
for t, v in ff.C10.items():
    if v.get('v') != 'ko':
        continue
    m = PAT.search(v.get('why', ''))
    if not m:
        continue
    roic10 = float(m.group(1).replace(',', '.'))
    (band if PAT.fullmatch(v['why']) else autres)[t] = {'roic10': roic10, 'why': v['why'], 'spread10': v.get('spread')}

print(f'{len(band)} actions bloquees seulement par un ROIC 10 ans de 12 a 15 % ; {len(autres)} bloquees aussi ailleurs')
sectors = ff.load_sectors_from_data_js()
_dj = open('data.js', encoding='utf-8').read()
NOMS = dict(re.findall(r"ticker:'([^']+)'[^\n]*?name:'([^']*)'", _dj))
out = []
for i, (t, info10) in enumerate(sorted(band.items())):
    sym = ff.YF_MAP.get(t)
    if not sym:
        out.append({'ticker': t, **info10, 'erreur': 'pas de symbole Yahoo'}); continue
    ff.C10[t] = {'v': 'ok', 'why': '', 'spread': info10['spread10']}
    try:
        r = ff.fetch_one(t, sym, sectors.get(t, ''))
    except Exception as e:
        out.append({'ticker': t, **info10, 'erreur': str(e)[:120]}); continue
    if not r:
        out.append({'ticker': t, **info10, 'erreur': 'pas de donnees'}); continue
    e = dict(r); e['ticker'] = t
    e['cto'] = 'compte-titres' in (sectors.get(t, '') or '')
    if e.get('irrn') is not None:
        e['irr'] = e['irrn']
    bloq = []
    if not e.get('qok'):
        bloq.append('qualite 4 ans : ' + (e.get('qwhy') or '?'))
    sig = 'avoid'
    if e.get('qok') and all(e.get(k) for k in ('price', 'dcfm', 'eh')):
        sig, _ = ff.derive_signal('C', e)
        hurdle = ff.IRR_MIN_BUY_CTO if e['cto'] else ff.IRR_MIN_BUY
        if e['price'] > e['eh']: bloq.append(f"prix {e['price']} > zone d'achat {e['eh']}")
        if e.get('irr') is None or e['irr'] < hurdle: bloq.append(f"rendement attendu {e.get('irr')} % < {hurdle} %")
        if e.get('rsm') is not None and e['rsm'] < ff.RSM_MIN: bloq.append(f"rendement sans multiple {e['rsm']} % < 8 %")
        if e.get('mscore') is None or e['mscore'] < ff.MOAT_MIN_BUY: bloq.append('moat non note ou < 3')
        if e.get('knife'): bloq.append('couteau qui tombe')
        if e.get('roict') == 'baisse': bloq.append('ROIC en baisse marquee')
        if e.get('q7') and e['q7'] != 'ok': bloq.append('concurrents : ' + str(e['q7']))
    out.append({'ticker': t, 'nom': NOMS.get(t, ''), **info10, 'signal': sig,
                'cours': e.get('price'), 'valeur': e.get('dcfm'), 'zone': e.get('eh'),
                'rendement': e.get('irr'), 'rsm': e.get('rsm'), 'croissance': e.get('gmod'),
                'pricee': e.get('gimp'), 'moat': e.get('mscore'), 'cto': e['cto'], 'bloque_par': bloq})
    if i % 5 == 4:
        time.sleep(2)

res = {'date': time.strftime('%Y-%m-%d'), 'regle_testee': 'ROIC 10 ans >= 12 % au lieu de 15 %',
       'n_bande': len(band), 'n_bloquees_ailleurs': len(autres),
       'achat_possible': [o['ticker'] for o in out if o.get('signal') == 'buy'],
       'resultats': out, 'bloquees_ailleurs': autres}
json.dump(res, open('backtests/test_roic12.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('achat possible :', res['achat_possible'])
for o in out:
    print(o['ticker'], o.get('roic10'), o.get('signal'), '|', '; '.join(o.get('bloque_par', [])) or o.get('erreur', ''))
