"""
Tier-1 and Tier-2 material registry with Appendix A emission factors.

Tier-1: pre-approved materials from Table 6.3.
Tier-2: user-added materials, require EFsub and DOC to be set before
        they are marked `is_complete = True` (completion gate, Eq 6.5).
"""
from __future__ import annotations

from typing import Dict, Optional
from engine.schema import Material, MaterialFactors

# ---------------------------------------------------------------------------
# Global-warming potentials (Eq 11.1) and landfill-gas defaults
# ---------------------------------------------------------------------------
# CH4 is AR6 (IPCC 2021). WIEGO's calculator uses AR5 (28); the 0.36% gap is
# immaterial (Emission Factors!F6 = 28). N2O is AR6 (273); BC is Bond et al.
# (2013) / IPCC AR5 (590), the value used by WIEGO (Emission Factors!F8); SWEET
# uses 900 (Bond 2013 total forcing) as an upper estimate.
GWP_CH4: float = 27.9           # AR6 100-yr GWP for CH4 (tCO2e per tCH4)
GWP_N2O: float = 273.0          # AR6 100-yr GWP for N2O (tCO2e per tN2O)
GWP_BC: float = 590.0           # Bond et al. 2013 / IPCC AR5 100-yr GWP for black carbon
MOLECULAR_RATIO_CH4_C: float = 16.0 / 12.0  # CH4/C mass ratio = 1.333
MOLECULAR_RATIO_CO2_C: float = 44.0 / 12.0  # CO2/C mass ratio = 3.667
DOC_F: float = 0.50             # Fraction of deposited DOC that decomposes (IPCC 2006b Tab.3.5)
F_CH4: float = 0.50             # Volumetric fraction of CH4 in landfill gas (IPCC 2006b Tab.3.5)
MCF_DEFAULT: float = 1.0        # Methane correction factor - managed landfill (IPCC 2006b)

# Open-burning method constants (Channel 5, Eq 11.9), from the WIEGO calculator
# (the primary source for Layer A; Open Burning sheet + Emission Factors!H14:H17)
# and IPCC 2006 Vol.5 Ch.5. Verified against SWEET (Assumptions!B88:G95); the two
# tools differ (SWEET: CH4 3.7 kg/t, CO2 flat 1453 kg/t) - WIEGO is used here.
OF_OPEN_BURN: float = 0.58      # Oxidation factor for open burning (Emission Factors!H14 = 58%)
_EF_BURN_CH4_KG_T: float = 6.5  # CH4 per t waste burned (Emission Factors!H15 = 6500 g/t)
_EF_BURN_N2O_KG_T: float = 0.15  # N2O per t waste burned (Emission Factors!H16 = 150 g/t)
_EF_BURN_BC_KG_T: float = 0.65  # Black carbon per t waste burned (Emission Factors!H17)

# Flat combustion-product credit applied to EVERY combustible material burned
# (the per-material part is only the fossil CO2, below). tCO2e avoided per tonne.
_FLAT_OPEN_BURN: float = (
    _EF_BURN_CH4_KG_T * GWP_CH4
    + _EF_BURN_N2O_KG_T * GWP_N2O
    + _EF_BURN_BC_KG_T * GWP_BC
) / 1000.0


def _ch1_ef(doc: float, mcf: float = MCF_DEFAULT, f_ch4: float = F_CH4,
            doc_f: float = DOC_F) -> float:
    """
    Pre-compute the per-tonne Channel-1 avoided-CH4 factor (Eq 11.4-11.5).

        L0(j) = MCF · DOC · DOC_f · F · (16/12)        [t CH4 per t material]
        EF1   = L0(j) · GWP_CH4                         [t CO2eq per t diverted]

    Matches the WIEGO calculator exactly (Collection!D27 + H48). Returned value
    is positive (avoided emissions per tonne of biodegradable material diverted
    from landfill). The landfill-gas recovery (R) and cover oxidation (OX) terms
    are NOT applied here - they are applied downstream in
    environment._channel1 as (1-R)(1-OX), defaulting to 0 (upper-bound credit,
    matching the WIEGO tool which applies neither).
    """
    return doc * doc_f * mcf * f_ch4 * MOLECULAR_RATIO_CH4_C * GWP_CH4


def _ef_open_burning(dm: float, cf: float, fcf: float) -> float:
    """
    Per-tonne avoided open-burning emissions for one material (Eq 11.9), positive.

    = fossil CO2 [dm·CF·FCF·OF·(44/12)]  +  flat CH4/N2O/BC combustion products.

    Biogenic CO2 is excluded via FCF (so wood/food/garden contribute only the
    flat term). Method and per-material dm/CF/FCF are WIEGO's (Open Burning
    sheet, rows 22-29 = IPCC 2006 Vol.5 Ch.5). Non-combustible materials
    (metals, glass) pass dm=cf=fcf=0 and so get only... nothing - they are
    handled as EF=0 in the build, never burned.
    """
    fossil_co2 = dm * cf * fcf * OF_OPEN_BURN * MOLECULAR_RATIO_CO2_C
    return fossil_co2 + _FLAT_OPEN_BURN


# ---------------------------------------------------------------------------
# Open-burning composition (WIEGO Open Burning sheet B22:G29 = IPCC 2006 Vol.5
# Ch.5): dry-matter fraction (dm), total carbon fraction of dry matter (CF),
# fossil-carbon fraction of total carbon (FCF). For the specific polymers, CF is
# the stoichiometric carbon mass fraction of the monomer (chemistry) with dm=1.0,
# FCF=1.0; WIEGO's dm/FCF and OF still apply. Materials absent here are
# non-combustible (metals, glass) → EF_open_burning = 0.
# ---------------------------------------------------------------------------
_BURN = {  # material → (dm, CF, FCF)
    # Plastics - per-polymer stoichiometric carbon fraction (monomer C / monomer mass):
    "PET":            (1.00, 0.625, 1.00),  # (C10H8O4)n: 120/192
    "HDPE":           (1.00, 0.857, 1.00),  # (C2H4)n: 24/28
    "LDPE":           (1.00, 0.857, 1.00),  # (C2H4)n
    "PP":             (1.00, 0.857, 1.00),  # (C3H6)n: 36/42
    "PVC":            (1.00, 0.384, 1.00),  # (C2H3Cl)n: 24/62.45 (Cl lowers carbon)
    "PS":             (1.00, 0.923, 1.00),  # (C8H8)n: 96/104
    "Other_Plastics": (1.00, 0.750, 1.00),  # WIEGO single "Plastic" category
    # Non-plastic combustibles - WIEGO Open Burning sheet directly:
    "Cardboard":      (0.90, 0.46, 0.01),
    "Paper":          (0.90, 0.46, 0.01),
    "Newspaper":      (0.90, 0.46, 0.01),
    "Textiles":       (0.80, 0.50, 0.20),
    "Rubber_Leather": (0.84, 0.67, 0.20),
    "Wood":           (0.85, 0.50, 0.00),   # biogenic carbon → fossil CO2 = 0
    "Organic_Food":   (0.40, 0.38, 0.00),   # biogenic
    "Garden_Waste":   (0.40, 0.49, 0.00),   # biogenic
    # Aluminium, Steel, Copper, Glass_*: omitted → non-combustible, EF = 0.
}


# ---------------------------------------------------------------------------
# Tier-1 pre-loaded registry (Table 6.3 + Appendix A)
# ---------------------------------------------------------------------------
# EFsub: tCO2eq avoided per tonne SOLD by substituting virgin material. Stored
#   negative (engine convention: negative = avoided). Magnitudes are the WIEGO
#   calculator's selected values (Emission Factors!B14:D26), converted kg→t
#   (÷1000). WIEGO's policy (PDF p.15) is GIZ/IFEU for paper & mixed plastic and
#   David A. Turner (2015) for specific materials; the source per material is in
#   the description. Values absent from the WIEGO tool are marked [*] and cite
#   the WIEGO PDF Table 5 survey or are set to 0 (no defensible factor).
# DOC: degradable organic carbon, WET-weight (IPCC 2006e Tab.2.4 / IPCC 2006b
#   Tab.3.5), confirmed by SWEET Default Values!B48:E53. Only Food, Garden, Wood,
#   Paper/Cardboard and Textiles are degradable; rubber/leather is grouped as
#   non-degradable by both SWEET and WIEGO, so is_biodegradable=False here.
# EF_open_burning is computed from _BURN via _ef_open_burning (see above), not
#   stored as a literal - every value is reproducible from the documented method.
# MCF=1.0 (managed) and DOC_f=F=0.5 come from the MaterialFactors defaults.

_TIER1_DATA = [
    # name,             biodeg, DOC,   EFsub,   source/description
    ("PET",             False,  0.000, -2.192, "Polyethylene terephthalate (GIZ 2009: 2192)"),
    ("HDPE",            False,  0.000, -1.149, "High-density polyethylene (GIZ 2010: 1149)"),
    ("PVC",             False,  0.000, -1.549, "Polyvinyl chloride (GIZ 2009: 1549)"),
    ("LDPE",            False,  0.000, -0.972, "Low-density polyethylene (Turner 2015: 972)"),
    ("PP",              False,  0.000, -1.184, "Polypropylene (Turner 2015: 1184)"),
    ("PS",              False,  0.000, -1.700, "Polystyrene [*] not in WIEGO tool; WIEGO PDF Table 5, Progres 2008: 1700"),
    ("Other_Plastics",  False,  0.000, -0.414, "Mixed / other plastics (GIZ 2009 Mixed Plastics: 414)"),
    ("Aluminium",       False,  0.000, -11.100, "Aluminium, all grades (Turner 2015: 11100)"),
    ("Steel",           False,  0.000, -0.862, "Steel and ferrous metals (Turner 2015: 862)"),
    ("Copper",          False,  0.000, -3.577, "Copper / non-ferrous (Turner 2015 'Scrap metal': 3577) [*] generic-scrap proxy"),
    ("Cardboard",       True,   0.40,  -0.820, "Corrugated cardboard / OCC (GIZ 2009 Paper & Cardboard: 820)"),
    ("Paper",           True,   0.40,  -0.820, "Mixed paper (GIZ 2009: 820)"),
    ("Newspaper",       True,   0.40,  -0.820, "Newsprint (GIZ 2009 Paper & Cardboard: 820)"),
    ("Glass_Clear",     False,  0.000, -0.480, "Clear glass (Turner 2015: 480)"),
    ("Glass_Coloured",  False,  0.000, -0.480, "Coloured glass (Turner 2015: 480)"),
    ("Organic_Food",    True,   0.15,   0.000, "Food / organic waste (no substitution credit; DOC 0.15 IPCC 2006e Tab.2.4)"),
    ("Garden_Waste",    True,   0.20,   0.000, "Green / garden waste (no substitution credit; DOC 0.20 IPCC 2006e Tab.2.4)"),
    ("Textiles",        True,   0.24,  -2.181, "Textiles and clothing (Turner 2015: 2181; DOC 0.24 IPCC 2006e)"),
    ("Wood",            True,   0.43,   0.000, "Wood and timber [*] no virgin-substitution factor in WIEGO/SWEET; DOC 0.43 IPCC 2006e/SWEET"),
    ("Rubber_Leather",  False,  0.000, -0.636, "Rubber and leather (Turner 2015: 636). Non-degradable: SWEET groups it in 'Other' and WIEGO omits its landfill DOC, so no Channel 1 credit."),
]


def _build_tier1() -> Dict[str, Material]:
    registry: Dict[str, Material] = {}
    for name, biodeg, doc, efsub, desc in _TIER1_DATA:
        dm_cf_fcf = _BURN.get(name)
        ef_burn = _ef_open_burning(*dm_cf_fcf) if dm_cf_fcf else 0.0
        factors = MaterialFactors(
            DOC=doc,
            EFsub=efsub,
            EF_open_burning=ef_burn,
        )
        registry[name] = Material(
            name=name,
            tier=1,
            is_biodegradable=biodeg,
            factors=factors,
            description=desc,
            is_complete=True,
        )
    return registry


# Module-level registry (mutable; extended by user Tier-2 additions)
_registry: Dict[str, Material] = _build_tier1()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_all() -> Dict[str, Material]:
    """Return a snapshot of the current registry."""
    return dict(_registry)


def get(name: str) -> Optional[Material]:
    return _registry.get(name)


def get_or_create(name: str) -> Material:
    """Return existing material or create a skeleton Tier-2 entry."""
    if name not in _registry:
        _registry[name] = Material(
            name=name,
            tier=2,
            is_complete=False,
            description="User-added Tier-2 material",
        )
    return _registry[name]


def register_tier2(
    name: str,
    efsub: float,
    doc: float = 0.0,
    ef_open_burning: float = 0.0,
    is_biodegradable: bool = False,
    description: str = "",
) -> Material:
    """
    Add or update a Tier-2 material with mandatory completion fields.
    Marks the material as complete once EFsub is provided (Eq 6.5 completion gate).
    """
    factors = MaterialFactors(
        DOC=doc,
        EFsub=efsub,
        EF_open_burning=ef_open_burning,
    )
    mat = Material(
        name=name,
        tier=2,
        is_biodegradable=is_biodegradable,
        factors=factors,
        description=description,
        is_complete=True,
    )
    _registry[name] = mat
    return mat


def completion_status(names: list[str]) -> Dict[str, bool]:
    """Return completion status for each named material (Eq 6.5)."""
    return {n: (_registry[n].is_complete if n in _registry else False) for n in names}


def ch1_ef(material_name: str) -> float:
    """Channel-1 avoided-CH4 factor for a material (Eq 11.4)."""
    mat = _registry.get(material_name)
    if mat is None or not mat.is_biodegradable:
        return 0.0
    f = mat.factors
    return _ch1_ef(f.DOC, f.MCF, f.F_ch4, f.DOC_f)


def efsub(material_name: str) -> float:
    """Substitution emission factor (Eq 11.6). Negative = avoided."""
    mat = _registry.get(material_name)
    return mat.factors.EFsub if mat else 0.0


def ef_open_burning(material_name: str) -> float:
    """Open-burning emission factor (Eq 11.9)."""
    mat = _registry.get(material_name)
    return mat.factors.EF_open_burning if mat else 0.0
