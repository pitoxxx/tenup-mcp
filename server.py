#!/usr/bin/env python3
"""
French Federation Tennis (FFT) / Ten'Up MCP Server
Provides real-time access to Ten'Up tournament search, detailed tournament sheets,
club locator, official FFT ranking scales, ranking simulation engine, and UTR conversion.
"""

from __future__ import annotations

import os
import re
import json
import logging
from typing import Any, Dict, List, Optional
from datetime import date, datetime, timedelta

import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("tenup-mcp")

mcp = FastMCP("tenup-fft")

BASE_URL = "https://tenup.fft.fr"
API_BASE = f"{BASE_URL}/back/public/v1"

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Content-Type": "application/json",
    "Origin": BASE_URL,
    "Referer": f"{BASE_URL}/recherche/tournois/resultats",
    "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
}

# --- FFT TAXONOMY & RANKING CONSTANTS ---

ECHELON_MAP: Dict[int, str] = {
    60: "NC",
    63: "40/2",
    64: "40/1",
    65: "40",
    70: "30/5",
    80: "30/4",
    90: "30/3",
    100: "30/2",
    110: "30/1",
    120: "30",
    130: "15/5",
    140: "15/4",
    150: "15/3",
    160: "15/2",
    170: "15/1",
    180: "15",
    190: "5/6",
    200: "4/6",
    210: "3/6",
    220: "2/6",
    230: "1/6",
    240: "0",
    243: "-2/6",
    244: "-4/6",
    245: "-15",
    260: "N1",
}

RANKING_TO_ECHELON: Dict[str, int] = {v.upper(): k for k, v in ECHELON_MAP.items()}
# Synonyms
RANKING_TO_ECHELON.update({
    "1ÈRE SÉRIE": 260,
    "1ERE SERIE": 260,
    "PROMO": 260,
    "NON CLASSÉ": 60,
    "NON CLASSE": 60,
})

AGE_CATEGORY_MAP: Dict[str, int] = {
    "7/10": 65, "7/10 ANS": 65,
    "7 ANS": 70, "8 ANS": 80, "9 ANS": 90, "10 ANS": 95,
    "11 ANS": 110, "11/12 ANS": 120, "12 ANS": 125,
    "13 ANS": 130, "13/14 ANS": 140, "14 ANS": 145,
    "15/16 ANS": 160, "17/18 ANS": 180,
    "SENIOR": 200, "SENIORS": 200,
    "35": 350, "35 ANS": 350, "+35": 350,
    "40": 400, "40 ANS": 400, "+40": 400,
    "45": 450, "45 ANS": 450, "+45": 450,
    "50": 500, "50 ANS": 500, "+50": 500,
    "55": 550, "55 ANS": 550, "+55": 550,
    "60": 600, "60 ANS": 600, "+60": 600,
    "65": 650, "65 ANS": 650, "+65": 650,
    "70": 700, "70 ANS": 700, "+70": 700,
    "75": 750, "75 ANS": 750, "+75": 750,
    "80": 800, "80 ANS": 800, "+80": 800,
}

FORMAT_LABELS: Dict[str, str] = {
    "SM": "Simple Messieurs",
    "SD": "Simple Dames",
    "DM": "Double Messieurs",
    "DD": "Double Dames",
    "DX": "Double Mixte",
}

# Standard scale for points required to maintain / reach rank (senior men reference)
POINTS_REQUIREMENTS: Dict[str, int] = {
    "NC": 0,
    "40": 5,
    "30/5": 40,
    "30/4": 75,
    "30/3": 115,
    "30/2": 165,
    "30/1": 220,
    "30": 280,
    "15/5": 350,
    "15/4": 420,
    "15/3": 500,
    "15/2": 580,
    "15/1": 670,
    "15": 770,
    "5/6": 870,
    "4/6": 980,
    "3/6": 1100,
    "2/6": 1250,
    "1/6": 1400,
    "0": 1600,
    "-2/6": 1850,
    "-4/6": 2150,
    "-15": 2500,
}

# Number of victories counted per evaluated rank
VICTORY_QUOTA: Dict[str, int] = {
    "NC": 5, "40": 5, "30/5": 5, "30/4": 5,
    "30/3": 6, "30/2": 6, "30/1": 6, "30": 6,
    "15/5": 7, "15/4": 7, "15/3": 7, "15/2": 7,
    "15/1": 8, "15": 8, "5/6": 8, "4/6": 8,
    "3/6": 8, "2/6": 8, "1/6": 8, "0": 8,
    "-2/6": 8, "-4/6": 8, "-15": 8,
}

ORDERED_RANKS = [
    "NC", "40", "30/5", "30/4", "30/3", "30/2", "30/1",
    "30", "15/5", "15/4", "15/3", "15/2", "15/1",
    "15", "5/6", "4/6", "3/6", "2/6", "1/6", "0",
    "-2/6", "-4/6", "-15", "N1"
]

UTR_CORRELATIONS = [
    ("1ère Série / N1-N30", 14.0, 16.5, "Top joueurs / Joueurs pros ATP/WTA"),
    ("-15", 12.8, 13.5, "Excellence nationale, niveau circuit secondaire"),
    ("-4/6", 12.0, 12.8, "Très haut niveau national, circuit CNGT"),
    ("-2/6", 11.5, 12.2, "Joueur de haut niveau régional / national"),
    ("0", 10.8, 11.5, "Seuil 0, joueur élite de club / ligue"),
    ("1/6", 10.2, 10.8, "Seconde série haute"),
    ("2/6", 9.6, 10.2, "Seconde série solide"),
    ("3/6", 9.0, 9.6, "Joueur de compétition régulier 2nde série"),
    ("4/6", 8.4, 9.0, "Joueur de compétition 2nde série"),
    ("5/6", 7.8, 8.4, "Entrée seconde série haute"),
    ("15", 7.2, 7.8, "Entrée en 2ème série"),
    ("15/1", 6.6, 7.2, "Haut de 3ème série"),
    ("15/2", 6.0, 6.6, "3ème série confirmée"),
    ("15/3", 5.4, 6.0, "3ème série intermédiaire"),
    ("15/4", 4.8, 5.4, "3ème série régulière"),
    ("15/5", 4.2, 4.8, "Entrée en 3ème série"),
    ("30", 3.6, 4.2, "Haut de 4ème série / transition"),
    ("30/1", 3.0, 3.6, "4ème série confirmée"),
    ("30/2", 2.4, 3.0, "4ème série intermédiaire"),
    ("30/3", 1.8, 2.4, "4ème série débutant tournois"),
    ("30/4", 1.4, 1.8, "4ème série loisir"),
    ("30/5 - NC", 1.0, 1.4, "Joueur débutant / non classé"),
]


# --- HELPER FUNCTIONS ---

_TOURNAMENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def _validate_tournament_id(value: str) -> str:
    cleaned = str(value).strip()
    if not _TOURNAMENT_ID_RE.fullmatch(cleaned):
        raise ValueError("Invalid tournament_id format.")
    return cleaned


def _get_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers=DEFAULT_HEADERS,
        timeout=25.0,
        follow_redirects=True,
    )


async def _geocode_city(client: httpx.AsyncClient, query: str) -> Optional[dict]:
    """Geocode a French city or zip code using Ten'Up's public autocomplete API."""
    clean = query.strip()
    clean_search = re.sub(r"\b\d{5}\b", "", clean).strip() or clean

    url = f"{API_BASE}/autocompletion/villes"
    resp = await client.get(url, params={"recherche": clean_search})
    if resp.status_code != 200:
        return None

    results = resp.json()
    if not results or not isinstance(results, list):
        return None

    # Try postal code match if present in user query
    zip_match = re.search(r"\b(\d{5})\b", clean)
    if zip_match:
        zip_code = zip_match.group(1)
        for r in results:
            if r.get("codePostal") == zip_code:
                return r

    return results[0]


def _numeric_id(id_str: str) -> str:
    """Extract numeric ID from homologation string, e.g. MOJA_299875 -> 299875."""
    m = re.search(r"(\d{4,})", str(id_str))
    return m.group(1) if m else str(id_str)


def _format_distance(dist_meters: Any) -> str:
    if dist_meters is None:
        return ""
    try:
        km = float(dist_meters) / 1000.0
        return f"{km:.1f} km"
    except Exception:
        return str(dist_meters)


# --- MCP TOOLS ---

@mcp.tool()
async def tenup_search_tournaments(
    city: Optional[str] = None,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    distance_km: int = 30,
    sport: str = "TENNIS",
    format: Optional[str] = None,
    category_age: Optional[str] = None,
    ranking: Optional[str] = None,
    date_start: Optional[str] = None,
    date_end: Optional[str] = None,
    limit: int = 15,
) -> str:
    """Search tennis, padel, or beach tennis tournaments on Ten'Up across France.
    
    Args:
        city: French city name or postal code (e.g. 'Paris', 'Lyon', '33000', 'Bordeaux', 'Nice').
        lat: Optional latitude if coordinates are directly known.
        lng: Optional longitude if coordinates are directly known.
        distance_km: Search radius around the location in kilometres (default: 30).
        sport: Sport type: 'TENNIS' (default), 'PADEL', or 'BEACH'.
        format: Match format filter: 'SM' (Simple Messieurs), 'SD' (Simple Dames), 'DM' (Double Messieurs), 'DD' (Double Dames), 'DX' (Double Mixte).
        category_age: Age category filter: 'Senior', '35 ans', '45 ans', '15/16 ans', '17/18 ans', etc.
        ranking: Ranking filter to match eligible tournaments, e.g. '30/1', '15/2', 'NC', '4/6', '0'.
        date_start: Start date in ISO format (YYYY-MM-DD), defaults to today.
        date_end: End date in ISO format (YYYY-MM-DD), defaults to 60 days from start.
        limit: Maximum number of tournaments to display (default: 15, max: 50).
    """
    sport_upper = sport.upper().strip()
    if sport_upper not in ("TENNIS", "PADEL", "BEACH"):
        sport_upper = "TENNIS"
    distance_km = max(1, min(int(distance_km), 200))
    limit = max(1, min(int(limit), 50))

    now_date = date.today()
    d_start = date.fromisoformat(date_start) if date_start else now_date
    d_end = date.fromisoformat(date_end) if date_end else (d_start + timedelta(days=60))

    start_iso = datetime.combine(d_start, datetime.min.time()).isoformat() + "Z"
    end_iso = datetime.combine(d_end, datetime.min.time()).isoformat() + "Z"

    async with _get_client() as client:
        # Resolve location coordinates
        geocoded_info = ""
        resolved_lat = lat
        resolved_lng = lng

        if resolved_lat is None or resolved_lng is None:
            target_city = city.strip() if city else "Paris"
            loc = await _geocode_city(client, target_city)
            if not loc or "latitude" not in loc or "longitude" not in loc:
                return f"⚠️ Impossible de géolocaliser la ville '{target_city}'. Veuillez préciser un nom de ville ou un code postal valide."
            resolved_lat = float(loc["latitude"])
            resolved_lng = float(loc["longitude"])
            geocoded_info = f"autour de **{loc.get('libelle', target_city)}** ({distance_km} km)"
        else:
            geocoded_info = f"aux coordonnées ({resolved_lat:.4f}, {resolved_lng:.4f}) dans un rayon de {distance_km} km"

        # Build payload
        body: Dict[str, Any] = {
            "pratique": sport_upper,
            "from": 0,
            "size": min(max(limit, 1), 50),
            "lat": resolved_lat,
            "lng": resolved_lng,
            "distance": distance_km,
            "type": [],
            "codeClub": None,
            "ligues": [],
            "comites": [],
            "dateDebut": start_iso,
            "dateFin": end_iso,
            "utiliserMesDonnees": False,
            "naturesEpreuves": [format.upper().strip()] if format else [],
            "typesEpreuves": [],
            "naturesTerrains": [],
            "categoriesJeu": [],
            "categoriesAge": [],
            "familles": [],
            "tournoiInterne": False,
            "classements": [],
            "inscriptionEnLigne": None,
            "paiementEnLigne": None,
            "filtres": True,
            "sort": "DISTANCE",
        }

        # Age category filter
        if category_age:
            cat_clean = category_age.upper().strip()
            for k, cat_id in AGE_CATEGORY_MAP.items():
                if k in cat_clean:
                    body["categoriesAge"] = [cat_id]
                    break

        # Ranking filter
        if ranking:
            r_clean = ranking.upper().strip()
            if r_clean in RANKING_TO_ECHELON:
                body["classements"] = [RANKING_TO_ECHELON[r_clean]]

        resp = await client.post(f"{API_BASE}/tournois", json=body)
        if resp.status_code != 200:
            return f"❌ Erreur Ten'Up (HTTP {resp.status_code}): {resp.text[:300]}"

        data = resp.json()
        total_found = data.get("nbResultats", 0)
        cards = data.get("cards", [])

        if not cards:
            return f"Aucun tournoi {sport_upper.lower()} trouvé {geocoded_info} entre le {d_start} et le {d_end}."

        out = [
            f"### 🎾 Tournois Ten'Up {sport_upper} - {total_found} trouvés {geocoded_info}\n",
            f"*Période : {d_start.strftime('%d/%m/%Y')} au {d_end.strftime('%d/%m/%Y')} (affichage des {min(len(cards), limit)} premiers)*\n",
        ]

        for idx, card in enumerate(cards[:limit], 1):
            t_id = card.get("idHomologation") or "Inconnu"
            num_id = _numeric_id(t_id)
            title = card.get("libelleTournoi") or "Tournoi"
            club_data = card.get("club") or {}
            club_name = club_data.get("libelle") or "Club non précisé"
            city_name = card.get("ville") or ""
            dist_str = _format_distance(card.get("distance"))
            d_deb = card.get("dateDebut", "")[:10]
            d_fin = card.get("dateFin", "")[:10]
            date_display = f"{d_deb} → {d_fin}" if d_deb != d_fin else d_deb

            epreuves = card.get("naturesEpreuves") or []
            epreuves_str = ", ".join(FORMAT_LABELS.get(e, e) for e in epreuves) if epreuves else "Toutes épreuves"

            inscr_enligne = "✅ Inscription en ligne" if card.get("inscriptionEnLigne") else "ℹ️ Inscription auprès du club"
            tenup_link = f"{BASE_URL}/tournoi/{num_id}"

            out.append(f"**{idx}. {title}** (`{t_id}`)")
            out.append(f"- 📍 **Lieu :** {club_name} ({city_name}) — *{dist_str}*")
            out.append(f"- 📅 **Dates :** {date_display}")
            out.append(f"- 🎯 **Épreuves :** {epreuves_str}")
            out.append(f"- 📝 **Modalité :** {inscr_enligne}")
            out.append(f"- 🔗 [Voir sur Ten'Up]({tenup_link})\n")

        return "\n".join(out)


@mcp.tool()
async def tenup_get_tournament_details(tournament_id: str) -> str:
    """Fetch the complete official tournament sheet (fiche-tournoi) from Ten'Up.
    
    Returns venue address, club contacts, surfaces, official tennis balls,
    judge-arbitre (JAT referee) contacts, authorized ranking tiers, and entry fees.

    Args:
        tournament_id: Homologation ID (e.g. 'MOJA_299875') or numeric tournament ID (e.g. '299875').
    """
    clean_id = _validate_tournament_id(tournament_id)
    num_id = _numeric_id(clean_id)
    hom_id = clean_id if "_" in clean_id else f"MOJA_{clean_id}"

    async with _get_client() as client:
        # 1. Fetch fiche-tournoi
        fiche_url = f"{API_BASE}/tournois/{hom_id}/fiche-tournoi"
        fiche_resp = await client.get(fiche_url)
        
        # Fallback if MOJA prefix didn't match
        if fiche_resp.status_code == 404 and "_" not in clean_id:
            fiche_url = f"{API_BASE}/tournois/FED_{clean_id}/fiche-tournoi"
            fiche_resp = await client.get(fiche_url)

        if fiche_resp.status_code != 200:
            return f"❌ Impossible de trouver la fiche du tournoi `{tournament_id}` (HTTP {fiche_resp.status_code})."

        fiche = fiche_resp.json()
        entete = fiche.get("entete") or {}
        tournoi = fiche.get("tournoi") or {}
        club = tournoi.get("club") or {}
        epreuves = fiche.get("epreuves") or []

        # 2. Fetch epreuves list details
        epreuves_resp = await client.get(f"{API_BASE}/tournois/{num_id}/epreuves")
        epreuves_extra = epreuves_resp.json() if epreuves_resp.status_code == 200 else []

        title = entete.get("libelle") or "Tournoi FFT"
        sport = fiche.get("pratique", "TENNIS")
        d_start = entete.get("dateDebut", "")
        d_end = entete.get("dateFin", "")

        is_tmc = "🏆 Format TMC (Tournoi Multi-Chances)" if entete.get("tmc") else ""
        is_ntc = "National Tennis Cup" if entete.get("ntc") else ""

        # Club & Venue
        club_nom = club.get("nom") or tournoi.get("nomClubAccueil") or "Club organisateur"
        club_code = club.get("code", "")
        adr1 = tournoi.get("adresse1") or ""
        adr2 = tournoi.get("adresse2") or ""
        cp = tournoi.get("codePostal") or ""
        ville = tournoi.get("ville") or ""
        adresse_complete = ", ".join(p for p in [adr1, adr2, f"{cp} {ville}".strip()] if p)

        surfaces = ", ".join(tournoi.get("surfaces") or []) or "Non renseignée"
        balles = tournoi.get("balles") or "Non renseignées"
        horaires = tournoi.get("horaires") or "Selon programmation du juge-arbitre"

        # Referee (Juge-Arbitre)
        ja = tournoi.get("jugeArbitre") or {}
        ja_nom = f"{ja.get('prenom', '')} {ja.get('nom', '')}".strip() or "Non renseigné"
        ja_tel = ja.get("tel") or "N/A"
        ja_email = ja.get("email") or "N/A"

        out = [
            f"## 🏆 {title} ({sport})",
            f"**ID Homologation :** `{clean_id}` | **Dates :** du {d_start} au {d_end}",
        ]
        if is_tmc or is_ntc:
            out.append(f"**Format spécifique :** {is_tmc} {is_ntc}")

        out.extend([
            "",
            "### 📍 Informations Club & Installations",
            f"- **Club :** {club_nom} (Code FFT : `{club_code}`)",
            f"- **Adresse :** {adresse_complete}",
            f"- **Surfaces :** {surfaces}",
            f"- **Balles officielles :** {balles}",
            f"- **Horaires des matchs :** {horaires}",
            "",
            "### 👤 Juge-Arbitre (JAT)",
            f"- **Nom :** {ja_nom}",
            f"- **Téléphone :** `{ja_tel}`",
            f"- **Email :** `{ja_email}`",
            "",
            "### 📋 Épreuves au programme",
        ])

        if not epreuves:
            out.append("*Aucun détail d'épreuve disponible.*")
        else:
            for ep in epreuves:
                ep_nom = ep.get("libelle") or "Épreuve"
                nature = ep.get("nature") or ""
                nature_desc = FORMAT_LABELS.get(nature, nature)
                c_min = ep.get("classementMin") or "NC"
                c_max = ep.get("classementMax") or "N1"
                t_adulte = ep.get("tarifAdulte")
                t_jeune = ep.get("tarifJeune")
                format_match = ep.get("formatMatch") or "Format standard FFT"

                tarifs = []
                if t_adulte is not None:
                    tarifs.append(f"Adulte: {t_adulte}€")
                if t_jeune is not None:
                    tarifs.append(f"Jeune: {t_jeune}€")
                tarif_str = ", ".join(tarifs) if tarifs else "Non renseigné"

                out.append(f"- **{ep_nom}** ({nature_desc})")
                out.append(f"  - Classements autorisés : de **{c_min}** à **{c_max}**")
                out.append(f"  - Format des matchs : *{format_match}*")
                out.append(f"  - Droits d'engagement : {tarif_str}")

        out.append("")
        out.append(f"🔗 [Accéder à la fiche officielle Ten'Up]({BASE_URL}/tournoi/{num_id})")

        return "\n".join(out)


@mcp.tool()
async def tenup_search_clubs(
    city: Optional[str] = None,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    distance_km: int = 20,
    sport: str = "TENNIS",
    limit: int = 10,
) -> str:
    """Find affiliated FFT tennis, padel, or beach clubs near a city or GPS point.

    Returns club name, official club code, address, court counts (outdoor and indoor),
    and available racket sports.

    Args:
        city: French city name or postal code (e.g. 'Marseille', 'Bordeaux', '75012').
        lat: Latitude if known.
        lng: Longitude if known.
        distance_km: Search radius in km (default: 20).
        sport: Filter by sport: 'TENNIS', 'PADEL', or 'BEACH'.
        limit: Number of clubs to display (default: 10).
    """
    sport_filter = sport.upper().strip()

    async with _get_client() as client:
        resolved_lat = lat
        resolved_lng = lng
        location_label = ""

        if resolved_lat is None or resolved_lng is None:
            target_city = city.strip() if city else "Paris"
            loc = await _geocode_city(client, target_city)
            if not loc or "latitude" not in loc:
                return f"⚠️ Impossible de géolocaliser la ville '{target_city}'."
            resolved_lat = float(loc["latitude"])
            resolved_lng = float(loc["longitude"])
            location_label = loc.get("libelle", target_city)
        else:
            location_label = f"({resolved_lat:.4f}, {resolved_lng:.4f})"

        url = f"{API_BASE}/clubs"
        params = {
            "lat": resolved_lat,
            "lng": resolved_lng,
            "distance": distance_km,
        }

        resp = await client.get(url, params=params)
        if resp.status_code != 200:
            return f"❌ Erreur Ten'Up (HTTP {resp.status_code}): {resp.text[:200]}"

        clubs = resp.json()
        if not clubs or not isinstance(clubs, list):
            return f"Aucun club trouvé autour de {location_label} dans un rayon de {distance_km} km."

        # Filter by sport if requested
        matching_clubs = []
        for c in clubs:
            pratiques = c.get("pratiques") or []
            if not sport_filter or sport_filter in [p.upper() for p in pratiques]:
                matching_clubs.append(c)

        out = [
            f"### 🎾 Clubs FFT trouvés autour de {location_label} ({len(matching_clubs)} clubs dans {distance_km} km)\n"
        ]

        for idx, c in enumerate(matching_clubs[:limit], 1):
            nom = c.get("nom", "Club inconnu")
            code = c.get("code", "")
            ville = c.get("ville", "")
            dist_str = _format_distance(c.get("distance"))
            courts_tot = c.get("nombreCourts", 0)
            courts_cov = c.get("nombreCourtsCouverts", 0)
            pratiques = ", ".join(c.get("pratiques") or [])

            out.append(f"**{idx}. {nom}** (Code: `{code}`)")
            out.append(f"- 📍 **Ville :** {ville} — *{dist_str}*")
            out.append(f"- 🎾 **Installations :** {courts_tot} courts dont {courts_cov} couverts")
            out.append(f"- 🏷️ **Disciplines :** {pratiques}\n")

        return "\n".join(out)


@mcp.tool()
async def tenup_get_ranking_scale(sport: str = "TENNIS") -> str:
    """Get the official FFT ranking scale, echelon breakdown, victory points table, and rules.

    Args:
        sport: 'TENNIS' (default) or 'PADEL'.
    """
    if sport.upper() == "PADEL":
        return """### 🎾 Barème et Système de Classement Padel FFT

Le classement Padel FFT est un **classement numérique national continu par points** :
- **Calcul mensuel :** Publié le 1er mardi de chaque mois sur Ten'Up.
- **Principe :** Chaque joueur accumule des points lors de tournois officiels FFT (P25, P100, P250, P500, P1000, P1500, P2000) et des championnats par équipes.
- **Comptabilisation :** Seuls les **10 meilleurs résultats** sur les 12 derniers mois glissants sont pris en compte.
- **Grille des points :** Le vainqueur d'un P250 marque 250 points, d'un P1000 marque 1000 points, d'un P2000 marque 2000 points.
"""

    return """### 🎾 Barème et Système de Classement Tennis FFT (Saison en cours)

#### 1. Hiérarchie des 4 Séries FFT
- **4ème Série (Découverte & Club) :** `NC`, `40`, `30/5`, `30/4`, `30/3`, `30/2`, `30/1`
- **3ème Série (Compétition Régionale) :** `30`, `15/5`, `15/4`, `15/3`, `15/2`, `15/1`
- **2ème Série (Haut Niveau Régional & National) :** `15`, `5/6`, `4/6`, `3/6`, `2/6`, `1/6`, `0`, `-2/6`, `-4/6`, `-15`
- **1ère Série (Élite Pro & Circuit) :** Joueurs et Joueuses numérotés de **N°1 à N°60** en France.

#### 2. Attribution des Points par Victoire
Le nombre de points rapportés par une victoire dépend de l'écart entre le classement de l'adversaire et le classement évalué du joueur :
- **Adversaire à +2 échelons ou plus :** +150 pts *(+100 pts en 4ème série)*
- **Adversaire à +1 échelon :** +100 pts *(+80 pts en 4ème série)*
- **Adversaire à échelon égal (E) :** +60 pts *(+50 pts en 4ème série)*
- **Adversaire à -1 échelon :** +30 pts *(+20 pts en 4ème série)*
- **Adversaire à -2 échelons :** +20 pts *(+10 pts en 4ème série)*
- **Adversaire à -3 échelons :** +15 pts *(uniquement pour les NC)*
- **Adversaire à -4 échelons ou moins :** 0 pt

#### 3. Quota de Victoires Prises en Compte ($V - E - 2I$)
On ne cumule pas toutes ses victoires : on retient un quota de ses **meilleures victoires** (entre 5 et 8 selon l'échelon), augmenté des victoires supplémentaires si le bilan victoires/défaites est positif.

#### 4. Bonifications & Pénalités
- **Championnat individuel :** +15 points de bonification par victoire en championnat individuel.
- **Absence de défaite par WO (Walk-Over) :** Bonification de +50 points sur la saison.
- **Pénalités WO :** À partir du 3ème WO non justifié, -100 points de pénalité.

#### 5. Calendrier de Calcul
- **Calcul mensuel :** Réalisé le **premier mardi de chaque mois**. Si les points accumulés dépassent le seuil de montée, le joueur monte immédiatement au nouveau classement (aucune descente en cours d'année).
- **Calcul annuel (septembre) :** Seul moment de la saison où une descente de classement peut être prononcée.
"""


@mcp.tool()
async def tenup_simulate_ranking(
    current_ranking: str,
    victories: str,
    defeats: Optional[str] = None,
    has_championship_bonus: bool = False,
    wo_count: int = 0,
) -> str:
    """Simulate your next monthly FFT ranking based on match victories and defeats.

    Calculates earned points, retained victories quota, and projected new ranking
    according to the official FFT calculation algorithm.

    Args:
        current_ranking: Current ranking, e.g. '30/1', '15/3', 'NC', '4/6'.
        victories: Comma-separated list of opponent rankings beaten, e.g. '30, 30, 15/5, 15/4'.
        defeats: Comma-separated list of defeats, e.g. '15/2, 15/1, WO'.
        has_championship_bonus: Set True if you played individual championship matches (+15 pts bonus/win).
        wo_count: Number of unexcused Walk-Overs (defeats by forfeit).
    """
    cur_rank = current_ranking.upper().strip()
    if cur_rank not in RANKING_TO_ECHELON:
        return f"⚠️ Classement actuel '{current_ranking}' non reconnu. Formats valides : NC, 40, 30/5, ..., 15, 5/6, 0, -15."

    # Parse victories
    vic_list = [v.upper().strip() for v in re.split(r"[,;|\s]+", victories) if v.strip()]
    def_list = [d.upper().strip() for d in re.split(r"[,;|\s]+", defeats or "") if d.strip()]

    def points_for_match(eval_rank: str, opp_rank: str) -> int:
        if opp_rank not in RANKING_TO_ECHELON or eval_rank not in RANKING_TO_ECHELON:
            return 0
        diff = ORDERED_RANKS.index(opp_rank) - ORDERED_RANKS.index(eval_rank)
        is_fourth_serie = ORDERED_RANKS.index(eval_rank) <= ORDERED_RANKS.index("30/1")

        if diff >= 2:
            return 100 if is_fourth_serie else 150
        elif diff == 1:
            return 80 if is_fourth_serie else 100
        elif diff == 0:
            return 50 if is_fourth_serie else 60
        elif diff == -1:
            return 20 if is_fourth_serie else 30
        elif diff == -2:
            return 10 if is_fourth_serie else 20
        elif diff == -3 and eval_rank == "NC":
            return 15
        return 0

    # Test each rank from highest to lowest to find the highest echelon attained
    best_attained_rank = cur_rank
    best_points = 0
    best_breakdown: List[tuple[str, int]] = []
    quota_used = 5

    # Target ranks to evaluate: from highest down to current
    start_idx = ORDERED_RANKS.index(cur_rank)
    
    for r_idx in range(len(ORDERED_RANKS) - 2, start_idx - 1, -1):
        target_rank = ORDERED_RANKS[r_idx]
        required = POINTS_REQUIREMENTS.get(target_rank, 99999)
        base_quota = VICTORY_QUOTA.get(target_rank, 6)

        # Calculate points against each victory
        match_scores = [(opp, points_for_match(target_rank, opp)) for opp in vic_list]
        match_scores.sort(key=lambda x: x[1], reverse=True)

        # Total points from best quota
        retained = match_scores[:base_quota]
        pts_vic = sum(p for _, p in retained)

        # Bonus
        bonus = 0
        if has_championship_bonus:
            bonus += 15 * len([v for v in vic_list if v in RANKING_TO_ECHELON])
        if wo_count == 0:
            bonus += 50  # Bonus absence de WO

        total_pts = pts_vic + bonus
        if wo_count >= 3:
            total_pts -= 100

        if total_pts >= required:
            best_attained_rank = target_rank
            best_points = total_pts
            best_breakdown = retained
            quota_used = base_quota
            break

    # If no upgrade, calculate at current rank
    if best_attained_rank == cur_rank:
        base_quota = VICTORY_QUOTA.get(cur_rank, 6)
        match_scores = [(opp, points_for_match(cur_rank, opp)) for opp in vic_list]
        match_scores.sort(key=lambda x: x[1], reverse=True)
        retained = match_scores[:base_quota]
        bonus = (50 if wo_count == 0 else 0) + (15 * len(vic_list) if has_championship_bonus else 0)
        best_points = sum(p for _, p in retained) + bonus
        best_breakdown = retained
        quota_used = base_quota

    # Next rank analysis
    next_idx = ORDERED_RANKS.index(best_attained_rank) + 1
    next_rank = ORDERED_RANKS[next_idx] if next_idx < len(ORDERED_RANKS) - 1 else None
    pts_to_next = 0
    if next_rank:
        req_next = POINTS_REQUIREMENTS.get(next_rank, 0)
        pts_to_next = max(0, req_next - best_points)

    out = [
        f"### 🎾 Résultat de la Simulation FFT pour un joueur {cur_rank}",
        f"- **Classement simulé :** **{best_attained_rank}** " + ("🎉 *(Montée !)*" if best_attained_rank != cur_rank else "*(Maintien)*"),
        f"- **Points totaux calculés :** **{best_points} pts** (Quota de {quota_used} meilleures victoires retenues)",
        "",
        "#### 📊 Détail des victoires retenues :",
    ]

    for opp, pts in best_breakdown:
        out.append(f"- Victoire contre **{opp}** : `{pts} pts`")

    if wo_count == 0:
        out.append("- 🎁 **Bonus absence de WO :** `+50 pts`")
    if has_championship_bonus:
        out.append("- 🎖️ **Bonus championnats individuels :** inclus")

    out.append("")
    if next_rank:
        out.append(f"🎯 **Prochain échelon ({next_rank}) :** Il vous manque environ **{pts_to_next} pts** pour atteindre le seuil ({POINTS_REQUIREMENTS.get(next_rank)} pts).")

    return "\n".join(out)


@mcp.tool()
async def tenup_compare_fft_utr(
    fft_ranking: Optional[str] = None,
    utr_rating: Optional[float] = None,
) -> str:
    """Convert and compare French Tennis Federation (FFT) ranking with UTR Sports rating.

    Provide either an FFT ranking (e.g. '15/2', '4/6', '30') or a UTR rating (e.g. 8.4)
    to get the corresponding statistical equivalence.

    Args:
        fft_ranking: FFT ranking string (e.g. '30/1', '15/4', '15', '4/6', '0', '-4/6').
        utr_rating: UTR rating float (e.g. 5.5, 8.2, 11.0).
    """
    if fft_ranking:
        clean_fft = fft_ranking.upper().strip()
        matched = None
        for rank, u_min, u_max, desc in UTR_CORRELATIONS:
            if clean_fft == rank or (clean_fft in rank):
                matched = (rank, u_min, u_max, desc)
                break

        if matched:
            rank, u_min, u_max, desc = matched
            return (
                f"### 🎾 Équivalence FFT → UTR pour **{rank}**\n\n"
                f"- **UTR estimé :** **{u_min:.2f} - {u_max:.2f}**\n"
                f"- **Niveau & Profil :** {desc}\n\n"
                f"*Note : Les correspondances UTR/FFT sont basées sur les résultats statistiques constatés en tournois homologués.*"
            )

    if utr_rating is not None:
        val = float(utr_rating)
        matched_rank = None
        for rank, u_min, u_max, desc in UTR_CORRELATIONS:
            if u_min <= val <= u_max:
                matched_rank = (rank, desc)
                break

        if not matched_rank:
            if val > 14.0:
                matched_rank = ("1ère Série / Top 60", "Joueur professionnel ATP/WTA")
            else:
                matched_rank = ("NC / 30/5", "Joueur débutant ou non classé")

        rank, desc = matched_rank
        return (
            f"### 🎾 Équivalence UTR → FFT pour **UTR {val:.2f}**\n\n"
            f"- **Classement FFT estimé :** **{rank}**\n"
            f"- **Niveau & Profil :** {desc}\n\n"
            f"*Astuce : Vous pouvez utiliser l'outil `utr_search_players` de votre serveur UTR pour comparer votre profil exact.*"
        )

    # Full conversion chart if neither specified
    rows = [
        "### 🎾 Grille de Correspondance FFT / UTR Sports\n",
        "| Classement FFT | Fourchette UTR | Niveau / Profil |",
        "| :--- | :--- | :--- |",
    ]
    for rank, u_min, u_max, desc in UTR_CORRELATIONS:
        rows.append(f"| **{rank}** | `{u_min:.1f} - {u_max:.1f}` | {desc} |")

    return "\n".join(rows)


if __name__ == "__main__":
    mcp.run()
