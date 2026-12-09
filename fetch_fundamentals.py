#!/usr/bin/env python3
"""
VAL.PEA -- Mise a jour automatique des donnees fondamentales
Declenche par GitHub Actions 2x/jour (7h + 17h35 Paris)
Met a jour : PE, PB, ROE, dividende, bilan, prochains resultats,
ainsi que le DCF (dcfb/dcfm/dcfu) et les zones d'achat (el/eh/stop/o1/o2).

Le DCF etait fige depuis la creation de chaque fiche (jamais recalcule --
audit du 26/08/2026). Il est maintenant recalcule a chaque run, avec une
vraie classification sectorielle (18 categories couvrant les 193 secteurs
reels du screener, contre 4/193 avant).
"""
import yfinance as yf
import re, json, sys, math, unicodedata
from datetime import datetime
import pytz

PARIS = pytz.timezone('Europe/Paris')

from tickers import YF_MAP, NON_EUR, PROMUS, check_coverage, purge_data_js
try:
    C10 = json.load(open('controle_10ans.json', encoding='utf-8')).get('res', {})
except Exception:
    C10 = {}
try:
    from official_growth import OFFICIAL_GROWTH
except Exception:
    OFFICIAL_GROWTH = {}
try:
    from moat import MOAT, MOAT_MIN_BUY
except Exception:
    MOAT, MOAT_MIN_BUY = {}, 3
try:
    from moat import MOAT_TRAJ
except Exception:
    MOAT_TRAJ = {}
IRR_MIN_BUY = 12.0   # decision du 06/11/2026, testee et gardee
IRR_MIN_BUY_CTO = 13.5   # 04/12/2026 : equivalent net du 12 % PEA (PFU 31,4 % en 2026)
RSM_MIN = 8.0            # 04/12/2026 : rendement minimal sans changement de multiple
MCAP_MIN = 500.0         # 04/12/2026 : capitalisation minimale en M EUR
try:
    from moat import UNCERTAINTY, MARGIN
except Exception:
    UNCERTAINTY, MARGIN = {}, {'moyenne': (0.25, 0.15)}

# ─── Classification sectorielle (mots-cles, couvre 193/193 secteurs reels
#      du screener -- audit du 26/08/2026 avait trouve 4/193 seulement) ───
def strip_accents(s):
    return ''.join(c for c in unicodedata.normalize('NFD', s) if unicodedata.category(c) != 'Mn')

# Regles prioritaires (1re correspondance gagnante). Avant le 04/10/2026,
# 'electrique'/'gaz industriels'/'energie' envoyaient Air Liquide,
# Schneider, Legrand et Rexel dans 'Energie' (PER juste 14, celui d'un
# petrolier) : leur valeur intrinseque etait divisee par ~2 et le
# screener les classait 'eviter'.
SECTOR_RULES = [
    ('gaz industriels', 'Industrie'), ('automatisation', 'Industrie'),
    ('electricite batiment', 'Industrie'), ('lng technology', 'Industrie'),
    ('luxe', 'Luxe'), ('maroquinerie', 'Luxe'), ('parfum', 'Luxe'),
    ('champagne', 'Luxe'), ('cosmetique', 'Luxe'), ('bijou', 'Luxe'),
    ('spiritueux', 'Luxe'), ('vins bordeaux', 'Luxe'), ('licences parfums', 'Luxe'),
    ('semi-conducteur', 'Semiconducteurs'), ('connecteurs rf', 'Semiconducteurs'),
    ('instruments mesure', 'Semiconducteurs'), ('instruments scientifiques', 'Semiconducteurs'),
    ('electronique embarquee', 'Semiconducteurs'), ('optique', 'Semiconducteurs'),
    ('saas', 'Logiciel'), ('erp cloud', 'Logiciel'), ('logiciel', 'Logiciel'),
    ('cybersecurite', 'Logiciel'), ('industrie digitale', 'Logiciel'),
    ('esn ', 'Logiciel'), ('services it', 'Logiciel'), ('services informatiques', 'Logiciel'),
    ('recrutement tech', 'Logiciel'), ('tech investissement', 'Logiciel'),
    ('visioconference', 'Logiciel'), ('diagnostic medical ia', 'Logiciel'),
    ('iot industriel', 'Logiciel'),
    ('biotech', 'Biotech'), ('pharma', 'Biotech'), ('homeopathie', 'Biotech'),
    ('radioenhancement', 'Biotech'), ('chimie pharmaceutique', 'Biotech'),
    ('laboratoires analyses', 'Biotech'), ('diagnostics medicaux', 'Biotech'),
    ('sante materiel medical', 'Biotech'), ('sante services', 'Biotech'),
    ('aviation', 'Defense'), ('aeronautique', 'Defense'), ('defense', 'Defense'),
    ('drones', 'Defense'), ('pyrotechnie', 'Defense'), ('simulation combat', 'Defense'),
    ('fixations aeronautiques', 'Defense'), ('usinage aeronautique', 'Defense'),
    ('ingenierie thermique spatial', 'Defense'), ('infrastructure aeroports', 'Defense'),
    ('transport aerien', 'Defense'),
    ('energie', 'Energie'), ('electrique', 'Energie'), ('electricite', 'Energie'), ('eolien', 'Energie'),
    ('solaire', 'Energie'), ('biogaz', 'Energie'), ('biomethane', 'Energie'),
    ('bienergie', 'Energie'), ('uranium', 'Energie'), ('gaz industriels', 'Energie'),
    ('lng technology', 'Energie'), ('membranes methaniers', 'Energie'),
    ('data energie', 'Energie'), ('data souterrain', 'Energie'), ('option achat gtt', 'Energie'),
    ('assurance', 'Financier'), ('banque', 'Financier'), ('paiements', 'Financier'),
    ('arbitrage', 'Financier'), ('holding', 'Financier'), ('avantages salariaux', 'Financier'),
    ('immobilier', 'Immobilier'), ('centres commerciaux', 'Immobilier'),
    ('entrepots logistiques', 'Immobilier'), ('retail parks', 'Immobilier'),
    ('promotion immobiliere', 'Immobilier'), ('tourisme residences', 'Immobilier'),
    ('ehpad', 'Immobilier'),
    ('dechets', 'Environnement'), ('recyclage', 'Environnement'),
    ('environnementaux', 'Environnement'), ('eau traitement', 'Environnement'),
    ('distribution eau', 'Environnement'), ('mesure pollution', 'Environnement'),
    ('eau & dechets', 'Environnement'),
    ('ferroviaire', 'Transport'), ('wagons fret', 'Transport'), ('logistique', 'Transport'),
    ('transit international', 'Transport'), ('ports logistique', 'Transport'),
    ('transport frigorifique', 'Transport'), ('commission fret', 'Transport'),
    ('bateaux', 'Transport'), ('catamarans', 'Transport'), ('propulsion velique', 'Transport'),
    ('camping-car', 'Transport'), ('vehicules loisirs', 'Transport'),
    ('telecom', 'Telecoms'), ('media', 'Telecoms'), ('communication', 'Telecoms'),
    ('publicite', 'Telecoms'), ('evenementiel', 'Telecoms'),
    ('distribution', 'Distribution'), ('ecommerce', 'Distribution'),
    ('agroalimentaire', 'Conso'), ('agriculture tropicale', 'Conso'),
    ('gastronomie', 'Conso'), ('brasseries', 'Conso'), ('restauration collective', 'Conso'),
    ('emballage', 'Conso'), ('electromenager', 'Conso'),
    ('bpo', 'Services'), ('services techniques', 'Services'), ('services collectifs', 'Services'),
    ('services location-entretien', 'Services'), ('tests & analyses', 'Services'),
    ('etudes de marche', 'Services'), ('construction & concessions', 'Services'),
    ('automobile', 'Automobile'), ('equipementier auto', 'Automobile'),
    ('plasturgie auto', 'Automobile'),
    ('hotellerie', 'Hotellerie'),
    ('industrie', 'Industrie'), ('engins manutention', 'Industrie'), ('fours industriels', 'Industrie'),
    ('isolation phonique', 'Industrie'), ('menuiserie', 'Industrie'), ('materiaux', 'Industrie'),
    ('plasturgie', 'Industrie'), ('pneumatiques', 'Industrie'), ('tubes acier', 'Industrie'),
    ('acier', 'Industrie'), ('tuyaux flexibles', 'Industrie'), ('films protection', 'Industrie'),
    ('cables', 'Industrie'), ('piscines acier', 'Industrie'), ('maintenance ascenseurs', 'Industrie'),
    ('materiel brasserie', 'Industrie'), ('chimie', 'Industrie'), ('conglomerat', 'Industrie'),
]
FAIR_PE = {
    'Luxe': 28, 'Semiconducteurs': 32, 'Logiciel': 26, 'Biotech': 24, 'Defense': 20,
    'Energie': 14, 'Financier': 12, 'Immobilier': 16, 'Environnement': 17, 'Transport': 15,
    'Telecoms': 14, 'Distribution': 16, 'Conso': 18, 'Services': 16, 'Automobile': 12,
    'Hotellerie': 18, 'Industrie': 18, 'default': 18,
}
DECOTE = {
    'Luxe': 0.22, 'Semiconducteurs': 0.28, 'Logiciel': 0.24, 'Biotech': 0.30, 'Defense': 0.16,
    'Energie': 0.20, 'Financier': 0.20, 'Immobilier': 0.20, 'Environnement': 0.17, 'Transport': 0.18,
    'Telecoms': 0.16, 'Distribution': 0.17, 'Conso': 0.16, 'Services': 0.16, 'Automobile': 0.20,
    'Hotellerie': 0.18, 'Industrie': 0.17, 'default': 0.18,
}

# Cas ou le libelle de secteur est ambigu (meme libelle, metiers differents)
TICKER_CAT = {'REXEL': 'Distribution'}  # distributeur, pas producteur d'electricite (ELEC)

def classify_sector(sector):
    s = strip_accents(sector or '').lower().strip()
    if s == 'it':
        return 'Logiciel'
    for kw, cat in SECTOR_RULES:
        if kw in s:
            return cat
    return 'default'

def load_sectors_from_data_js():
    """Lit le secteur de chaque ticker directement depuis data.js (source
    de verite : la taxonomie maison, pas celle -- differente -- de Yahoo)."""
    sectors = {}
    try:
        with open('data.js', 'r', encoding='utf-8') as f:
            content = f.read()
        for m in re.finditer(r"ticker:'([A-Z0-9]+)'.*?sector:'([^']*)'", content):
            sectors[m.group(1)] = m.group(2)
    except Exception as e:
        print(f"  WARN lecture secteurs: {e}")
    return sectors

def compute_dcf_and_zones(ticker, sector, price, info):
    """Recalcule le DCF (3 methodes consolidees) et les zones d'achat.
    Repris de zones_dynamiques.py (jamais branche en prod -- audit du
    26/08/2026), avec la classification sectorielle complete ci-dessus."""
    try:
        eps_ttm = info.get('trailingEps') or 0
        eps_fwd = info.get('forwardEps') or (eps_ttm * 1.08 if eps_ttm else 0)
        eps_growth = info.get('earningsGrowth') or info.get('revenueGrowth') or 0.05
        # earningsGrowth de yfinance est un YoY brut, parfois extreme (ex-effet
        # de base sur creux/rebond) -- sans plafond, un exposant sur 3 ans
        # (1+g)^3 peut exploser et inverser dcfb/dcfu (ex: LVMH dcfb>dcfu
        # constate en prod). Plafonne a une croissance soutenable long terme.
        eps_growth_proj = max(min(eps_growth, 0.25), -0.15)
        # yfinance renvoie desormais dividendYield en POURCENT (4.8 = 4,8 %),
        # deja corrige pour l'affichage le 09/09/2026 mais PAS ici : le
        # Gordon multipliait le cours par 4.8 au lieu de 0.048 (dividende
        # x100), ce qui envoyait la methode au plafond 2.2x du cours sur
        # tout l'univers -- cause principale des DCF a ~2x le cours
        # (audit du 04/10/2026). On prefere dividendRate (EUR/action).
        dividend = info.get('dividendYield') or 0
        if dividend > 0.30:
            dividend = dividend / 100
        div_rate = info.get('dividendRate') or 0
        roe = info.get('returnOnEquity') or 0
        book_value = info.get('bookValue') or 0
        pe_ttm = info.get('trailingPE') or (price / eps_ttm if eps_ttm else 0)

        cat = TICKER_CAT.get(ticker) or classify_sector(sector)
        pe_normal = FAIR_PE.get(cat, FAIR_PE['default'])
        decote = DECOTE.get(cat, DECOTE['default'])

        # Fair PE x BPA prevu N+1 -- valeur d'aujourd'hui, pas une projection
        # a 3 ans traitee a tort comme un prix actuel (cause reelle des DCF a
        # 3-5x le cours meme avec la croissance plafonnee -- audit du
        # 07/09/2026). Le PE sectoriel "normal" est deja une hypothese
        # generuse ; l'appliquer a un profit a 3 ans double l'optimisme.
        dcf_pe = pe_normal * eps_fwd if eps_fwd and eps_fwd > 0 else 0

        dcf_gordon = 0
        if dividend and dividend > 0.01 and price > 0:
            div_amount = div_rate if 0 < div_rate < price * 0.25 else price * dividend
            # Gordon-Shapiro = croissance PERPETUELLE du dividende : elle ne
            # peut pas depasser la croissance nominale long terme (~2-3 %).
            # Avant le 04/10/2026 : ke 8 % et g jusqu'a 7 % -> denominateur
            # de 1 %, soit 107x le dividende (TotalEnergies valorisee 380 EUR
            # avant plafond, DCF median 146 EUR pour un cours de 74 EUR).
            ke = 0.09
            g = max(min(eps_growth, 0.03), 0.0)
            dcf_gordon = div_amount * (1 + g) / (ke - g)

        dcf_pb = 0
        if roe and roe > 0.15 and book_value and book_value > 0:
            ke = 0.09
            dcf_pb = book_value * (roe / ke)

        # Garde-fou final : quelle que soit la cause (action decotee pour
        # raison specifique -- ex Air France, Atos, Worldline -- pas un
        # simple retard sectoriel), aucune methode individuelle ne doit
        # pousser le "juste prix" au-dela d'un multiple raisonnable du
        # cours actuel. Un DCF a 4-6x le cours n'est pas un signal
        # d'opportunite fiable, c'est un artefact de calcul -- audit du
        # 07/09/2026 (48/891 combinaisons testees hors [0.25x-2.5x]
        # avant ce garde-fou).
        def _clamp(v, lo=0.4, hi=2.2):
            if not v or v <= 0 or price <= 0: return v
            return max(min(v, price * hi), price * lo)
        dcf_pe = _clamp(dcf_pe)
        dcf_gordon = _clamp(dcf_gordon)
        dcf_pb = _clamp(dcf_pb)

        dcfs = [d for d in [dcf_pe, dcf_gordon, dcf_pb] if d > price * 0.3]
        if not dcfs:
            if pe_ttm and pe_ttm > 0:
                dcfs = [price * (pe_normal / pe_ttm)]
            else:
                return None

        dcfm = round(sum(dcfs) / len(dcfs), 2)
        dcfb = round(dcfm * 0.85, 2)
        dcfu = round(dcfm * 1.20, 2)

        el = round(dcfm * (1 - decote), 2)
        eh = round(dcfm * (1 - decote * 0.4), 2)
        stop = round(el * 0.88, 2)
        o1 = round(dcfm * 1.05, 2)
        o2 = round(dcfm * 1.20, 2)

        if not (el < eh and o1 > el):
            return None

        return {'dcfb': dcfb, 'dcfm': dcfm, 'dcfu': dcfu,
                'el': el, 'eh': eh, 'stop': stop, 'o1': o1, 'o2': o2,
                'sector_cat': cat}
    except Exception as e:
        print(f"  DCF SKIP {ticker}: {e}")
        return None

def compute_rsi(closes, period=14):
    """RSI (methode de Wilder), sans dependance pandas. closes = liste de
    cours de cloture du plus ancien au plus recent. Rend None si pas
    assez d'historique -- mieux vaut ne rien afficher qu'afficher un
    chiffre invente. Filtre les trous de cotation (NaN) en amont --
    trouve en verifiant ce meme risque apres l'incident Altman du
    08/09/2026 : un historique Yahoo troue peut sinon produire un NaN
    qui casse tout data.js."""
    closes = [c for c in closes if c is not None and not math.isnan(c)]
    if len(closes) < period + 1:
        return None
    deltas = [closes[i] - closes[i-1] for i in range(1, len(closes))]
    gains = [d if d > 0 else 0.0 for d in deltas]
    losses = [-d if d < 0 else 0.0 for d in deltas]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    val = round(100 - (100 / (1 + rs)), 1)
    return None if math.isnan(val) else val

def compute_ma(closes, window):
    closes = [c for c in closes if c is not None and not math.isnan(c)]
    if len(closes) < window:
        return None
    val = round(sum(closes[-window:]) / window, 2)
    return None if math.isnan(val) else val

def _get_row(df, *names):
    """Cherche une ligne de bilan/resultat en essayant plusieurs libelles
    possibles -- yfinance a change ses noms de champs selon les versions,
    et je n'ai pas d'acces reseau pour verifier en direct lesquels sont
    actifs. Renvoie la valeur la plus recente (1ere colonne) ou None.
    Traite NaN comme absent -- pandas utilise NaN (pas None) pour une
    case vide, et 'val is not None' laissait passer NaN, qui s'ecrivait
    ensuite tel quel dans data.js (litteral 'nan', invalide en JS) et
    cassait le chargement de tout le site -- incident du 08/09/2026."""
    if df is None or df.empty:
        return None
    for name in names:
        if name in df.index:
            try:
                val = df.loc[name].iloc[0]
                if val is None:
                    continue
                fval = float(val)
                if math.isnan(fval) or math.isinf(fval):
                    continue
                return fval
            except Exception:
                continue
    return None

def _get_row_prev(df, *names):
    """Meme chose mais pour l'annee precedente (2e colonne). Meme
    traitement NaN que _get_row (cf note ci-dessus)."""
    if df is None or df.empty or df.shape[1] < 2:
        return None
    for name in names:
        if name in df.index:
            try:
                val = df.loc[name].iloc[1]
                if val is None:
                    continue
                fval = float(val)
                if math.isnan(fval) or math.isinf(fval):
                    continue
                return fval
            except Exception:
                continue
    return None

def compute_roic(t):
    """ROIC = EBIT x (1 - taux d'impot) / (dette totale + capitaux propres
    - tresorerie), en %. Avant le 04/10/2026, roic etait une simple copie
    du ROE (et n'etait meme pas ecrit dans data.js : les valeurs affichees,
    ex. 1.06 pour TotalEnergies, etaient figees depuis la creation des
    fiches). Renvoie None si une donnee manque -- jamais de chiffre invente."""
    try:
        fin, bs = t.financials, t.balance_sheet
        ebit = _get_row(fin, 'EBIT', 'Operating Income')
        pretax = _get_row(fin, 'Pretax Income')
        tax = _get_row(fin, 'Tax Provision')
        debt = _get_row(bs, 'Total Debt') or 0
        equity = _get_row(bs, 'Stockholders Equity', 'Common Stock Equity')
        cash = _get_row(bs, 'Cash And Cash Equivalents',
                        'Cash Cash Equivalents And Short Term Investments') or 0
        if ebit is None or equity is None:
            return None
        rate = tax / pretax if (tax is not None and pretax and pretax > 0) else 0.25
        rate = min(max(rate, 0.0), 0.40)
        invested = debt + equity - cash
        if invested <= 0:
            return None
        v = round(ebit * (1 - rate) / invested * 100, 1)
        return v if -100 < v < 200 else None
    except Exception as e:
        print(f"  ROIC SKIP: {e}")
        return None

# ═══ FILTRE QUALITE QARP (regle ecrite validee par l'utilisatrice le 04/10/2026) ═══
# Tous obligatoires (hors banques/assurances, voir plus bas) :
#   1. ROIC hors ecart d'acquisition, MEDIANE sur les annees dispo (4 max) >= 15 %
#   2. ROIC avec ecart d'acquisition (mediane)                              >= 12 %
#   3. Conversion cash-flow libre / resultat net (cumul 4 ans)              >= 80 %
#   4. Dette nette / EBITDA (derniere annee)                                <= 2,5
#   5. Resultat d'exploitation positif chaque annee
#   6. Croissance du chiffre d'affaires (taux annuel moyen, 4 ans)         >= 3 %
#      (ajout 04/10 : ecarte les societes rentables mais sans croissance)
# Alarme (revue de these, pas un filtre) : Piotroski <= 4.
# Donnee manquante = filtre NON valide (jamais de qualite supposee).
Q_ROIC_X, Q_ROIC, Q_FCF, Q_ND, Q_GROWTH = 15.0, 12.0, 80.0, 2.5, 3.0
Q_ND_CYC = 2.0  # 30/10/2026 : dette nette / EBITDA moyen, cycliques

# Exceptions ECRITES, decidees par l'utilisatrice (pas de derogation au cas par cas) :
# la valeur reste eligible a l'argent neuf meme si elle echoue au filtre.
# 12/10/2026 : plus d'exception sans fin. Chaque exception porte une date
# d'expiration ; passee cette date, la valeur suit les regles comme les autres
# (decision de l'utilisatrice : "arreter de chercher des exceptions").
# 18/10/2026 : exception Air Liquide supprimee (decision : aucune exception).
# Le mecanisme reste dans le code mais la liste doit rester vide.
EXCEPTIONS = {}

def _row_series(df, *names):
    """Valeurs d'une ligne pour toutes les annees (plus recente d'abord),
    NaN filtres. Liste vide si la ligne est absente."""
    if df is None or getattr(df, 'empty', True):
        return []
    for name in names:
        if name in df.index:
            out = []
            for v in df.loc[name].tolist():
                try:
                    f = float(v)
                    out.append(None if (math.isnan(f) or math.isinf(f)) else f)
                except Exception:
                    out.append(None)
            return out
    return []

def _median(vals):
    v = sorted(x for x in vals if x is not None)
    if not v: return None
    n = len(v)
    return v[n//2] if n % 2 else (v[n//2-1] + v[n//2]) / 2

# ═══ 08/10/2026 : grilles dediees banques/assurances et foncieres ═══
# Le ROIC et la dette/EBITDA n'ont pas de sens pour un bilan de banque ou de
# fonciere. Criteres calculables avec les comptes publies (Yahoo) ; la
# solvabilite (CET1, Solvabilite II) et l'actif net reevalue officiel ne sont
# PAS disponibles : a verifier dans la contre-expertise (obligatoire avant achat).
FIN_R, FIN_G = 0.10, 0.02     # rendement exige banques/assurances (plus risque que 8,5 %)
Q_ROE, Q_ROE_MIN, Q_BVG = 10.0, 6.0, 2.0
Q_LTV, Q_ICR = 45.0, 2.5

def kind_of(sector, cat):
    s_ = (sector or '').lower()
    if cat == 'Financier' and ('banque' in s_ or 'assur' in s_):
        return 'Banque'
    if cat == 'Financier' and ('paiement' in s_ or 'avantages' in s_):
        return 'Services'   # metier de services : grille standard (ROIC)
    if cat == 'Immobilier' and not any(k in s_ for k in ('promotion', 'ehpad', 'maisons retraite', 'residences')):
        return 'Fonciere'
    return cat

def compute_quality_bank(t, res):
    try:
        fin, bs = t.financials, t.balance_sheet
        ni = _row_series(fin, 'Net Income Common Stockholders', 'Net Income')
        eq = _row_series(bs, 'Common Stock Equity', 'Stockholders Equity')
        sh = _row_series(bs, 'Ordinary Shares Number', 'Share Issued')
        n = min(len(ni), len(eq), 4)
        roes = [ni[i] / eq[i] * 100 for i in range(n) if ni[i] is not None and eq[i] and eq[i] > 0]
        nis = [x for x in ni[:4] if x is not None]
        bv = [(eq[i] / sh[i]) if (i < len(sh) and sh[i] and eq[i]) else eq[i] for i in range(n) if eq[i]]
        res['yrs'] = '|'.join(str(c.year) for c in list(fin.columns)[:4])
        res['nih'] = '|'.join('' if x is None else f"{x / 1e6:.0f}" for x in ni[:4])
        res['roem'] = round(_median(roes), 1) if roes else None
        res['roemin'] = round(min(roes), 1) if roes else None
        if len(bv) >= 2 and bv[-1] > 0 and bv[0] > 0:
            res['bvg'] = round(((bv[0] / bv[-1]) ** (1 / (len(bv) - 1)) - 1) * 100, 1)
        if len(nis) >= 3:
            res['regn'] = len(nis) - 1
            res['regu'] = res['nregu'] = sum(1 for i in range(len(nis) - 1) if nis[i] > nis[i + 1])
        if len(nis) >= 2 and nis[-1] > 0 and nis[0] > 0:
            res['nig'] = round(((nis[0] / nis[-1]) ** (1 / (len(nis) - 1)) - 1) * 100, 1)
        why = []
        if res['roem'] is None or res['roem'] < Q_ROE:          why.append(f"rentabilite fonds propres {res['roem']}%")
        if res['roemin'] is None or res['roemin'] < Q_ROE_MIN:  why.append(f"pire annee {res['roemin']}%")
        if not nis or any(x <= 0 for x in nis):                 why.append('perte sur 4 ans')
        if res.get('bvg') is None or res['bvg'] < Q_BVG:        why.append(f"croissance actif net {res.get('bvg')}%")
        res['qok'], res['qwhy'], res['grid'] = not why, ', '.join(why), 'banque'
    except Exception as e:
        res['qwhy'] = f'donnees indisponibles ({e})'[:80]
    return res

def compute_quality_re(t, res):
    try:
        fin, bs = t.financials, t.balance_sheet
        rev = _row_series(fin, 'Total Revenue', 'Operating Revenue')
        op = _row_series(fin, 'Operating Income', 'EBIT')
        ie = _row_series(fin, 'Interest Expense', 'Interest Expense Non Operating')
        debt = _row_series(bs, 'Total Debt')
        cash = _row_series(bs, 'Cash And Cash Equivalents')
        ta = _row_series(bs, 'Total Assets')
        g = lambda lst, i: lst[i] if i < len(lst) else None
        res['yrs'] = '|'.join(str(c.year) for c in list(fin.columns)[:4])
        res['revh'] = '|'.join('' if x is None else f"{x / 1e6:.0f}" for x in rev[:4])
        if g(debt, 0) is not None and g(ta, 0):
            res['ltv'] = round(((g(debt, 0) or 0) - (g(cash, 0) or 0)) / g(ta, 0) * 100, 1)
        if g(op, 0) and g(ie, 0):
            res['icr'] = round(g(op, 0) / abs(g(ie, 0)), 1)
        revs = [x for x in rev[:4] if x is not None]
        if len(revs) >= 2 and revs[-1] > 0 and revs[0] > 0:
            res['cagr'] = round(((revs[0] / revs[-1]) ** (1 / (len(revs) - 1)) - 1) * 100, 1)
        if len(revs) >= 3:
            res['regn'] = len(revs) - 1
            res['regu'] = sum(1 for i in range(len(revs) - 1) if revs[i] >= revs[i + 1])
        ops = [x for x in op[:4] if x is not None]
        why = []
        if res.get('ltv') is None or res['ltv'] > Q_LTV:   why.append(f"endettement/actifs {res.get('ltv')}%")
        if res.get('icr') is None or res['icr'] < Q_ICR:   why.append(f"couverture des interets {res.get('icr')}")
        if res.get('cagr') is None or res['cagr'] < 0:     why.append(f"loyers en baisse {res.get('cagr')}%")
        if not ops or any(x <= 0 for x in ops):             why.append('perte exploitation')
        res['qok'], res['qwhy'], res['grid'] = not why, ', '.join(why), 'fonciere'
    except Exception as e:
        res['qwhy'] = f'donnees indisponibles ({e})'[:80]
    return res

def value_bank_re(kind, info, res, unc):
    """Valeur centrale, scenarios et rendement attendu pour banques et foncieres."""
    bvps, p = info.get('bookValue'), res.get('price')
    if not bvps or bvps <= 0 or not p:
        return {}
    o = {'vmeth': 'pb', 'unc': unc}
    if kind == 'Banque':
        roe = res.get('roem')
        if roe is None:
            return {}
        f = lambda r_: bvps * max(0.3, (min(r_, 20) / 100 - FIN_G) / (FIN_R - FIN_G))
        c, lo_, hi_ = f(roe), f(roe - 3), f(roe + 2)
        o['irr'] = round((FIN_G + (min(roe, 20) / 100 - FIN_G) / (p / bvps)) * 100, 1)
    else:
        c, lo_, hi_ = bvps, bvps * 0.8, bvps * 1.1
        o['irr'] = round((res.get('yield') or 0) + 2.0, 1)   # rendement + indexation des loyers (approximatif)
    lo_m, hi_m = MARGIN.get(unc, (0.30, 0.20))
    o.update({'dcfm': round(c, 2), 'vpess': round(lo_, 2), 'vopt': round(hi_, 2),
              'el': round(c * (1 - lo_m), 2), 'eh': round(c * (1 - hi_m), 2),
              'stop': round(lo_ * 0.9, 2), 'o1': round(hi_, 2), 'o2': round(hi_ * 1.1, 2)})
    return o

def compute_quality(t, sector_cat):
    """Calcule les 5 criteres et renvoie un dict :
    roic (mediane avec ecart d'acquisition), roicx (sans), fcfc (%),
    nde (dette nette/EBITDA), qok (bool), qwhy (criteres en echec)."""
    res = {'roic': None, 'roicx': None, 'fcfc': None, 'nde': None, 'cagr': None,
           'nig': None, 'qok': False, 'qwhy': ''}
    if sector_cat == 'Banque':
        return compute_quality_bank(t, res)
    if sector_cat == 'Fonciere':
        return compute_quality_re(t, res)
    if sector_cat == 'Financier':
        # holdings : actif net reevalue non disponible -> hors filtre
        res['qwhy'] = 'holding (grille dediee a venir)'
        return res
    try:
        fin, bs, cf = t.financials, t.balance_sheet, t.cashflow
        ebit   = _row_series(fin, 'EBIT', 'Operating Income')
        opinc  = _row_series(fin, 'Operating Income', 'EBIT')
        pretax = _row_series(fin, 'Pretax Income')
        tax    = _row_series(fin, 'Tax Provision')
        ni     = _row_series(fin, 'Net Income', 'Net Income Common Stockholders')
        ebitda = _row_series(fin, 'EBITDA', 'Normalized EBITDA')
        debt   = _row_series(bs, 'Total Debt')
        eq     = _row_series(bs, 'Stockholders Equity', 'Common Stock Equity')
        cash   = _row_series(bs, 'Cash And Cash Equivalents',
                             'Cash Cash Equivalents And Short Term Investments')
        gw     = _row_series(bs, 'Goodwill', 'Goodwill And Other Intangible Assets')
        rev    = _row_series(fin, 'Total Revenue', 'Operating Revenue')
        fcf    = _row_series(cf, 'Free Cash Flow')
        if not fcf:
            ocf = _row_series(cf, 'Operating Cash Flow')
            capex = _row_series(cf, 'Capital Expenditure')
            fcf = [(o + c) if (o is not None and c is not None) else None
                   for o, c in zip(ocf, capex)]
        # 04/12/2026 (methode v2, question 4) : la remuneration en actions (SBC)
        # est un vrai cout pour l'actionnaire (dilution) mais n'apparait pas dans
        # le free cash flow. On la retire du FCF retenu pour la conversion cash.
        sbc = _row_series(cf, 'Stock Based Compensation')
        fcf_raw = list(fcf)
        if sbc:
            fcf = [(f - (sb or 0)) if f is not None else None
                   for f, sb in zip(fcf, sbc + [None] * max(0, len(fcf) - len(sbc)))]
            _pr = [(sb, f) for sb, f in zip(sbc[:4], fcf_raw[:4]) if sb is not None and f is not None]
            if _pr and sum(f for _, f in _pr) > 0:
                res['sbcr'] = round(sum(sb for sb, _ in _pr) / sum(f for _, f in _pr) * 100, 0)
        res['fcfa0'] = fcf[0] if fcf and fcf[0] is not None else None
        # Historique affiche dans la fiche (05/10/2026) : CA, resultat net,
        # cash-flow libre en millions, du plus recent au plus ancien.
        try:
            fmt_ = lambda lst: '|'.join('' if x is None else f"{x / 1e6:.0f}" for x in lst[:4])
            res['yrs'] = '|'.join(str(c.year) for c in list(fin.columns)[:4])
            res['revh'], res['nih'], res['fcfh'] = fmt_(rev), fmt_(ni), fmt_(fcf)
        except Exception:
            pass
        g = lambda lst, i: lst[i] if i < len(lst) else None
        n = min(len(ebit), len(eq)) if ebit and eq else 0
        roics, roicxs = [], []
        nopats, ics = {}, {}
        for i in range(min(n, 4)):
            e, q = g(ebit, i), g(eq, i)
            if e is None or q is None: continue
            pt, tx = g(pretax, i), g(tax, i)
            rate = tx / pt if (tx is not None and pt and pt > 0) else 0.25
            rate = min(max(rate, 0.0), 0.40)
            nopat = e * (1 - rate)
            ic = (g(debt, i) or 0) + q - (g(cash, i) or 0)
            if ic <= 0:
                # tresorerie > capitaux investis (ex. Adyen, Edenred : fonds clients
                # en caisse) : on ne deduit pas la tresorerie
                ic = (g(debt, i) or 0) + q
            if ic > 0:
                roics.append(nopat / ic * 100)
                nopats[i], ics[i] = nopat, ic
            icx = ic - (g(gw, i) or 0)
            if icx > 0:
                roicxs.append(nopat / icx * 100)
            elif ic > 0 and nopat > 0:
                # 20/10/2026 : ecarts d'acquisition > capitaux investis = capital
                # tangible nul ou negatif (Autodesk, Medpace, Gartner) : le ROIC hors
                # EA est infini, pas absent. On le compte 100 % au lieu de l'exclure.
                roicxs.append(100.0)
        res['roic'] = round(_median(roics), 1) if roics else None
        # 04/12/2026 (methode v2, question 5) : le ROIC tient-il ? Baisse marquee =
        # dernier exercice < 75 % de la mediane ET deux baisses d'affilee.
        _rs = [nopats[i] / ics[i] * 100 for i in sorted(nopats)]
        if len(_rs) >= 3:
            _md = _median(_rs)
            res['roic0'] = round(_rs[0], 1)
            if _md and _rs[0] < 0.75 * _md and _rs[0] < _rs[1] < _rs[2]:
                res['roict'] = 'baisse'
            elif _md and _rs[0] > 1.10 * _md and _rs[0] > _rs[1]:
                res['roict'] = 'hausse'
            else:
                res['roict'] = 'stable'
        res['roicx'] = round(_median(roicxs), 1) if roicxs else None
        # 17/10/2026 (lettre MasterBourse, cas Kri Kri) : rendement du capital
        # AJOUTE (ROIIC) = hausse du NOPAT / hausse des capitaux investis entre
        # l'exercice le plus ancien et le plus recent. Sert a ne pas punir une
        # entreprise dont le cash part en investissements bien rentables.
        res['roiic'] = None
        res['roiic_alert'] = False
        if 0 in nopats and len(nopats) >= 3:
            j = max(nopats)
            d_ic, d_np = ics[0] - ics[j], nopats[0] - nopats[j]
            if d_ic > 0.05 * ics[j] and d_np > 0:
                res['roiic'] = round(d_np / d_ic * 100, 1)
            # 18/10/2026 (signal "Atos" de la lettre MasterBourse) : l'entreprise a
            # investi nettement (+15 % de capitaux) pour un benefice d'exploitation
            # ajoute qui rapporte moins de 10 %, ou qui baisse. ALERTE, pas une vente :
            # a verifier par contre-expertise.
            if d_ic > 0.15 * ics[j] and (d_np <= 0 or d_np / d_ic < 0.10):
                res['roiic_alert'] = True
        _f4 = [x for x in fcf[:4] if x is not None]
        res['fcfs'] = sum(_f4) if len(_f4) >= 3 else None
        # Conversion cash : cumul sur les annees communes (plus robuste
        # qu'une mediane de ratios annuels quand une annee est atypique)
        pairs = [(f, r) for f, r in zip(fcf[:4], ni[:4]) if f is not None and r is not None]
        sni = sum(r for _, r in pairs)
        if pairs and sni > 0:
            res['fcfc'] = round(sum(f for f, _ in pairs) / sni * 100, 0)
        e0 = g(ebitda, 0)
        _eb = [x for x in ebitda[:4] if x is not None]
        if _eb and sum(_eb) > 0:
            res['nde_avg'] = round(((g(debt, 0) or 0) - (g(cash, 0) or 0)) / (sum(_eb) / len(_eb)), 2)
        if e0 and e0 > 0:
            res['nde'] = round(((g(debt, 0) or 0) - (g(cash, 0) or 0)) / e0, 2)
        revs = [x for x in rev[:4] if x is not None]
        nis = [x for x in ni[:4] if x is not None]
        if len(nis) >= 2 and nis[-1] > 0 and nis[0] > 0:
            res['nig'] = round(((nis[0] / nis[-1]) ** (1 / (len(nis) - 1)) - 1) * 100, 1)
        # Regularite (05/10/2026, methode Fournier) : annees de hausse du CA
        # et du benefice sur les 4 exercices publies (3 comparaisons).
        if len(revs) >= 3:
            res['regn'] = len(revs) - 1
            res['regu'] = sum(1 for i in range(len(revs) - 1) if revs[i] > revs[i + 1])
        if len(nis) >= 3:
            res['nregu'] = sum(1 for i in range(len(nis) - 1) if nis[i] > nis[i + 1])
        if len(revs) >= 2 and revs[-1] > 0 and revs[0] > 0:
            res['cagr'] = round(((revs[0] / revs[-1]) ** (1 / (len(revs) - 1)) - 1) * 100, 1)
        # 07/11/2026 (grille Fournier) : ALLOCATION DU CAPITAL et tendance, en
        # affichage seulement (pas de critere eliminatoire). 4 ans Yahoo.
        try:
            _sh = [x for x in _row_series(bs, 'Ordinary Shares Number', 'Share Issued')[:4] if x]
            if len(_sh) >= 2 and _sh[-1] > 0:
                res['shg'] = round(((_sh[0] / _sh[-1]) ** (1 / (len(_sh) - 1)) - 1) * 100, 1)
            _ocf = _row_series(cf, 'Operating Cash Flow')[:4]
            _cpx = _row_series(cf, 'Capital Expenditure')[:4]
            _pr = [(abs(c), o) for c, o in zip(_cpx, _ocf) if c is not None and o]
            if _pr and sum(o for _, o in _pr) > 0:
                res['capocf'] = round(sum(c for c, _ in _pr) / sum(o for _, o in _pr) * 100, 0)
            _nis4 = [x for x in ni[:4] if x is not None]
            _div = [abs(x) for x in _row_series(cf, 'Cash Dividends Paid', 'Common Stock Dividend Paid')[:4] if x is not None]
            _rb = [abs(x) for x in _row_series(cf, 'Repurchase Of Capital Stock', 'Common Stock Payments')[:4] if x is not None]
            if _nis4 and sum(_nis4) > 0:
                if _div: res['payo'] = round(sum(_div) / sum(_nis4) * 100, 0)
                res['rbk'] = round(sum(_rb) / sum(_nis4) * 100, 0) if _rb else 0
            _om = [(o / r * 100) if (o is not None and r) else None for o, r in zip(opinc[:4], rev[:4])]
            _om = [x for x in _om if x is not None]
            if len(_om) >= 2:
                res['om0'], res['om3'] = round(_om[0], 1), round(_om[-1], 1)
            # 04/12/2026 (methode v2, question 9) : marge actuelle / mediane des
            # exercices publies. > 1,2 = sommet : on valorise sur la marge mediane.
            _omd = _median(_om) if len(_om) >= 3 else None
            if _omd and _omd > 0 and _om[0] > 0:
                res['omr'] = round(_om[0] / _omd, 2)
        except Exception:
            pass
        ops = [x for x in opinc[:4] if x is not None]
        op_ok = bool(ops) and all(x > 0 for x in ops)
        why = []
        if res['roicx'] is None or res['roicx'] < Q_ROIC_X: why.append(f"ROIC hors EA {res['roicx']}")
        if res['roic'] is None or res['roic'] < Q_ROIC:     why.append(f"ROIC {res['roic']}")
        if res['fcfc'] is None or res['fcfc'] < Q_FCF:      why.append(f"cash {res['fcfc']}%")
        if res['nde'] is None or res['nde'] > Q_ND:         why.append(f"dette/EBITDA {res['nde']}")
        if not op_ok:                                       why.append('perte exploitation')
        if res['cagr'] is None or res['cagr'] < Q_GROWTH:   why.append(f"croissance CA {res['cagr']}%")
        res['qok'] = not why
        res['qwhy'] = ', '.join(why)
    except Exception as e:
        res['qwhy'] = f'donnees indisponibles ({e})'[:80]
    return res

# ═══ ETAPE 2 : JUSTE PRIX AJUSTE A LA QUALITE (valeurs qui passent le filtre) ═══
# Le PER sectoriel unique ne payait jamais la qualite (Hermes, ASML, L'Oreal
# toujours "cheres"). Modele a 2 etapes, standard en analyse :
#   - 10 ans de croissance partant de g1 = moyenne(croissance CA 4 ans,
#     croissance benefice 4 ans), bornee a [0 ; 12 %], qui ralentit
#     lineairement jusqu'a 2,5 % ;
#   - puis croissance perpetuelle 2,5 % ;
#   - la part du benefice distribuable = 1 - croissance / ROIC hors ecart
#     d'acquisition (borne a 60 % : la croissance organique se finance avec
#     du capital tangible, pas avec du goodwill) (une societe
#     a ROIC eleve finance sa croissance avec peu de capital : c'est
#     exactement la prime de qualite) ;
#   - actualisation 8,5 % (cout des fonds propres ; teste 8 / 8,5 / 9 % le
#     04/10 : 9 % jugeait TOUTES les valeurs de qualite surevaluees,
#     8 % trop genereux).
# Hypotheses volontairement prudentes : c'est une valeur de reference, pas
# une prediction. A 8,5 %, payer ce prix rapporte ~8,5 %/an si les hypotheses
# se realisent.
QV_R, QV_G2, QV_YEARS, QV_GMAX, QV_ROIC_CAP = 0.085, 0.025, 10, 0.12, 60.0


def growth_yahoo(cagr, nig):
    """21/10/2026 : croissance retenue sans communique officiel. Avant : moyenne
    (CA, benefice net) -- un benefice qui repart d'un point bas (Sulzer, MT Hojgaard,
    GoDaddy) gonflait la croissance projetee sur 10 ans. Desormais la moyenne ne
    peut jamais depasser la croissance du chiffre d'affaires : un benefice ne
    croit pas durablement plus vite que les ventes."""
    gs = [x for x in (cagr, nig) if x is not None]
    if not gs:
        return None
    m = sum(gs) / len(gs)
    return min(m, cagr) if cagr is not None else m

def growth_recent(res, info):
    """03/12/2026 (decision de Val, screener « en beton ») : la croissance d'une
    moyenne 4 ans peut ne plus exister (cas Evolution : +12 %/an sur 4 ans mais
    +0,2 % en 2025 ; Deckers : 14,7 %/an mais objectif abaisse a ~4 %). On
    retient donc la PLUS BASSE de : moyenne 4 ans, derniere annee publiee,
    dernier trimestre sur un an (Yahoo revenueGrowth). Plancher 0 applique
    ensuite par l'appelant."""
    out = []
    try:
        r = [float(x) for x in str(res.get('revh') or '').split('|') if x not in ('', 'None')]
        if len(r) >= 2 and r[1] > 0:
            out.append((r[0] / r[1] - 1) * 100)
    except ValueError:
        pass
    q = (info or {}).get('revenueGrowth')
    if isinstance(q, (int, float)):
        out.append(q * 100)
    return min(out) if out else None

def growth_floor(g, res, info):
    """Applique growth_recent : jamais plus que la croissance recente."""
    gr = growth_recent(res, info)
    if g is None:
        return gr
    return g if gr is None else min(g, gr)

def qarp_value(eps_fwd, eps_ttm, cagr, nig, roic_pct, g1_override=None, r=None, g2=None):
    # 22/11/2026 : g2 = croissance d'arrivee et perpetuelle (2,5 % par defaut).
    # Le scenario de rupture d'un moat en erosion utilise g1 = -5 %, g2 = 0.
    R = QV_R if r is None else r
    G2 = QV_G2 if g2 is None else g2
    if roic_pct is None:
        return None
    if g1_override is not None:
        g1 = g1_override
    else:
        g_ = growth_yahoo(cagr, nig)
        if g_ is None:
            return None
        g1 = max(0.0, min(g_ / 100, QV_GMAX))
    # Benefice de depart : le BPA prevu par les analystes, plafonne a +10 %
    # au-dessus de ce que donne le BPA publie x (1+g1). Teste le 04/10 : le
    # BPA prevu brut de Yahoo gonflait certaines valeurs de 50 a 100 %
    # (Thales, Ipsen, FDJ) -- les previsions sont structurellement optimistes.
    if eps_fwd and eps_fwd > 0 and eps_ttm and eps_ttm > 0:
        eps = min(eps_fwd, eps_ttm * (1 + g1) * 1.10)
    elif eps_ttm and eps_ttm > 0:
        eps = eps_ttm * (1 + g1)
    else:
        return None
    roic = max(min(roic_pct, QV_ROIC_CAP) / 100, 0.10)
    pay2 = max(0.2, min(1.0, 1 - G2 / roic))
    v, e = 0.0, eps
    for t_ in range(1, QV_YEARS + 1):
        # croissance qui ralentit lineairement de g1 vers 2,5 % en 10 ans
        # (une croissance forte constante 10 ans surevaluait Thales, GTT...)
        g = g1 + (G2 - g1) * (t_ - 1) / (QV_YEARS - 1)
        e *= (1 + g)
        pay = max(0.2, min(1.0, 1 - g / roic))
        v += e * pay / (1 + R) ** t_
    tv = e * (1 + G2) * pay2 / (R - G2)
    v += tv / (1 + R) ** QV_YEARS
    return v

# Retenue a la source standard sur dividendes par place (non recuperable en PEA).
# Source : Lightyear, centre d'aide 'Impots sur les dividendes' (08/10/2026) ; Italie 26 % (taux legal).
WHT = {'DE': 26.375, 'AS': 15.0, 'MC': 19.0, 'MI': 26.0, 'CO': 27.0, 'ST': 30.0,
       'HE': 35.0, 'OL': 25.0, 'BR': 30.0, 'PA': 0.0}

# 09/10/2026 : les tres fortes croissances (ASML 25 %, Rheinmetall 36 %) etaient
# toutes ramenees a 12 %, ce qui sous-estimait ces entreprises. Regle : au-dela
# de 12 %, on retient la MOITIE de l'excedent, plafond 20 %, et seulement si
# la croissance vient d'un communique officiel, avec une rentabilite du capital
# >= 20 % et un moat >= 4 (une croissance forte durable exige un avantage
# durable). Sinon : 12 % comme avant. Retourne (croissance utilisee, plafond
# du scenario optimiste).
QV_GMAX_HI = 20.0

def effective_growth(g, roic, moat_score, official):
    cap = QV_GMAX * 100
    if g <= cap:
        return g, cap
    if official and roic and roic >= 20 and moat_score and moat_score >= 4:
        return min(QV_GMAX_HI, cap + 0.5 * (g - cap)), QV_GMAX_HI
    return cap, cap

def expected_return(eps_fwd, eps_ttm, g_pct, roic_pct, price):
    """Rendement annuel attendu si on achete au cours actuel et que la
    croissance retenue se realise (taux qui egalise valeur et cours).
    Plus parlant qu'une 'valeur centrale' : 'a 169 EUR, Air Liquide
    rapporterait environ 6 %/an, contre 8,5 % exiges' (07/10/2026)."""
    if not price or g_pct is None:
        return None
    f = lambda r: qarp_value(eps_fwd, eps_ttm, None, None, roic_pct, g1_override=g_pct / 100, r=r)
    lo, hi = 0.03, 0.25
    try:
        if f(lo) is None or f(lo) < price or f(hi) > price:
            return None
        for _ in range(40):
            mid = (lo + hi) / 2
            if f(mid) > price:
                lo = mid
            else:
                hi = mid
        return round((lo + hi) / 2 * 100, 1)
    except Exception:
        return None

def normalized_eps(t, info):
    """BPA publie, remplace par le BPA median 4 ans s'il est plus eleve.
    05/10/2026, cas Universal Music : BPA 12 mois ecrase par des elements
    exceptionnels (PER 78 contre 13 attendu) -> valeur estimee a 4 EUR pour un
    cours de 14 EUR. Garde-fou : le BPA median n'est retenu que s'il reste
    sous 1,2 x le BPA prevu (evite un nombre d'actions mal compte par Yahoo,
    ex. societes a 2 categories d'actions)."""
    ttm, fwd = info.get('trailingEps'), info.get('forwardEps')
    try:
        ni = _row_series(t.financials, 'Net Income', 'Net Income Common Stockholders')
        sh = info.get('sharesOutstanding')
        vals = sorted(x for x in ni[:4] if x is not None)
        if not vals or not sh or not fwd or fwd <= 0:
            return ttm
        n = len(vals)
        med = (vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2) / sh
        if med > 0 and med <= fwd * 1.2 and (not ttm or med > ttm):
            return med
    except Exception as e:
        print(f"  EPS normalise SKIP: {e}")
    return ttm

# 19/10/2026 : grille des cycliques. Un benefice de haut de cycle, prolonge
# 10 ans, gonfle la valeur (cas BTP, ingenierie, aeronautique, semi-conducteurs).
# On valorise sur le benefice MOYEN des exercices publies (au plus le benefice
# actuel), avec une croissance plafonnee et la marge de securite la plus large.
CYC_GMAX = 4.0  # (19/10/2026 : plus utilise, la croissance suit la regle commune)
# Secteurs dont le libelle contient un mot cyclique mais dont l'activite ne l'est
# pas (verifie le 19/10/2026) : luxe automobile, equipement electrique, aromes,
# concessions autoroutieres et aeroportuaires.
import os, re as _re_ce
from datetime import date as _date_ce
_CE_CACHE = None
def ce_recente_non_cassee(ticker, jours=90):
    """Date de la derniere contre-expertise si elle est recente et non 'cassee' (la fiche applique intacte/fragilisee), sinon None."""
    global _CE_CACHE
    if _CE_CACHE is None:
        _CE_CACHE = {}
        try:
            txt = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'contre_expertises.js'), encoding='utf-8').read()
            for m in _re_ce.finditer(r"""^\s*,?\s*['"]?([A-Z0-9.]+)['"]?\s*:\s*\[\s*\{\s*['"]?date['"]?\s*:\s*['"](\d{4}-\d{2}-\d{2})['"]\s*,\s*['"]?concl['"]?\s*:\s*['"](\w+)['"]""", txt, _re_ce.M):
                # 20/10/2026 : une contre-expertise peut confirmer que la donnee est fausse
                # ("garde_alerte": true) : elle ne leve alors pas l'alerte analystes
                _bloc = txt[m.end():m.end() + 6000].split('date', 1)[0]
                _CE_CACHE[m.group(1)] = (m.group(2), m.group(3), 'garde_alerte' in _bloc)
        except Exception:
            pass
    d = _CE_CACHE.get(ticker)
    if not d or d[1] not in ('intacte', 'fragilisee') or (len(d) > 2 and d[2]):
        return None
    try:
        if (_date_ce.today() - _date_ce.fromisoformat(d[0])).days > jours:
            return None
    except ValueError:
        return None
    return d[0]

NON_CYCLIQUES = {'RACE', 'SU', 'RBT', 'DG'}


def cycle_eps(t, info):
    try:
        ni = [x for x in _row_series(t.financials, 'Net Income', 'Net Income Common Stockholders')[:4] if x is not None]
        sh = info.get('sharesOutstanding')
        if len(ni) >= 3 and sh:
            return sum(ni) / len(ni) / sh
    except Exception:
        pass
    return None


def implied_growth(eps_fwd, eps_ttm, roic_pct, price):
    """Croissance de depart (%/an, ralentissant vers 2,5 % sur 10 ans) que
    le cours ACTUEL suppose, avec le meme modele et le meme taux de 8,5 %.
    C'est la question utile : 'est-ce realiste ?' plutot qu'une zone d'achat
    qui depend d'hypotheses cachees (methode 'reverse DCF', 05/10/2026)."""
    if not price or price <= 0 or roic_pct is None:
        return None
    f = lambda g: qarp_value(eps_fwd, eps_ttm, None, None, roic_pct, g1_override=g)
    lo, hi = -0.05, 0.30
    vlo, vhi = f(lo), f(hi)
    if vlo is None or vhi is None:
        return None
    if price <= vlo:
        return -5.0
    if price >= vhi:
        return 30.0
    for _ in range(40):
        mid = (lo + hi) / 2
        if f(mid) < price:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2 * 100, 1)

def zones_from_value(v, price, cat):
    """Memes regles de zones que compute_dcf_and_zones, a partir d'une valeur."""
    v = max(min(v, price * 3.0), price * 0.3)
    decote = DECOTE.get(cat, DECOTE['default'])
    dcfm = round(v, 2)
    el = round(dcfm * (1 - decote), 2)
    return {'dcfm': dcfm, 'dcfb': round(dcfm * 0.85, 2), 'dcfu': round(dcfm * 1.20, 2),
            'el': el, 'eh': round(dcfm * (1 - decote * 0.4), 2), 'stop': round(el * 0.88, 2),
            'o1': round(dcfm * 1.05, 2), 'o2': round(dcfm * 1.20, 2)}

# ═══ ETAPE 4 : indicateurs affiches autrefois figes (crees a la main) ═══
def compute_extras(t, info):
    """Recalcule les indicateurs de la fiche qui n'etaient jamais mis a jour.
    None si incalculable : la fiche affiche alors un tiret, pas un faux chiffre."""
    x = {}
    def sv(v, mult=1, dec=1):
        try:
            f = float(v) * mult
            return None if (math.isnan(f) or math.isinf(f)) else round(f, dec)
        except Exception:
            return None
    x['ps'] = sv(info.get('priceToSalesTrailing12Months'), 1, 2)
    x['roa'] = sv(info.get('returnOnAssets'), 100)
    x['de'] = sv(info.get('debtToEquity'), 0.01, 2)
    x['cr'] = sv(info.get('currentRatio'), 1, 2)
    try:
        fin, cf = t.financials, t.cashflow
        ebit = _get_row(fin, 'EBIT', 'Operating Income')
        intr = _get_row(fin, 'Interest Expense', 'Interest Expense Non Operating')
        rev = _get_row(fin, 'Total Revenue')
        capex = _get_row(cf, 'Capital Expenditure')
        da = _get_row(cf, 'Depreciation And Amortization', 'Depreciation Amortization Depletion')
        fcf = _get_row(cf, 'Free Cash Flow')
        mcap = info.get('marketCap')
        ev = info.get('enterpriseValue')
        if ebit and intr and abs(intr) > 0:
            x['ic'] = round(ebit / abs(intr), 1)
        if fcf is not None and mcap:
            x['fcf'] = round(fcf / mcap * 100, 1)
        if capex is not None and rev:
            x['capr'] = round(abs(capex) / rev * 100, 1)
        if capex is not None and da:
            x['capda'] = round(abs(capex) / abs(da), 2)
        if ev and ebit and ebit > 0:
            x['ev_ebit'] = round(ev / ebit, 1)
    except Exception as e:
        print(f"  EXTRAS SKIP: {e}")
    for k in ('ic', 'fcf', 'capr', 'capda', 'ev_ebit'):
        x.setdefault(k, None)
    return x

def compute_piotroski(t, info):
    """F-Score de Piotroski (0-9). Echoue proprement (None) si le bilan
    n'a pas assez d'historique -- mieux vaut ne rien afficher qu'un faux
    chiffre. A verifier sur le premier run reel (cf note plus haut)."""
    try:
        bs = t.balance_sheet
        inc = t.financials
        cf = t.cashflow
        if bs is None or bs.empty or inc is None or inc.empty:
            return None

        total_assets = _get_row(bs, 'Total Assets')
        total_assets_prev = _get_row_prev(bs, 'Total Assets')
        net_income = _get_row(inc, 'Net Income', 'Net Income Common Stockholders')
        ocf = _get_row(cf, 'Operating Cash Flow', 'Total Cash From Operating Activities', 'Cash Flow From Continuing Operating Activities')
        ltd = _get_row(bs, 'Long Term Debt', 'Long Term Debt And Capital Lease Obligation')
        ltd_prev = _get_row_prev(bs, 'Long Term Debt', 'Long Term Debt And Capital Lease Obligation')
        cur_assets = _get_row(bs, 'Total Current Assets', 'Current Assets')
        cur_liab = _get_row(bs, 'Total Current Liabilities', 'Current Liabilities')
        cur_assets_prev = _get_row_prev(bs, 'Total Current Assets', 'Current Assets')
        cur_liab_prev = _get_row_prev(bs, 'Total Current Liabilities', 'Current Liabilities')
        shares = _get_row(bs, 'Share Issued', 'Ordinary Shares Number')
        shares_prev = _get_row_prev(bs, 'Share Issued', 'Ordinary Shares Number')
        gross_profit = _get_row(inc, 'Gross Profit')
        gross_profit_prev = _get_row_prev(inc, 'Gross Profit')
        revenue = _get_row(inc, 'Total Revenue')
        revenue_prev = _get_row_prev(inc, 'Total Revenue')
        net_income_prev = _get_row_prev(inc, 'Net Income', 'Net Income Common Stockholders')

        if total_assets is None or net_income is None or total_assets_prev is None:
            return None

        roa = net_income / total_assets if total_assets else None
        roa_prev = (net_income_prev / total_assets_prev) if (net_income_prev is not None and total_assets_prev) else None

        score = 0
        # Rentabilite (4 points)
        if roa is not None and roa > 0: score += 1
        if ocf is not None and ocf > 0: score += 1
        if roa is not None and roa_prev is not None and roa > roa_prev: score += 1
        if ocf is not None and net_income is not None and ocf > net_income: score += 1
        # Levier / liquidite (3 points)
        if ltd is not None and ltd_prev is not None and ltd <= ltd_prev: score += 1
        if cur_assets and cur_liab and cur_assets_prev and cur_liab_prev:
            if (cur_assets/cur_liab) > (cur_assets_prev/cur_liab_prev): score += 1
        if shares is not None and shares_prev is not None and shares <= shares_prev * 1.01: score += 1
        # Efficacite operationnelle (2 points)
        if gross_profit and revenue and gross_profit_prev and revenue_prev:
            if (gross_profit/revenue) > (gross_profit_prev/revenue_prev): score += 1
        if revenue and revenue_prev and total_assets_prev:
            if (revenue/total_assets) > (revenue_prev/total_assets_prev): score += 1
        return score
    except Exception as e:
        print(f"  Piotroski SKIP: {e}")
        return None

def compute_altman_z(t, info, price, shares_out):
    """Z-Score d'Altman. Meme reserve que Piotroski sur les noms de
    champs yfinance. Formule standard (entreprises industrielles cotees)."""
    try:
        bs = t.balance_sheet
        inc = t.financials
        if bs is None or bs.empty or inc is None or inc.empty:
            return None

        total_assets = _get_row(bs, 'Total Assets')
        cur_assets = _get_row(bs, 'Total Current Assets', 'Current Assets')
        cur_liab = _get_row(bs, 'Total Current Liabilities', 'Current Liabilities')
        total_liab = _get_row(bs, 'Total Liab', 'Total Liabilities Net Minority Interest')
        retained_earnings = _get_row(bs, 'Retained Earnings')
        ebit = _get_row(inc, 'EBIT', 'Operating Income')
        revenue = _get_row(inc, 'Total Revenue')

        if not total_assets or not total_liab:
            return None

        working_capital = (cur_assets - cur_liab) if (cur_assets is not None and cur_liab is not None) else 0
        market_cap = (price * shares_out) if (price and shares_out) else info.get('marketCap')

        A = working_capital / total_assets
        B = (retained_earnings or 0) / total_assets
        C = (ebit or 0) / total_assets
        D = (market_cap / total_liab) if (market_cap and total_liab) else 0
        E = (revenue or 0) / total_assets

        z = 1.2*A + 1.4*B + 3.3*C + 0.6*D + 1.0*E
        if math.isnan(z) or math.isinf(z):
            return None
        return round(z, 2)
    except Exception as e:
        print(f"  Altman SKIP: {e}")
        return None

def safe(v, d=0, dec=2):
    try:
        f = float(v)
        if math.isnan(f) or math.isinf(f): return d
        return round(f, dec)
    except: return d

def pct(v, d=0): return safe(v * 100 if v else 0, d, 1)


# ═══ 07/10/2026 : multiples historiques et 2e methode de valeur ═══
def hist_multiples(t, info):
    """PER, cours/cash libre et VE/EBITDA a chaque cloture annuelle publiee
    (jusqu'a 4 ans), puis leur mediane. Permet de dire 'PER 17 contre 24 en
    moyenne pour cette entreprise' au lieu d'un bareme general."""
    out = {'pe_h': None, 'pfcf_h': None, 'eveb_h': None, 'hn': 0, 'pe_lo': None}
    try:
        fin, bs, cf = t.financials, t.balance_sheet, t.cashflow
        h = t.history(period='5y', interval='1wk', auto_adjust=False)  # 11/10/2026 : cours bruts (les cours ajustes des dividendes sous-estimaient les PER passes)
        if fin is None or fin.empty or h is None or h.empty:
            return out
        closes = h['Close']
        try:
            closes.index = closes.index.tz_localize(None)
        except Exception:
            pass
        # comptes dans une autre devise que le cours (ex. TotalEnergies en USD) :
        # on convertit le cours dans la devise des comptes a chaque date
        fc_, c_ = info.get('financialCurrency'), info.get('currency')
        if fc_ and c_ and fc_ != c_:
            try:
                fx = yf.Ticker(f'{c_}{fc_}=X').history(period='5y', interval='1wk')['Close']
                try:
                    fx.index = fx.index.tz_localize(None)
                except Exception:
                    pass
                fx = fx.reindex(closes.index, method='nearest')
                if fx.isna().all():
                    raise ValueError('fx vide')
                closes = closes * fx
            except Exception:
                out['hcur'] = 1
                return out
        ni = _row_series(fin, 'Net Income', 'Net Income Common Stockholders')
        ebitda = _row_series(fin, 'EBITDA', 'Normalized EBITDA')
        fcf = _row_series(cf, 'Free Cash Flow')
        sh = _row_series(bs, 'Ordinary Shares Number', 'Share Issued')
        debt = _row_series(bs, 'Total Debt')
        cash = _row_series(bs, 'Cash And Cash Equivalents', 'Cash Cash Equivalents And Short Term Investments')
        g = lambda lst, i: lst[i] if i < len(lst) else None
        pes, pfs, evs = [], [], []
        for i, col in enumerate(list(fin.columns)[:4]):
            try:
                dt = col.to_pydatetime().replace(tzinfo=None) if hasattr(col, 'to_pydatetime') else col
                px_ = closes[closes.index <= dt]
                if px_.empty:
                    continue
                px = float(px_.iloc[-1])
            except Exception:
                continue
            n_ = g(sh, i) or info.get('sharesOutstanding')
            if not n_:
                continue
            mcap = px * n_
            if g(ni, i) and g(ni, i) > 0:
                pes.append(mcap / g(ni, i))
            if g(fcf, i) and g(fcf, i) > 0:
                pfs.append(mcap / g(fcf, i))
            if g(ebitda, i) and g(ebitda, i) > 0:
                evs.append((mcap + (g(debt, i) or 0) - (g(cash, i) or 0)) / g(ebitda, i))
        med = lambda v: round(sorted(v)[len(v) // 2] if len(v) % 2 else (sorted(v)[len(v) // 2 - 1] + sorted(v)[len(v) // 2]) / 2, 1) if v else None
        ok = lambda v: [x for x in v if 0 < x < 300]
        out.update({'pe_h': med(ok(pes)), 'pfcf_h': med(ok(pfs)), 'eveb_h': med(ok(evs)), 'hn': len(pes),
                    # 11/10/2026 : PER le plus bas des clotures (repere d'entree)
                    'pe_lo': round(min(ok(pes)), 1) if len(ok(pes)) >= 3 else None})
    except Exception as e:
        print(f"  HIST SKIP: {e}")
    return out

def news_titles(t, n=3):
    """Titres d'actualite recents (Yahoo) : 'titre|lien|source' separes par ' ;; '."""
    out = []
    try:
        for it in (t.news or [])[:8]:
            c = it.get('content', it) if isinstance(it, dict) else {}
            title = c.get('title') or it.get('title')
            url = ((c.get('canonicalUrl') or {}).get('url') if isinstance(c.get('canonicalUrl'), dict) else None) \
                or ((c.get('clickThroughUrl') or {}).get('url') if isinstance(c.get('clickThroughUrl'), dict) else None) \
                or it.get('link') or ''
            prov = ((c.get('provider') or {}).get('displayName') if isinstance(c.get('provider'), dict) else None) \
                or it.get('publisher') or ''
            if title:
                clean = lambda x: str(x).replace("'", "’").replace('|', '/').replace(';;', ';').replace('\\', ' ')[:200]
                out.append(clean(title) + '|' + clean(url) + '|' + clean(prov))
            if len(out) >= n:
                break
    except Exception as e:
        print(f"  NEWS SKIP: {e}")
    return ' ;; '.join(out)

def news_google(name, n=3):
    """Repli (11/10/2026) : Yahoo renvoie souvent zero titre pour les valeurs
    europeennes. Flux RSS Google Actualites, en francais, 7 derniers jours.
    On ecarte les pages de cotation (objectif de cours, fiche societe...) et on
    garde les plus recentes."""
    import urllib.request, urllib.parse, re as _re, xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime
    junk = _re.compile(r"objectif de cours|consensus|cours de bourse|cotation|secteur d|actionnaire|"
                       r"fiche|historique|dividende [0-9]{4}|\b[A-Z]{2}[0-9]{10}\b|forum", _re.I)
    rows = []
    try:
        q = urllib.parse.quote('"%s" when:7d' % name)
        url = 'https://news.google.com/rss/search?q=%s&hl=fr&gl=FR&ceid=FR:fr' % q
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        root = ET.fromstring(urllib.request.urlopen(req, timeout=15).read())
        cl = lambda x, m: str(x or '').replace("'", "’").replace('|', '/').replace(';;', ';').replace('\\', ' ')[:m]
        for it in root.iter('item'):
            title = it.findtext('title') or ''
            src = it.findtext('source') or ''
            if src and title.endswith(' - ' + src):
                title = title[:-len(src) - 3]
            if not title or junk.search(title):
                continue
            try:
                ts = parsedate_to_datetime(it.findtext('pubDate')).timestamp()
            except Exception:
                ts = 0
            rows.append((ts, cl(title, 200) + '|' + cl(it.findtext('link'), 1000) + '|' + cl(src, 60)))
    except Exception as e:
        print(f"  NEWS GOOGLE SKIP {name}: {e}")
    rows.sort(key=lambda r: -r[0])
    return ' ;; '.join(r[1] for r in rows[:n])

def div_history(t, price):
    """11/10/2026 : rendement du dividende compare a sa mediane (jusqu'a 10 ans).
    Prix repere = dividende des 12 derniers mois / rendement median."""
    out = {'div12': None, 'dy_med': None, 'dy_n': 0}
    try:
        d = t.dividends
        if d is None or d.empty or not price:
            return out
        try:
            d.index = d.index.tz_localize(None)
        except Exception:
            pass
        h = t.history(period='10y', interval='1mo', auto_adjust=False)['Close']  # 11/10/2026 : cours bruts (sinon rendements passes surestimes : TTE 8,6 % au lieu de ~5,5 %)
        try:
            h.index = h.index.tz_localize(None)
        except Exception:
            pass
        import pandas as _pd
        now = _pd.Timestamp.now()
        div12 = float(d[d.index > now - _pd.DateOffset(years=1)].sum())
        ys = []
        for y in range(now.year - 10, now.year):
            dy = float(d[(d.index.year == y)].sum())
            px = h[h.index.year == y]
            if dy > 0 and len(px):
                ys.append(dy / float(px.mean()) * 100)
        if div12 > 0 and len(ys) >= 5:
            ys.sort()
            n = len(ys)
            out.update({'div12': round(div12, 3), 'dy_n': n,
                        'dy_med': round(ys[n // 2] if n % 2 else (ys[n // 2 - 1] + ys[n // 2]) / 2, 2)})
    except Exception as e:
        print(f"  DIV SKIP: {e}")
    return out

# ═══ 13/10/2026 : 3e methode, INDEPENDANTE de la croissance ═══
# Les methodes 1 (actualisation) et 2 (PER de sortie) partagent la meme
# croissance et le meme BPA : leur accord n'est pas une vraie confirmation.
# Valeur de rendement (Greenwald, "earnings power value") : ce que vaut
# l'entreprise si elle ne grandit plus jamais = resultat d'exploitation moyen
# (4 ans, lisse les cycles) apres impot, divise par le taux exige (8,5 %),
# + tresorerie - dette. Le cours au-dessus = ce qu'on paie pour la croissance.
# Compte la tresorerie, que les methodes par le BPA oublient (cas Neurones).
def epv_value(t, info, r=None):
    R = QV_R if r is None else r
    try:
        fin, bs = t.financials, t.balance_sheet
        ebit = [x for x in _row_series(fin, 'EBIT', 'Operating Income')[:4] if x is not None]
        sh = info.get('sharesOutstanding')
        if len(ebit) < 3 or not sh:
            return None
        pretax = _row_series(fin, 'Pretax Income')
        tax = _row_series(fin, 'Tax Provision')
        rates = [min(max(tx / pt, 0.0), 0.40) for tx, pt in zip(tax[:4], pretax[:4]) if pt and pt > 0 and tx is not None]
        rate = sorted(rates)[len(rates) // 2] if rates else 0.25
        # 13/10/2026, contre-expertise de la methode :
        # 1) tresorerie AVEC placements a court terme (sinon oubliee) ;
        # 2) seule la tresorerie EXCEDENTAIRE compte : on garde 5 % du CA pour
        #    l'exploitation, et on retire les avances des clients (ingenierie :
        #    Technip Energies encaisse avant de construire, cet argent est du) ;
        # 3) part des minoritaires retiree (Neurones : ~16 % du resultat).
        cash = (_row_series(bs, 'Cash Cash Equivalents And Short Term Investments', 'Cash And Cash Equivalents') or [0])[0] or 0
        debt = (_row_series(bs, 'Total Debt') or [0])[0] or 0
        rev = (_row_series(fin, 'Total Revenue', 'Operating Revenue') or [0])[0] or 0
        adv = (_row_series(bs, 'Current Deferred Revenue', 'Current Deferred Liabilities') or [0])[0] or 0
        excess = max(0.0, cash - 0.05 * rev - max(adv, 0))
        ni_c = _row_series(fin, 'Net Income Common Stockholders', 'Net Income')
        ni_t = _row_series(fin, 'Net Income Including Noncontrolling Interests')
        share = 1.0
        if ni_c and ni_t and ni_t[0] and ni_t[0] > 0 and ni_c[0] and 0 < ni_c[0] <= ni_t[0]:
            share = ni_c[0] / ni_t[0]
        v = (sum(ebit) / len(ebit) * (1 - rate) / R * share + excess - debt) / sh
        return v if v > 0 else None
    except Exception as e:
        print(f"  EPV SKIP: {e}")
        return None

def mult_value(eps_fwd, eps_ttm, g_pct, pe_exit, payout, years=5, r=QV_R, gmax=None, pe_cap=20.0):
    """Methode 2 (multiples) : benefice qui croit de g pendant 5 ans,
    dividendes encaisses, puis revente au PER habituel de l'entreprise
    (borne 10-30), le tout actualise a 8,5 %."""
    if not pe_exit or g_pct is None:
        return None
    base = None
    g1 = max(0.0, min(g_pct, gmax if gmax else QV_GMAX * 100)) / 100
    if eps_fwd and eps_fwd > 0 and eps_ttm and eps_ttm > 0:
        base = min(eps_fwd, eps_ttm * (1 + g1) * 1.10)
    elif eps_ttm and eps_ttm > 0:
        base = eps_ttm * (1 + g1)
    if not base:
        return None
    pay = max(0.0, min(payout or 0.0, 0.9))
    v, e = 0.0, base
    for t_ in range(1, years + 1):
        if t_ > 1:
            e *= (1 + g1)
        v += e * pay / (1 + r) ** t_
    # 11/10/2026 : PER de revente plafonne a 20 (25 pour un moat de 5), meme si
    # l'entreprise s'est payee plus cher : un multiple eleve n'est jamais garanti.
    v += e * max(10.0, min(pe_exit, pe_cap)) / (1 + r) ** years
    return v

def fetch_one(ticker, yf_sym, sector):
    result = {'ticker': ticker, 'updated': datetime.now(PARIS).isoformat()}
    # Place de cotation (05/10/2026) : toutes les valeurs sont eligibles PEA
    # (siege UE/EEE), mais un courtier n'ouvre pas forcement toutes les bourses.
    _PL = {'PA': 'Paris', 'AS': 'Amsterdam', 'BR': 'Bruxelles', 'LS': 'Lisbonne',
           'DE': 'Francfort', 'MI': 'Milan', 'MC': 'Madrid', 'HE': 'Helsinki',
           'CO': 'Copenhague', 'ST': 'Stockholm', 'OL': 'Oslo'}
    _suf = yf_sym.rsplit('.', 1)[-1] if '.' in yf_sym else ''
    result['place'] = _PL.get(_suf, _suf or '?')
    try:
        t = yf.Ticker(yf_sym)
        info = t.info
        result['price']   = safe(info.get('currentPrice') or info.get('regularMarketPrice'))
        if result['price'] <= 0:
            # Repli : .info peut revenir vide pour un ticker donne sans
            # lever d'erreur (cas reel observe sur EL.PA -- audit du
            # 04/09/2026). history() est un endpoint different, plus
            # fiable pour un simple cours de cloture.
            try:
                h = t.history(period='2d')
                if not h.empty:
                    result['price'] = safe(h['Close'].iloc[-1])
            except Exception:
                pass
        # regularMarketChangePercent est DEJA en % (ex. 0.85) : pct() le
        # multipliait par 100 -> fiches affichant '+84,6 % aujourd'hui' (05/10/2026)
        result['chg']     = safe(info.get('regularMarketChangePercent', 0), 0, 2)
        result['pe']      = safe(info.get('trailingPE') or info.get('forwardPE'))
        result['pe_fwd']  = safe(info.get('forwardPE'))
        result['pb']      = safe(info.get('priceToBook'))
        result['ps']      = safe(info.get('priceToSalesTrailing12Months'))
        result['ev_ebitda']= safe(info.get('enterpriseToEbitda'))
        result['roe']     = pct(info.get('returnOnEquity', 0))
        result['margin']  = pct(info.get('profitMargins', 0))
        result['gm']      = pct(info.get('grossMargins', 0))
        result['debt']    = safe(info.get('debtToEquity', 0) / 100)
        result['revg']    = pct(info.get('revenueGrowth', 0))
        result['epsg']    = pct(info.get('earningsGrowth', 0))
        # dividendYield de yfinance est deja exprime en pourcentage direct
        # (ex: 3.05 pour 3.05%), pas en fraction -- utiliser pct() ici
        # multipliait par 100 une deuxieme fois (LVMH affichait 305%,
        # Credit Agricole 910%, sur pres de la moitie de l'univers --
        # signale par l'utilisatrice le 09/09/2026, trouve via GTT).
        result['yield']   = safe(info.get('dividendYield', 0), 0, 1)
        result['payout']  = pct(info.get('payoutRatio', 0))
        result['beta']    = safe(info.get('beta'))
        result['b52h']    = safe(info.get('fiftyTwoWeekHigh'))
        result['b52l']    = safe(info.get('fiftyTwoWeekLow'))
        result['fcur'] = info.get('financialCurrency') or ''
        result['nb_analysts'] = int(safe(info.get('numberOfAnalystOpinions', 0), 0, 0))
        result['target_price'] = safe(info.get('targetMeanPrice'))
        result['recommendation'] = info.get('recommendationKey', '')
        # DCF + zones d'achat (recalcule desormais a chaque run -- avant
        # ces valeurs etaient figees depuis la creation de la fiche)
        if result['price'] > 0:
            dcf = compute_dcf_and_zones(ticker, sector, result['price'], info)
            if dcf:
                result.update({k: v for k, v in dcf.items() if k != 'sector_cat'})
                print(f"  OK {ticker} [{dcf['sector_cat']}]: PE={result['pe']} ROE={result['roe']}% "
                      f"DCF={dcf['dcfm']}€ Zone={dcf['el']}-{dcf['eh']}€")
            else:
                print(f"  OK {ticker}: PE={result['pe']} ROE={result['roe']}% (DCF non calculable)")
        # RSI + moyennes mobiles (recalcules a chaque run -- avant geles
        # depuis la creation de chaque fiche, cf audit du 08/09/2026)
        try:
            hist = t.history(period='1y')
            if not hist.empty and len(hist) > 15:
                closes = hist['Close'].tolist()
                rsi = compute_rsi(closes)
                mm50 = compute_ma(closes, 50)
                mm200 = compute_ma(closes, 200)
                if rsi is not None: result['rsi'] = rsi
                if mm50 is not None: result['mm50'] = mm50
                if mm200 is not None: result['mm200'] = mm200
                # 11/10/2026 : variation sur 5 seances ; au-dela de 10 %, on
                # recupere les titres d'actualite Yahoo (gratuit, sans IA)
                if len(closes) >= 6 and closes[-6]:
                    result['chg5'] = round((closes[-1] / closes[-6] - 1) * 100, 1)
                    if abs(result['chg5']) >= 10:
                        result['news5'] = news_titles(t) or news_google(info.get('longName') or info.get('shortName') or ticker)
                        print(f"  NEWS {ticker} ({result['chg5']}%): {result['news5'][:160] or 'aucun titre'}")
        except Exception as e:
            print(f"  RSI/MM SKIP {ticker}: {e}")
        # Piotroski + Altman Z (a verifier sur le premier run reel --
        # voir reserve dans compute_piotroski/compute_altman_z)
        pio = compute_piotroski(t, info)
        shares_out = info.get('sharesOutstanding')
        alt = compute_altman_z(t, info, result['price'], shares_out)
        if pio is not None: result['pio'] = pio
        if alt is not None: result['alt'] = alt
        # Filtre qualite QARP (ROIC median 4 ans, cash, dette)
        cat = TICKER_CAT.get(ticker) or classify_sector(sector)
        kind = kind_of(sector, cat)
        result.update(compute_quality(t, kind if kind in ('Banque', 'Fonciere') else cat if kind != 'Services' else 'Services'))
        result.update(hist_multiples(t, info))
        result.update(div_history(t, result.get('price')))
        # Croissance officielle (communiques) prioritaire sur Yahoo, y compris
        # pour le critere 'croissance >= 3 %' du filtre qualite
        off = OFFICIAL_GROWTH.get(ticker)
        if off:
            result['gused'], result['gsrc'] = off[0], 'communique ' + off[2]
            parts = [x for x in (result.get('qwhy') or '').split(', ')
                     if x and not x.startswith('croissance CA')]
            if off[0] < Q_GROWTH:
                parts.append(f"croissance officielle {off[0]}%")
            result['qok'] = not parts
            result['qwhy'] = ', '.join(parts)
        else:
            _g = growth_floor(growth_yahoo(result.get('cagr'), result.get('nig')), result, info)
            result['gused'] = round(_g, 1) if _g is not None else None
            result['gsrc'] = 'yahoo (plus basse : 4 ans / derniere annee / dernier trimestre)'
        # Valeur "limite" (05/10/2026, cas Vinci : croissance 2,6 % pour une
        # barre a 3 %) : un SEUL critere en echec -> reste hors filtre, mais
        # signalee "a surveiller" au lieu d'etre ignoree.
        # Cycliques exclus (grille dediee a venir) : un ROIIC mesure entre un
        # creux et un haut de cycle ne prouve rien (cas Air France, Elmos).
        _cyc = re.search(r"a[ée]rien|semi-conducteur|auto|pneumat|chimie|acier|m[ée]tau|minier|mines|[ée]nergie|p[ée]trol|mat[ée]riaux|ciment|construction &|yacht|catamaran|maritime|promotion immobili|a[ée]ronauti|\bLNG\b|GNL|m[ée]thanier",
                         sector or '', re.I) and ticker not in NON_CYCLIQUES
        # 19/10/2026 : fiches promues du radar (secteur Yahoo en anglais) : on lit
        # l'industrie Yahoo, plus fine que le secteur.
        if not _cyc and ticker in PROMUS:
            _cyc = re.search(r"semiconductor|aerospace|auto|steel|alumin|copper|gold|silver|mining|metals|oil|gas|coal|"
                             r"chemical|building materials|construction|airline|marine|shipping|lumber|paper|"
                             r"farm & heavy|recreational vehicle|residential",
                             info.get('industry') or '', re.I)
        # 30/10/2026 : etiquette cyclique sur toutes les valeurs (avant : seulement
        # celles valorisees, d'ou TotalEnergies affichee sans etiquette)
        if _cyc and not result.get('grid'):
            result['grid'] = 'cyclique'
        # 30/10/2026 : grille des cycliques. La croissance du CA sur 4 exercices
        # mesure le cycle, pas l'entreprise (cas TotalEnergies : -11,5 %/an depuis
        # le pic de 2022, alors que le T3 2026 est record). Pour une cyclique, ce
        # critere est remplace par la dette : dette nette <= 2 x EBITDA MOYEN des
        # exercices publies (une cyclique meurt de sa dette au creux du cycle).
        if _cyc and kind not in ('Banque', 'Fonciere'):
            _p = [x for x in (result.get('qwhy') or '').split(', ') if x and not x.startswith('croissance')]
            _na = result.get('nde_avg')
            if _na is None or _na > Q_ND_CYC:
                _p.append(f'dette/EBITDA moyen {_na}')
            result['qok'] = not _p
            result['qwhy'] = ', '.join(_p)
        _fails = [x for x in (result.get('qwhy') or '').split(', ') if x]
        # "Limite" = un seul critere manque ET de peu (sinon 34 valeurs
        # etaient signalees au premier essai, dont des reculs de -11 %).
        def _close(f):
            import re as _re
            m = _re.search(r"(-?\d+(?:\.\d+)?)", f.split(' ')[-1])
            if not m:
                return False
            v = float(m.group(1))
            if f.startswith('croissance'):   return v >= Q_GROWTH - 1.0
            if f.startswith('rentabilite fonds propres'): return v >= Q_ROE - 2.0
            if f.startswith('couverture des interets'):   return v >= Q_ICR - 0.5
            if f.startswith('ROIC hors EA'): return v >= Q_ROIC_X - 2.0
            # 18/10/2026 : pas de tolerance sur le ROIC total (prix des rachats
            # inclus) : c'est un fait, pas une approximation (cas Novonesis).
            if f.startswith('ROIC'):         return False
            if f.startswith('cash'):         return v >= Q_FCF - 10.0
            if f.startswith('dette'):        return v <= Q_ND + 0.5
            return False
        result['near'] = (not result.get('qok') and len(_fails) == 1 and _close(_fails[0]))
        # 17/10/2026 : regle du reinvestissement. Cash < seuil comme SEUL
        # critere en echec, mais capital ajoute rentable (ROIIC >= seuil ROIC)
        # et cash libre cumule positif -> "a surveiller", jamais "achat".
        _ri = result.get('roiic')
        result['reinv'] = bool(not result.get('qok') and not _cyc and len(_fails) == 1
                               and _fails[0].startswith('cash')
                               and _ri is not None and _ri >= Q_ROIC_X
                               and (result.get('fcfs') or 0) > 0)
        if result['reinv']:
            result['near'] = True
            result['qwhy'] = _fails[0] + f' mais reinvesti a {_ri}% (regle reinvestissement)'
        result.pop('fcfs', None)
        if ticker in EXCEPTIONS and not result.get('qok'):
            _why, _until = EXCEPTIONS[ticker]
            if datetime.now().date().isoformat() <= _until:
                result['qok'] = True
                result['qwhy'] = 'EXCEPTION jusqu au ' + _until + ' (' + _why + ') : ' + result.get('qwhy', '')
            else:
                result['qwhy'] = 'exception expiree le ' + _until + ' : ' + result.get('qwhy', '')
        if pio is not None and pio <= 4:
            result['alarm'] = f'Piotroski {pio}/9'
        # 03/12/2026 (decision de Val) : controle de la qualite sur 10 ans (Baggr).
        # Yahoo ne donne que 4 ans ; une qualite qui ne tient pas sur 10 ans sort
        # du filtre, sans exception. 'court' (< 10 ans de comptes) : jugee sur
        # la periode disponible, signalee. ROIC - WACC sur 10 ans affiche comme marqueur.
        # 04/12/2026 (methode v2) : capitalisation en millions d'euros (taux approximatifs,
        # suffisants pour un seuil de 500 M EUR : liquidite et frais d'achat).
        _FX = {'EUR': 1, 'USD': 0.92, 'CHF': 1.05, 'GBP': 1.17, 'GBp': 0.0117, 'GBX': 0.0117,
               'SEK': 0.087, 'NOK': 0.085, 'DKK': 0.134, 'PLN': 0.23, 'CAD': 0.67}
        if info.get('marketCap') and info.get('currency') in _FX:
            result['mcap'] = round(info['marketCap'] * _FX[info['currency']] / 1e6, 0)
        _c10 = C10.get(ticker)
        if _c10:
            result['c10'] = _c10['v']
            if _c10.get('spread') is not None:
                result['spread10'] = _c10['spread']
            if _c10['v'] == 'ko':
                result['qok'] = False
                result['near'] = False
                result['qwhy'] = ('10 ans : ' + _c10['why'] + (', ' + result['qwhy'] if result.get('qwhy') else ''))
            elif _c10['v'] in ('court', 'verif'):
                result['c10why'] = _c10['why']
        # Etape 2 : juste prix ajuste a la qualite pour les valeurs du filtre
        if kind in ('Banque', 'Fonciere') and (result.get('qok') or result.get('near')) and result.get('price', 0) > 0:
            result.update(value_bank_re(kind, info, result, UNCERTAINTY.get(ticker) or 'elevee'))
            wht = WHT.get(yf_sym.rsplit('.', 1)[-1] if '.' in yf_sym else '', 0.0)
            result['wht'] = wht
            if result.get('irr') is not None:
                result['irrn'] = round(result['irr'] - (result.get('yield') or 0) * wht / 100, 1)
        elif (result.get('qok') or result.get('near')) and result.get('price', 0) > 0:
            g_in = off[0] if off else None
            eps_ttm = normalized_eps(t, info)
            roic_v = result.get('roicx') or result.get('roic')
            # 09/10/2026 : croissance utilisee dans le calcul (voir effective_growth)
            g_c = g_in if off else None
            if g_c is None:
                g_c = growth_floor(growth_yahoo(result.get('cagr'), result.get('nig')), result, info) or 0.0
            g_c, g_cap = effective_growth(max(0.0, g_c), roic_v, (MOAT.get(ticker) or (None,))[0], bool(off))
            # 22/11/2026 (decision de Val) : moat en erosion -> on ne prolonge pas
            # la croissance passee : la valeur centrale retient la MOITIE de la
            # croissance, l'optimiste ne depasse pas la croissance entiere.
            _traj = (MOAT_TRAJ.get(ticker) or (None,))[0]
            if _traj == 'erosion':
                g_cap = min(g_cap, g_c)
                g_c = round(g_c / 2, 2)
            fwd_v = info.get('forwardEps')
            if _cyc:
                e_c = cycle_eps(t, info)
                if e_c and e_c > 0:
                    eps_ttm = min(eps_ttm, e_c) if eps_ttm else e_c
                    fwd_v = min(fwd_v, e_c) if fwd_v else e_c
                result['grid'] = result.get('grid') or 'cyclique'
            result['gmod'] = round(g_c, 1)
            # 04/12/2026 (methode v2) : marge au sommet -> benefice ramene a la marge mediane
            _omr = result.get('omr')
            if _omr and _omr > 1.2:
                eps_ttm = eps_ttm / _omr if eps_ttm else eps_ttm
                fwd_v = fwd_v / _omr if fwd_v else fwd_v
                result['mnorm'] = True
            # 04/12/2026 (methode v2, question 10) : rendement SANS changement de
            # multiple = rendement du FCF (apres remuneration en actions) + croissance.
            # Ce que rapporte l'action si le marche ne la paie jamais plus cher.
            _mc, _fa = info.get('marketCap'), result.get('fcfa0')
            _same = not (info.get('financialCurrency') and info.get('currency')
                         and info.get('financialCurrency') != info.get('currency'))
            if _mc and _mc > 0 and _fa is not None and _same:
                result['rsm'] = round(_fa / _mc * 100 + g_c, 1)
            v = qarp_value(fwd_v, eps_ttm, None, None, roic_v, g1_override=g_c / 100)
            result['gimp'] = implied_growth(fwd_v, eps_ttm, roic_v, result['price'])
            if v:
                result.update(zones_from_value(v, result['price'], cat))
                result['vmeth'] = 'qarp'
                # 05/10/2026 : trois scenarios et zone selon l'incertitude
                vp = qarp_value(fwd_v, eps_ttm, 0.0, 0.0, roic_v)
                # 22/11/2026 : moat en erosion (trajectoire a 10 ans, moat.py) ->
                # le pessimiste n'est plus 'croissance nulle' mais la rupture :
                # benefice en baisse de 5 %/an au depart, stabilise sans croissance.
                if _traj == 'erosion':
                    vp = qarp_value(fwd_v, eps_ttm, None, None, roic_v, g1_override=-0.05, g2=0.0)
                vo = qarp_value(fwd_v, eps_ttm, None, None, roic_v,
                                g1_override=min(g_c + 3, g_cap) / 100)
                p_ = result['price']
                clamp = lambda x: round(max(min(x, p_ * 3.0), p_ * 0.3), 2)
                unc = 'elevee' if (_cyc or _traj == 'erosion') else UNCERTAINTY.get(ticker)
                lo_m, hi_m = MARGIN.get(unc or 'moyenne', (0.25, 0.15))
                vc = result['dcfm']
                result['unc'] = unc or 'non evaluee'
                result['vpess'] = clamp(vp) if vp else None
                result['vopt'] = clamp(vo) if vo else None
                result['el'] = round(vc * (1 - lo_m), 2)
                result['eh'] = round(vc * (1 - hi_m), 2)
                # seuil de revue = 10 % sous le scenario pessimiste ;
                # alleger au-dessus du scenario optimiste
                if result['vpess']:
                    result['stop'] = round(result['vpess'] * 0.90, 2)
                if result['vopt']:
                    result['o1'] = result['vopt']
                    result['o2'] = round(result['vopt'] * 1.10, 2)
                # methode 2 : multiples historiques (controle croise)
                vm = mult_value(fwd_v, eps_ttm, g_c, result.get('pe_h'),
                                info.get('payoutRatio'), gmax=g_cap,
                                pe_cap=25.0 if (MOAT.get(ticker) or (0,))[0] == 5 else 20.0)
                same_cur = not (info.get('financialCurrency') and info.get('currency')
                                and info.get('financialCurrency') != info.get('currency'))
                result['vmult'] = clamp(vm) if (vm and same_cur) else None
                ve = epv_value(t, info) if same_cur else None
                result['vepv'] = clamp(ve) if ve else None
                vals = sorted(x for x in (result.get('dcfm'), result.get('vmult'), result.get('vepv')) if x)
                result['vmed'] = round(vals[len(vals) // 2], 2) if len(vals) == 3 else None
                # 20/10/2026 : controle Baggr sur 33 valeurs : quand la valeur centrale
                # depasse de plus de 30 % la mediane des 3 methodes, elle est presque
                # toujours trop optimiste (H&R Block, Tenet, Abercrombie : 1,8 a 2,5 fois
                # la valeur juste de Baggr). Les paliers partent alors de la mediane.
                _vm, _vc = result.get('vmed'), result.get('dcfm')
                if _vm and _vc and _vc > 1.3 * _vm:
                    _f = _vm / _vc
                    for _k in ('dcfm', 'dcfb', 'dcfu', 'vpess', 'vopt'):
                        if result.get(_k):
                            result[_k] = round(result[_k] * _f, 2)
                    result['el'] = round(_vm * (1 - lo_m), 2)
                    result['eh'] = round(_vm * (1 - hi_m), 2)
                    if result.get('vpess'):
                        result['stop'] = round(result['vpess'] * 0.90, 2)
                    if result.get('vopt'):
                        result['o1'] = result['vopt']
                        result['o2'] = round(result['vopt'] * 1.10, 2)
                    result['vref'] = 'mediane'
                result['irr'] = expected_return(fwd_v, eps_ttm, g_c, roic_v, p_)
                # 07/11/2026 : rendement attendu SI on achete aux paliers. Rend
                # verifiable l'exigence de 12 %/an : la valeur centrale est calculee
                # a 8,5 %, ce sont les paliers (decote) qui doivent porter les 12 %.
                _z2 = {'faible': 0.20, 'moyenne': 0.30, 'elevee': 0.40}.get(unc or 'moyenne', 0.30)
                result['irr1'] = (expected_return(fwd_v, eps_ttm, g_c, roic_v, result['eh'])
                                  if result.get('eh') else None)
                result['irr2'] = (expected_return(fwd_v, eps_ttm, g_c, roic_v,
                                                  round(result['dcfm'] * (1 - _z2), 2))
                                  if result.get('dcfm') else None)
                # 08/10/2026 : en PEA, la retenue a la source etrangere sur les
                # dividendes est perdue -> rendement net pour l'investisseur PEA
                wht = WHT.get(yf_sym.rsplit('.', 1)[-1] if '.' in yf_sym else '', 0.0)
                result['wht'] = wht
                result['irrn'] = (round(result['irr'] - (result.get('yield') or 0) * wht / 100, 1)
                                  if (result['irr'] is not None and wht) else result['irr'])
        if 'vmeth' not in result:
            result['vmeth'] = 'per'
        # Etape 3 : "qualite delaissee" = cours >10 % sous la MM200 et RSI < 40
        mm200, rsi_ = result.get('mm200'), result.get('rsi')
        result['neglect'] = bool(mm200 and rsi_ is not None
                                 and result.get('price', 0) < mm200 * 0.9 and rsi_ < 40)
        # Controles de vraisemblance (07/10/2026) : signaler, ne pas corriger
        dq = []
        pe_, pf_ = result.get('pe') or 0, result.get('pe_fwd') or 0
        if pe_ > 150 or (pe_ and pf_ and pe_ / pf_ > 3):
            dq.append('benefice 12 mois anormal (PER %s contre %s attendu)' % (round(pe_, 1), round(pf_, 1)))
        if result.get('hcur'):
            dq.append('comptes publies dans une autre devise que le cours')
        # croissance Yahoo aberrante seulement si c'est elle qui est retenue
        # (si le communique officiel est utilise, l'ecart est normal)
        if not str(result.get('gsrc', '')).startswith('communique') and result.get('cagr') is not None \
                and abs(result['cagr']) > 30:
            dq.append('croissance Yahoo %s %%/an : probablement faussee par une acquisition ou une cession' % result['cagr'])
        # 19/10/2026 : valeur estimee au plafond (3 fois le cours) = chiffres d'entree
        # presque toujours faux (benefice exceptionnel, croissance gonflee) : on bloque
        _px, _vc = result.get('price') or 0, result.get('dcfm') or 0
        if _px > 0 and _vc >= _px * 2.95:
            dq.append('valeur estimee au plafond (3 fois le cours) : chiffres probablement faux, a verifier')
        # 20/10/2026 : valeur centrale > 1,5 x objectif moyen des analystes (>= 3 analystes)
        # = desaccord fort avec le marche -> donnee a verifier. Levee par une
        # contre-expertise intacte ou fragilisee de moins de 90 jours (contre_expertises.js) :
        # la fiche applique alors sa decision (fragilisee = un palier de moins).
        _tp = result.get('target_price') or 0
        if _tp > 0 and result.get('nb_analysts', 0) >= 3 and _vc > 1.5 * _tp:
            _ce = ce_recente_non_cassee(ticker)
            if _ce:
                result['tpok'] = _ce
            else:
                dq.append('valeur centrale %s fois l objectif moyen des analystes : contre-expertise requise avant achat'
                          % str(round(_vc / _tp, 1)).replace('.', ','))
        # la divergence entre les 2 methodes est affichee dans la fiche, pas bloquante
        result['dq'] = ' · '.join(dq)
        # Couche moat (evaluation qualitative, moat.py)
        mo = MOAT.get(ticker)
        if mo:
            result['mscore'], result['mtype'], result['mthreat'] = mo
        _tr = MOAT_TRAJ.get(ticker)
        if _tr:
            result['mtraj'], result['mtrajw'] = _tr
        # Garde-fou "couteau qui tombe" (05/10/2026, cas Wavestone) : un cours
        # a plus de 35 % sous son plus haut sur 1 an signale que le marche sait
        # quelque chose que 4 ans de comptes ne montrent pas encore (Wavestone :
        # -55 %, CA en recul et objectifs abaisses fin juillet 2026). Pas
        # d'achat automatique : la these doit etre reverifiee a la main.
        b52h = result.get('b52h') or 0
        result['knife'] = bool(b52h > 0 and result.get('price', 0) < b52h * 0.65)
        # 08/12/2026 : le couteau bloquait l'achat sans fin, alors qu'un rendement
        # attendu >= 12 % sur une action de qualite suppose presque toujours une
        # forte baisse. La regle dit "tant que la cause n'est pas comprise" : une
        # contre-expertise recente (< 90 j) intacte ou fragilisee leve le blocage.
        if result['knife']:
            _ce_k = ce_recente_non_cassee(ticker)
            if _ce_k:
                result['knife'] = False
                result['knife_ce'] = _ce_k
        # Etape 4 : indicateurs de fiche recalcules
        result.update(compute_extras(t, info))
        # Cotations hors euro (ex. Novo Nordisk en DKK) : tout ce qui est un
        # prix est converti en EUR -- avant, Novo s'affichait en couronnes.
        fx = NON_EUR.get(yf_sym)
        # 19/10/2026 : devise de cotation et taux, pour afficher les paliers dans la
        # devise que voit le courtier (un ordre sur une action US se passe en dollars)
        if fx:
            from tickers import CURRENCY
            result['fxr'] = round(fx, 4)
            result['qcur'] = CURRENCY.get(yf_sym, '')
            for k in ('price','b52h','b52l','dcfb','dcfm','dcfu','el','eh','stop',
                      'o1','o2','mm50','mm200','target_price','vpess','vopt','vmult','vepv','vmed','div12'):
                if result.get(k): result[k] = round(result[k] / fx, 2)
        # Objectif de cours = consensus analystes (si >= 3 analystes),
        # au lieu d'un 'tp' saisi a la main a la creation et jamais mis a jour.
        if result.get('nb_analysts', 0) >= 3 and result.get('target_price'):
            result['tp'] = result['target_price']
        # Prochaine publication resultats
        try:
            cal = t.calendar
            if cal is not None and not cal.empty:
                row = cal.iloc[0] if len(cal) > 0 else None
                if row is not None:
                    ed = row.get('Earnings Date') if hasattr(row, 'get') else None
                    if ed: result['next_earnings'] = str(ed)
        except: pass
    except Exception as e:
        print(f"  SKIP {ticker}: {e}")
        result['error'] = str(e)
    return result

def bam_score(price, dcfm, pio, alt, roe, epsg):
    """Score aligne methode BAM (Buffett-Ackman-Munger) : la marge de
    securite DCF et la solidite financiere pesent plus que le momentum
    ou la taille. Bareme continu (pas de paliers fixes) pour eviter les
    gros paquets d'ex-aequo qui gonflaient artificiellement le nombre
    de A -- corrige suite a une question directe du 09/09/2026."""
    score = 0
    if price > 0 and dcfm > 0:
        upside = (dcfm/price - 1) * 100
        score += min(35, max(0, upside * 0.7))
    score += (max(0, min(9, pio)) / 9) * 25
    score += min(15, max(0, alt * 4))
    score += min(15, max(0, roe * 0.7))
    score += min(10, max(0, epsg * 1.0))
    return round(min(100, score))

def compute_all_scores():
    """Relit data.js apres la mise a jour des fondamentaux et recalcule
    le score A/B/C/D de chaque action -- seuils calcules par categorie
    (large/mid/small), pas sur l'univers entier mele, pour comparer
    chaque valeur a ses pairs de taille comparable (cf audit du
    09/09/2026 : comparer Safran a des small caps n'a pas de sens).
    Extraction par blocs simples (meme methode que patch_data_js,
    deja eprouvee) plutot que par regex complexe -- suite a un echec
    silencieux en environnement reel non reproduit localement, on
    reduit le risque en reutilisant ce qui marche deja ailleurs."""
    with open('data.js', 'r', encoding='utf-8') as f:
        content = f.read()
    entries = []
    tickers_found = list(re.finditer(r"\{ticker:'([A-Z0-9]+)'", content))
    for i, m in enumerate(tickers_found):
        tk = m.group(1)
        start = m.start()
        end = tickers_found[i+1].start() if i+1 < len(tickers_found) else len(content)
        block = content[start:end]
        def g(field, d=0):
            mm = re.search(r'(?<![A-Za-z0-9_])' + field + r":([\d.-]+)", block)
            return float(mm.group(1)) if mm else d
        cap_m = re.search(r"cap:'(\w+)'", block)
        cap = cap_m.group(1) if cap_m else 'mid'
        price = g('price')
        if price <= 0: continue
        cs = bam_score(price, g('dcfm'), g('pio'), g('alt'), g('roe'), g('epsg'))
        entries.append({'ticker': tk, 'cap': cap, 'score': cs, 'price': price,
                        'dcfm': g('dcfm'), 'el': g('el'), 'eh': g('eh'),
                        'stop': g('stop'), 'o1': g('o1'),
                        'qok': bool(re.search(r"(?<![A-Za-z0-9_])qok:true", block)),
                        'knife': bool(re.search(r"(?<![A-Za-z0-9_])knife:true", block)),
                        'mscore': g('mscore', None), 'regu': g('regu', None), 'regn': g('regn', None),
                        'irr': g('irrn', None) if g('irrn', None) is not None else g('irr', None),
                        'cto': bool(re.search(r"sector:'[^']*compte-titres", block)),
                        'rsm': g('rsm', None), 'mcap': g('mcap', None),
                        'roict': (re.search(r"roict:'(\w*)'", block) or [None, ''])[1]})

    by_cap = {}
    for e in entries:
        by_cap.setdefault(e['cap'], []).append(e['score'])
    thresholds = {}
    for cap, vals in by_cap.items():
        vs = sorted(vals, reverse=True)
        n = len(vs)
        if n < 5:
            thresholds[cap] = (75, 60, 45)
            continue
        thresholds[cap] = (vs[max(0,int(n*0.10)-1)], vs[max(0,int(n*0.45)-1)], vs[max(0,int(n*0.80)-1)])

    grades = {}
    for e in entries:
        a, b, cc = thresholds.get(e['cap'], (75, 60, 45))
        if e['score'] >= a: g = 'A'
        elif e['score'] >= b: g = 'B'
        elif e['score'] >= cc: g = 'C'
        else: g = 'D'
        # Regle QARP : une valeur hors filtre qualite ne peut pas etre A ou B
        # (avant : 'Pepite - Conviction forte' affiche sur des valeurs
        # qui echouaient au filtre)
        if not e.get('qok') and g in ('A', 'B'):
            g = 'C'
        # Chute > 35 % sur 1 an : jamais 'Pepite - conviction forte' tant que
        # la cause n'est pas comprise (cas Wavestone, 05/10/2026)
        if e.get('knife') and g in ('A', 'B'):
            g = 'C'
        grades[e['ticker']] = (g, derive_signal(g, e))
        if e.get('q7'):
            patch_scores.q7 = getattr(patch_scores, 'q7', {}); patch_scores.q7[e['ticker']] = e['q7']
    return grades

_PEERS_CACHE = None
def croissance_vs_concurrents(ticker):
    """Mandat v2, question 7 (09/12/2026) : croissance du chiffre d'affaires au
    moins egale a la mediane de ses 3 principaux concurrents (peers.js, mis a
    jour chaque dimanche par fetch_peers.py, croissance sur un an Yahoo).
    Renvoie (statut, croissance de l'action, mediane) ; statut 'ok', 'retard'
    ou 'absent' (concurrents pas encore definis ou chiffre manquant).
    Sans comparaison, pas d'achat possible : on ne peut pas repondre a la question."""
    global _PEERS_CACHE
    if _PEERS_CACHE is None:
        try:
            t = open('peers.js', encoding='utf-8').read()
            _PEERS_CACHE = json.loads(re.search(r'const PEERS = (\{.*\});', t, re.S).group(1)).get('groups', {})
        except Exception as ex:
            print('peers.js illisible', ex)
            _PEERS_CACHE = {}
    g = _PEERS_CACHE.get(ticker) or {}
    own = (g.get('self') or {}).get('revg')
    med = (g.get('med') or {}).get('revg')
    if own is None or med is None:
        return ('absent', own, med)
    return ('ok' if own >= med else 'retard', own, med)

def derive_signal(grade, e):
    """Conseil derive des chiffres -- regle QARP du 04/10/2026 :
    la QUALITE d'abord (filtre ecrit), le PRIX ensuite.
      avoid = ne passe pas le filtre qualite : pas d'argent neuf
              (ce n'est PAS un ordre de vente d'une ligne detenue)
      buy   = qualite OK ET cours dans la zone d'achat (<= eh)
              ET pas de chute > 35 % sous le plus haut 1 an (sinon watch)
      watch = qualite OK, cours sous la valeur intrinseque, pas encore en zone
      hold  = qualite OK mais cours au-dessus de la valeur intrinseque"""
    p, dcfm, eh = e['price'], e['dcfm'], e['eh']
    if not e.get('qok'):
        return ('avoid', False)
    if p <= 0 or dcfm <= 0 or eh <= 0:
        return ('watch', False)
    if p <= eh:
        # chute > 35 % sur 1 an : en zone, mais these a reverifier avant achat
        # moat insuffisant (< 3) : la decote seule ne suffit pas
        # moat non evalue = pas d'achat automatique (05/10/2026 : Amadeus 'buy'
        # sur une croissance Yahoo gonflee par le rebond post-COVID)
        weak_moat = e.get('mscore') is None or e['mscore'] < MOAT_MIN_BUY
        # croissance reguliere exigee : CA en hausse au moins 2 ans sur 3
        irregular = (e.get('regu') is not None and e.get('regn') and e['regn'] >= 2
                     and e['regu'] < e['regn'] - 1)
        # 07/11/2026 : decision du 06/11 (backtest rendement_min_12, 2021-2026) :
        # achat seulement si le rendement attendu au cours du jour atteint 12 %/an
        # (net de retenue a la source). Meme resultat, un tiers d'achats en moins.
        # 04/12/2026 (methode v2) : compte-titres taxe a 31,4 % contre 18,6 % de
        # prelevements sociaux en PEA apres 5 ans : il faut ~13,5 % brut pour le
        # meme rendement net que 12 % en PEA.
        hurdle = IRR_MIN_BUY_CTO if e.get('cto') else IRR_MIN_BUY
        low_ret = e.get('irr') is None or e['irr'] < hurdle
        # rendement sans changement de multiple < 8 % : l'achat repose sur l'humeur du marche
        low_rsm = e.get('rsm') is not None and e['rsm'] < RSM_MIN
        # ROIC en baisse marquee : le moat s'erode peut-etre -> contre-expertise d'abord
        roic_down = e.get('roict') == 'baisse'
        # capitalisation < 500 M EUR : liquidite et frais
        small = e.get('mcap') is not None and 0 < e['mcap'] < MCAP_MIN
        # 09/12/2026 : question 7 du mandat v2 (cas Deckers, faux 'achat possible').
        # Calculee pour toute action de qualite en zone, pour qu'on la voie meme
        # quand une autre regle bloque deja l'achat.
        q7, own, med = croissance_vs_concurrents(e['ticker'])
        e['q7'] = q7 if q7 != 'retard' else 'retard %+.1f %% contre %+.1f %%' % (own, med)
        if (e.get('knife') or weak_moat or irregular or low_ret or low_rsm or roic_down or small
                or q7 != 'ok'):
            return ('watch', True)
        return ('buy', True)
    if p <= dcfm:
        return ('watch', False)
    return ('hold', False)

def patch_scores(grades):
    with open('data.js', 'r', encoding='utf-8') as f:
        content = f.read()
    updated = 0
    q7s = getattr(patch_scores, 'q7', {})
    for ticker, (grade, (rec, zone)) in grades.items():
        tp = content.find(f"ticker:'{ticker}'")
        if tp == -1: continue
        np_ = content.find("ticker:'", tp + 1)
        block_end = np_ if np_ > -1 else len(content)
        block = content[tp:block_end]
        nb = re.sub(r"score:'[ABCD]'", f"score:'{grade}'", block, count=1)
        nb = re.sub(r"rec:'\w+'", f"rec:'{rec}'", nb, count=1)
        nb = re.sub(r"zone:(true|false)", f"zone:{'true' if zone else 'false'}", nb, count=1)
        nb = _set_field(nb, 'q7', "'" + str(q7s.get(ticker, '')).replace("'", ' ') + "'")
        if nb != block:
            block = nb; updated += 1
        content = content[:tp] + block + content[block_end:]
    with open('data.js', 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"Scores A/B/C/D recalcules : {updated} valeurs mises a jour")
    return updated

def _set_field(block, key, js_value):
    """Remplace key:valeur si present, sinon l'insere juste apres price:."""
    pat = r"(?<![A-Za-z0-9_])" + key + r":(?:'[^']*'|true|false|null|nan|-?inf|[+-]?\d+\.?\d*)"
    if re.search(pat, block):
        return re.sub(pat, lambda m: f"{key}:{js_value}", block, count=1)
    return re.sub(r"(price:[+-]?\d+\.?\d*)", lambda m: f"{m.group(1)},{key}:{js_value}", block, count=1)

def set_quality_fields(block, data):
    if 'qok' not in data:
        return block
    def num(v): return 'null' if (v is None or (isinstance(v, float) and (math.isnan(v) or math.isinf(v)))) else str(v)
    def txt(v): return "'" + str(v or '').replace("'", " ").replace("\\", " ") + "'"
    # roic=null si incalculable (ex. banques) : efface les anciens 999 figes
    block = _set_field(block, 'roic', num(data.get('roic')))
    block = _set_field(block, 'roicx', num(data.get('roicx')))
    block = _set_field(block, 'fcfc', num(data.get('fcfc')))
    block = _set_field(block, 'nde', num(data.get('nde')))
    block = _set_field(block, 'cagr', num(data.get('cagr')))
    block = _set_field(block, 'nig', num(data.get('nig')))
    block = _set_field(block, 'vmeth', txt(data.get('vmeth')))
    block = _set_field(block, 'neglect', 'true' if data.get('neglect') else 'false')
    block = _set_field(block, 'knife', 'true' if data.get('knife') else 'false')
    block = _set_field(block, 'gimp', num(data.get('gimp')))
    block = _set_field(block, 'near', 'true' if data.get('near') else 'false')
    block = _set_field(block, 'roiic', num(data.get('roiic')))
    block = _set_field(block, 'reinv', 'true' if data.get('reinv') else 'false')
    block = _set_field(block, 'roiica', 'true' if data.get('roiic_alert') else 'false')
    if data.get('mscore') is not None:
        block = _set_field(block, 'mscore', num(data.get('mscore')))
        block = _set_field(block, 'mtype', txt(data.get('mtype')))
        block = _set_field(block, 'mthreat', txt(data.get('mthreat')))
    if data.get('mtraj'):
        block = _set_field(block, 'mtraj', txt(data.get('mtraj')))
        block = _set_field(block, 'mtrajw', txt(data.get('mtrajw')))
    block = _set_field(block, 'gused', num(data.get('gused')))
    block = _set_field(block, 'c10', txt(data.get('c10')))
    for _k in ('sbcr', 'roic0', 'omr', 'rsm', 'mcap'):
        block = _set_field(block, _k, num(data.get(_k)))
    block = _set_field(block, 'roict', txt(data.get('roict')))
    block = _set_field(block, 'mnorm', 'true' if data.get('mnorm') else 'false')
    block = _set_field(block, 'c10why', txt(data.get('c10why')))
    block = _set_field(block, 'spread10', num(data.get('spread10')))
    block = _set_field(block, 'place', txt(data.get('place')))
    for k in ('regu', 'regn', 'nregu', 'vpess', 'vopt'):
        block = _set_field(block, k, num(data.get(k)))
    block = _set_field(block, 'unc', txt(data.get('unc')))
    block = _set_field(block, 'grid', txt(data.get('grid')))
    block = _set_field(block, 'news5', txt(data.get('news5')))
    for k in ('pe_h', 'pfcf_h', 'eveb_h', 'hn', 'vmult', 'vepv', 'vmed', 'irr', 'irrn', 'irr1', 'irr2', 'shg', 'capocf', 'payo', 'rbk', 'om0', 'om3', 'wht', 'roem', 'roemin', 'bvg', 'ltv', 'icr', 'gmod', 'pe_lo', 'div12', 'dy_med', 'dy_n', 'chg5'):
        block = _set_field(block, k, num(data.get(k)))
    block = _set_field(block, 'dq', txt(data.get('dq')))
    for k in ('yrs', 'revh', 'nih', 'fcfh', 'fcur'):
        if data.get(k):
            block = _set_field(block, k, txt(data.get(k)))
    block = _set_field(block, 'gsrc', txt(data.get('gsrc')))
    block = _set_field(block, 'vref', txt(data.get('vref')))
    if data.get('fxr'):
        block = _set_field(block, 'fxr', num(data.get('fxr')))
        block = _set_field(block, 'qcur', txt(data.get('qcur')))
    for k in ('ps', 'roa', 'de', 'cr', 'ic', 'fcf', 'capr', 'capda', 'ev_ebit'):
        if k in data:
            block = _set_field(block, k, num(data.get(k)))
    block = _set_field(block, 'qok', 'true' if data.get('qok') else 'false')
    block = _set_field(block, 'qwhy', txt(data.get('qwhy')))
    block = _set_field(block, 'alarm', txt(data.get('alarm')))
    return block

def patch_data_js(all_results):
    with open('data.js', 'r', encoding='utf-8') as f:
        content = f.read()
    updated = 0
    FIELDS = {'price':'price','chg':'chg','pe':'pe','pb':'pb','ev_ebitda':'ev_ebitda',
               'roe':'roe','margin':'margin','gm':'gm','debt':'debt','ic':'ic',
               'revg':'revg','epsg':'epsg','yield':'yield','beta':'beta','b52h':'b52h','b52l':'b52l',
               'dcfb':'dcfb','dcfm':'dcfm','dcfu':'dcfu',
               'el':'el','eh':'eh','stop':'stop','o1':'o1','o2':'o2',
               'rsi':'rsi','mm50':'mm50','mm200':'mm200','pio':'pio','alt':'alt',
               'roic':'roic','tp':'tp'}
    for ticker, data in all_results.items():
        if 'error' in data and 'price' not in data: continue
        tp = content.find(f"ticker:'{ticker}'")
        if tp == -1: continue
        np = content.find("ticker:'", tp + 1)
        block_end = np if np > -1 else len(content)
        block = content[tp:block_end]
        for dk, jk in FIELDS.items():
            val = data.get(dk)
            # 0 est une vraie valeur pour la variation du jour (sinon une
            # ancienne valeur aberrante restait affichee, ex. FNAC +57,9 %)
            if val is None or (val == 0 and dk != 'chg'): continue
            # Garde-fou universel : un NaN/Infinity ecrit tel quel (litteral
            # 'nan'/'inf') casse la syntaxe JS de tout data.js et rend le
            # site entier vide -- incident reel du 08/09/2026 (bug Altman
            # Z, mais cette protection couvre n'importe quel champ futur).
            if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
                print(f"  IGNORE {ticker}.{dk}: valeur invalide ({val})")
                continue
            nb = re.sub(r'(?<![A-Za-z0-9_])' + jk + r':[+-]?\d+\.?\d*', jk + ':' + str(val), block, count=1)
            if nb != block: block = nb; updated += 1
        block = set_quality_fields(block, data)
        content = content[:tp] + block + content[block_end:]
    # 12/10/2026 : dernier filet avant ecriture. Un 'nan' (Yahoo a renvoye un
    # cours vide pour Kone) passait par set_quality_fields et rendait tout
    # data.js illisible : site vide. Toute valeur invalide devient null.
    content, n_bad = re.subn(r"(?<=:)(?:nan|-?inf)(?=[,}\s])", "null", content)
    if n_bad:
        print(f"  ATTENTION : {n_bad} valeur(s) invalide(s) remplacee(s) par null")
    with open('data.js', 'w', encoding='utf-8') as f:
        f.write(content)
    print(f"\nMaj data.js: {updated} champs")
    return updated

def build_earnings_calendar(all_results):
    cal = []
    today = datetime.now(PARIS).date()
    for ticker, data in all_results.items():
        if 'next_earnings' not in data: continue
        try:
            from datetime import date
            d = datetime.fromisoformat(str(data['next_earnings']).split(' ')[0]).date()
            cal.append({'ticker':ticker,'date':str(d),'days_away':(d-today).days,
                        'type':'Resultats','confirmed':True,
                        'target_price':data.get('target_price'),
                        'recommendation':data.get('recommendation',''),
                        'nb_analysts':data.get('nb_analysts',0),
                        'revg':data.get('revg')})
        except: pass
    cal.sort(key=lambda x: x['days_away'])
    print(f"\nEarnings calendar: {len(cal)} dates")
    for e in cal[:10]:
        if e['days_away'] >= 0:
            print(f"  {'🔴' if e['days_away']<=7 else '🟠' if e['days_away']<=30 else '🟡'} {e['ticker']:6s}: {e['date']} (J+{e['days_away']})")
    return cal

def main():
    print(f"VAL.PEA Fundamentals -- {datetime.now(PARIS).strftime('%Y-%m-%d %H:%M')} Paris")
    print('='*50)
    purged = purge_data_js()
    try:
        from template_patches import apply_template_patches
        n_tp = apply_template_patches()
        if n_tp:
            print(f"🛠  {n_tp} correction(s) d'affichage appliquee(s) a data.js")
    except Exception as e:
        print(f"  WARN corrections d'affichage : {e}")
    if purged:
        print(f"🧹 {len(purged)} fiche(s) retiree(s) de data.js : {purged}")
    missing = check_coverage()
    if missing:
        print(f"⚠️ {len(missing)} fiche(s) data.js SANS symbole Yahoo (resteront figees) : {missing}")
    # Taux de change du jour pour les cotations hors euro (repli : tickers.NON_EUR)
    try:
        from tickers import CURRENCY
        rates = {}
        for cur in sorted(set(CURRENCY.values())):
            h = yf.Ticker(f'EUR{cur}=X').history(period='5d')
            if not h.empty:
                r = float(h['Close'].iloc[-1])
                if 0.3 < r < 500:
                    rates[cur] = r
        for sym, cur in CURRENCY.items():
            if cur in rates:
                NON_EUR[sym] = rates[cur]
        print(f"Taux de change : {rates}")
    except Exception as e:
        print(f"  WARN taux de change (valeurs de secours utilisees) : {e}")
    sectors = load_sectors_from_data_js()
    print(f"Secteurs charges pour {len(sectors)} tickers")
    all_results = {}
    items = list(YF_MAP.items())
    import time
    for i in range(0, len(items), 5):
        for ticker, sym in items[i:i+5]:
            all_results[ticker] = fetch_one(ticker, sym, sectors.get(ticker, ''))
        time.sleep(2)
    updated = patch_data_js(all_results)
    # 19/10/2026 : sante des donnees. Yahoo n'est pas une source officielle : un
    # passage a moitie rate ne doit pas passer inapercu (site + mail du samedi).
    try:
        bad = sorted(t for t, d in all_results.items() if not d or 'error' in d or not d.get('price'))
        tot = len(all_results)
        json.dump({'date': datetime.now(PARIS).strftime('%Y-%m-%d %H:%M'), 'total': tot, 'ok': tot - len(bad),
                   'echecs': bad[:40], 'n_echecs': len(bad),
                   'statut': 'ok' if tot and len(bad) <= 0.05 * tot else 'degrade'},
                  open('health.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
        print(f"Sante des donnees : {tot - len(bad)}/{tot} fiches a jour")
    except Exception as e:
        print(f"  WARN sante des donnees : {e}")
    try:
        n_etf = update_etf_prices()
        print(f"ETF : {n_etf} cours mis a jour")
    except Exception as e:
        print(f"  WARN cours ETF : {e}")
    if updated: bump_index_html_version()
    score_status = {'ok': False, 'error': None, 'distribution': None, 'count': 0}
    try:
        grades = compute_all_scores()
        n = patch_scores(grades)
        from collections import Counter
        score_status = {'ok': True, 'error': None,
                         'distribution': dict(Counter(g for g, _ in grades.values())),
                         'signals': dict(Counter(r for _, (r, _z) in grades.values())),
                         'count': n, 'total_computed': len(grades)}
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        print(f"❌ ECHEC recalcul des scores A/B/C/D : {e}")
        print(tb)
        print("(les scores existants restent inchanges pour ce run -- prix et fondamentaux, eux, sont bien a jour)")
        score_status = {'ok': False, 'error': str(e), 'traceback': tb, 'distribution': None, 'count': 0}
    calendar_status = {'ok': False, 'error': None}
    try:
        calendar = build_earnings_calendar(all_results)
        calendar_status = {'ok': True, 'error': None}
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        print(f"❌ ECHEC calendrier de resultats : {e}")
        print(tb)
        calendar = []
        calendar_status = {'ok': False, 'error': str(e), 'traceback': tb}

    # Ecriture du journal isolee dans son propre garde-fou -- si la
    # construction du dict 'data' (tous les tickers) plante pour une
    # raison quelconque, on ecrit quand meme un journal minimal avec le
    # statut du score, plutot que de tout perdre silencieusement comme
    # le 09/09/2026 (1 seul fichier commite au lieu de 3, signe d'un
    # plantage juste apres l'ecriture de data.js).
    try:
        log = {'generated': datetime.now(PARIS).isoformat(), 'updated_count': updated,
               'score_computation': score_status, 'calendar_computation': calendar_status,
               'earnings': calendar,
               'data': {k: {f:v for f,v in d.items() if f!='error'} for k,d in all_results.items()}}
        with open('fundamentals_log.json', 'w', encoding='utf-8') as f:
            json.dump(log, f, ensure_ascii=False, indent=2, default=str)
        print(f"\nfundamentals_log.json sauvegarde (complet)")
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        print(f"❌ ECHEC ecriture fundamentals_log.json (version complete) : {e}")
        print(tb)
        try:
            minimal_log = {'generated': datetime.now(PARIS).isoformat(), 'updated_count': updated,
                            'score_computation': score_status, 'calendar_computation': calendar_status,
                            'write_error': str(e)}
            with open('fundamentals_log.json', 'w', encoding='utf-8') as f:
                json.dump(minimal_log, f, ensure_ascii=False, indent=2, default=str)
            print("fundamentals_log.json sauvegarde (version minimale de secours)")
        except Exception as e2:
            print(f"❌ ECHEC MEME de la version minimale : {e2}")

def update_etf_prices(path='data.js'):
    """05/10/2026 : les ETF n'avaient aucun cours -> le portefeuille comptait
    tes ETF a leur prix d'achat (gain/perte toujours 0) et sous-estimait leur
    poids. On ecrit price:X dans chaque fiche ETF (cotation Paris, .PA)."""
    from tickers import ETF_TICKERS, ETF_YF
    with open(path, encoding='utf-8') as f:
        content = f.read()
    start = content.find('const ETF=[')
    if start < 0:
        return 0
    n = 0
    for tk in sorted(ETF_TICKERS):
        try:
            h = yf.Ticker(ETF_YF.get(tk, f'{tk}.PA')).history(period='5d')
            if h.empty:
                continue
            px = round(float(h['Close'].iloc[-1]), 3)
            if math.isnan(px) or px <= 0:
                continue
        except Exception as e:
            print(f"  ETF {tk} SKIP: {e}")
            continue
        i = content.find("{ticker:'" + tk + "'", start)
        if i < 0:
            continue
        head = "{ticker:'" + tk + "',"
        j = i + len(head)
        m = re.match(r"price:[+-]?\d+\.?\d*,", content[j:])
        if m:
            content = content[:j] + f"price:{px}," + content[j + m.end():]
        else:
            content = content[:j] + f"price:{px}," + content[j:]
        n += 1
    with open(path, 'w', encoding='utf-8') as f:
        f.write(content)
    return n

def bump_index_html_version():
    """Casse le cache CDN de GitHub Pages en changeant l'URL de data.js a
    chaque ecriture reussie -- data.js etait fige depuis des semaines cote
    site public car son URL ne changeait jamais (audit du 08/09/2026)."""
    try:
        with open('index.html', 'r', encoding='utf-8') as f:
            content = f.read()
        new_content = re.sub(
            r'data\.js\?v=\d+',
            f'data.js?v={int(datetime.now(PARIS).timestamp())}',
            content, count=1
        )
        # 20/10/2026 : les autres scripts du site aussi (sinon le navigateur garde
        # une ancienne fiche_v2.js ou contre_expertises.js pendant des jours)
        new_content = re.sub(
            r'((?:live_patch|fiches|contre_expertises|analyses|fiche_v2)\.js)\?v=[0-9a-z]+',
            lambda m: f"{m.group(1)}?v={int(datetime.now(PARIS).timestamp())}",
            new_content
        )
        if new_content != content:
            with open('index.html', 'w', encoding='utf-8') as f:
                f.write(new_content)
            print("index.html : version data.js mise a jour (cache casse)")
    except Exception as e:
        print(f"  WARN bump version: {e}")

if __name__ == '__main__':
    main()
