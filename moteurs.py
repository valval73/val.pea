"""Moteur economique d'une action (methode v2, 04/12/2026).

Diversifier par MOTEUR, pas par secteur : deux lignes qui baissent pour la
meme raison (IA, luxe chinois, petrole, taux) ne diversifient rien.
Regle : au plus 2 lignes par moteur. Classement par le libelle de secteur ;
a corriger a la main dans OVERRIDE si un libelle trompe.
"""
import re

RULES = [
    ('Electrification & automatisation', r"[ée]lectri|automatisation|connecteurs|climatisation"),
    ('Energie & matieres premieres', r"[ée]nergie|energy|petrol|LNG|GNL|minier|mines|basic materials|acier|ciment|mat[ée]riaux|chimie"),
    ('Semi-conducteurs & materiel', r"semi|EUV|electronique|technology"),
    ('Logiciel & donnees', r"logiciel|SaaS|ERP|IT\b|ESN|services informatiques|cloud|internet|[ée]tudes de march"),
    ('Luxe & consommateur aise', r"luxe|parfum|spiritueux|yacht|consumer cyclical"),
    ('Sante', r"sant[ée]|pharma|healthcare|medical|optique|hom[ée]opathie|EHPAD"),
    ('Consommation de base', r"consumer defensive|alimentaire|agroalimentaire|restauration collective"),
    ('Finance & paiements', r"banque|assurance|financial|paiement|bourse|holding"),
    ('Industrie & services aux entreprises', r"industr|services|tests|certification|logistique|location|a[ée]ronaut|d[ée]fense|ferroviaire|construction|gaz"),
    ('Immobilier', r"immobili|entrep[oô]ts|retail parks|fonci"),
    ('Medias & telecoms', r"m[ée]dia|t[ée]l[ée]com|communication|publicit"),
    ('Services collectifs', r"utilities|eau|services collectifs"),
]
OVERRIDE = {}


def moteur(ticker, sector):
    if ticker in OVERRIDE:
        return OVERRIDE[ticker]
    sec = (sector or '').replace('(compte-titres)', '')
    for name, rx in RULES:
        if re.search(rx, sec, re.I):
            return name
    return 'Autre'
