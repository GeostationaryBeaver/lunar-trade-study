# Central place for hardware presets used by all performance scripts.
#
# Sources and references:
# - LRO and LLCD: eoPortal mission pages (Earth links; see DTE_PRESETS)
# - Tesat LCT135: 1.8-5.6 Gbps @ 45-80k km, 135mm aperture, 1064nm
# - Electra UHF: 390-450 MHz, up to 2 Mbps adaptive rate
#
# Rates quoted below are link-budget rates from throughput.py with no added losses.
#
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class LinkParams:
    """Link budget parameters for RF or optical links.

    For RF links: Set noise_temp_K and required_ebn0_db (photons_per_bit = None)
    For optical links: Set photons_per_bit (noise_temp_K and required_ebn0_db = None)

    The throughput model auto-selects based on which parameters are set.
    """

    wavelength_m: float  # e.g., 0.032 m for X-band; 1.55e-6 m for 1550nm optical
    tx_power_w: float  # transmitter power (W)
    tx_effective_aperture_m2: float
    rx_effective_aperture_m2: float
    derating_factor_linear: float  # e.g., 1.2 for 20% extra loss
    beams_per_terminal: int
    # RF link parameters (thermal noise model)
    noise_temp_K: Optional[float] = None  # System noise temperature
    required_ebn0_db: Optional[float] = None  # Required Eb/N0 for target BER
    # Optical link parameter (photon-counting model)
    photons_per_bit: Optional[float] = None  # Receiver sensitivity in photons/bit
    # Modem/hardware ceiling on the data rate (bps). None = no ceiling modelled.
    max_rate_bps: Optional[float] = None


# --- Data-rate caps ---
# PLACEHOLDERS WITHOUT A SOURCE: round numbers chosen to stop short lunar links from
# returning Tbps. Replace them once terminals are sized (see TODOS.md section 4 item 5).
# Presets that do not reference one of these are uncapped.
PLACEHOLDER_MAX_RATE_KA_BPS = 1e9  # any Ka-band link
PLACEHOLDER_MAX_RATE_OPTICAL_DTE_BPS = 1e9
PLACEHOLDER_MAX_RATE_OPTICAL_ISL_BPS = 10e9


# --- Proximity (surface-to-orbiter, rover-to-rover) ---
# References:
# - Edwards et al. 2016 Table 3: relay link rates at 19,500 km
# - Iiyama et al. 2025 Table 5: Ka-band link budget parameters (T_sys=470K)
# - Gladden et al. 2021: Commsat throughput study (T_sys=118.6K)
# - Electra UHF: L3Harris (390-450 MHz, up to 2 Mbps)
#
# NOT YET SIZED FOR THE MOON. The hardware below comes from Mars relay studies, which the link
# budget was checked against (Edwards: 5.6 of 5.8 Mbps in X-band, 69 of 70 Mbps in Ka-band, at
# 19,500 km). From a low lunar orbit, a few hundred to about 1,500 km away, most of it is
# oversized. From an NRHO apolune, about 70,000 km away, most of it is too weak for 10 Mbps.
# Lunar terminals are still to be chosen; see TODOS.md, section 4 item 5.
#
# Common parameters (from Iiyama Table 5 + Edwards calibration):
#   T_sys = 470 K, Eb/N0 = 3 dB, implementation_loss = 10 dB
PROXIMITY_PRESETS = {
    # UHF proximity link (Electra-class)
    # Performance: 2.5 Mbps @ 500 km, 0.27 Mbps @ 1,500 km, 0.13 kbps @ 70,000 km
    # Note: the Electra radio itself stops at 2 Mbps. That limit is not modelled, so the
    # 500 km rate is slightly too high.
    "uhf_electra": LinkParams(
        wavelength_m=0.75,  # ~400 MHz UHF
        tx_power_w=10.0,
        tx_effective_aperture_m2=0.045,  # about 0 dBi at this wavelength; 10 dBi would need 0.45 m^2
        rx_effective_aperture_m2=0.10,  # Orbiter UHF antenna
        derating_factor_linear=10.0,
        beams_per_terminal=1,
        noise_temp_K=470.0,
        required_ebn0_db=3.0,
    ),
    # X-band proximity (30cm/15W -> 1m, from Edwards Table 3)
    # Performance: 8.5 Gbps @ 500 km, 946 Mbps @ 1,500 km, 0.43 Mbps @ 70,000 km. Uncapped, so
    # short lunar links are far faster than a real X-band radio.
    "x_band": LinkParams(
        wavelength_m=0.0357,  # 8.4 GHz X-band
        tx_power_w=15.0,
        tx_effective_aperture_m2=0.0459,  # 30cm @ 65% eff
        rx_effective_aperture_m2=0.510,  # 1m @ 65% eff
        derating_factor_linear=10.0,
        beams_per_terminal=1,
        noise_temp_K=470.0,
        required_ebn0_db=3.0,
    ),
    # Ka-band proximity (30cm/15W -> 1m, from Edwards Table 3)
    # Performance: 105 Gbps @ 500 km and 11.6 Gbps @ 1,500 km before the cap, so the 1 Gbps
    # placeholder sets the rate in low lunar orbit. 5.3 Mbps @ 70,000 km.
    "ka_band": LinkParams(
        wavelength_m=0.0094,  # 32 GHz Ka-band
        tx_power_w=15.0,
        tx_effective_aperture_m2=0.0424,  # 30cm @ 60% eff
        rx_effective_aperture_m2=0.471,  # 1m @ 60% eff
        derating_factor_linear=10.0,
        beams_per_terminal=1,
        noise_temp_K=470.0,
        required_ebn0_db=3.0,
        max_rate_bps=PLACEHOLDER_MAX_RATE_KA_BPS,
    ),
    # Ka-band proximity compact (Iiyama 2025: 40cm/10W <-> 40cm)
    # Performance: 9.5 Gbps @ 500 km and 1.06 Gbps @ 1,500 km before the cap, so the 1 Gbps
    # placeholder sets both. 0.49 Mbps @ 70,000 km.
    "ka_band_compact": LinkParams(
        wavelength_m=0.0113,  # 26.5 GHz Ka-band (Iiyama)
        tx_power_w=10.0,
        tx_effective_aperture_m2=0.0628,  # 40cm @ 50% eff
        rx_effective_aperture_m2=0.0628,  # 40cm @ 50% eff (symmetric)
        derating_factor_linear=10.0,
        beams_per_terminal=1,
        noise_temp_K=470.0,
        required_ebn0_db=3.0,
        max_rate_bps=PLACEHOLDER_MAX_RATE_KA_BPS,
    ),
    # X-band proximity compact (40cm/10W <-> 40cm, symmetric)
    # Consistent with ka_band_compact but at X-band frequency
    # Performance: 1.6 Gbps @ 500 km, 180 Mbps @ 1,500 km, 0.083 Mbps @ 70,000 km. Uncapped.
    "x_band_compact": LinkParams(
        wavelength_m=0.0357,  # 8.4 GHz X-band
        tx_power_w=10.0,
        tx_effective_aperture_m2=0.0817,  # 40cm @ 65% eff
        rx_effective_aperture_m2=0.0817,  # 40cm @ 65% eff (symmetric)
        derating_factor_linear=10.0,
        beams_per_terminal=1,
        noise_temp_K=470.0,
        required_ebn0_db=3.0,
    ),
    # Optical proximity (Giggenbach et al. 2023)
    # Ref: Giggenbach 2023 Table 1 - OSIRISv2 achieves 1 Gbps @ 510 km LEO with 1W
    # Ref: Giggenbach 2023 Section 5.2 - "optimized APD-RFE: 250 photons/bit @ 1550 nm"
    # Ref: Giggenbach 2023 Table 4 - APD-RFE300M measured 241 ppb @ 300 Mbps
    # Oversized for low lunar orbit: the 4 W laser was chosen for 17,000 km links at Mars.
    # Performance: 360 Gbps @ 500 km, 40 Gbps @ 1,500 km, 18 Mbps @ 70,000 km. Uncapped.
    # The derating still holds a 5 dB atmospheric loss, which the Moon doesn't have. Removing it
    # is planned; see TODOS.md, "Left from the Mars version".
    "optical": LinkParams(
        wavelength_m=1.55e-6,  # 1550 nm C-band (Giggenbach Table 1, Section 5.2)
        tx_power_w=4.0,  # scaled up from OSIRISv2's 1W; see above
        tx_effective_aperture_m2=0.0039,  # 10cm dia @ 50% eff
        rx_effective_aperture_m2=0.0079,  # 15cm dia @ 45% eff
        derating_factor_linear=17.8,  # 12.5 dB (Edwards 2016: 5 dB atmospheric + 7.5 dB margin)
        beams_per_terminal=1,
        photons_per_bit=250.0,  # Optimized APD (Giggenbach Section 5.2, Eq. 20)
    ),
}


@dataclass
class PntParams:
    sigma_range_m: float
    sigma_U_m: float
    power_w: float


# Ranging errors are placeholders inherited from the Mars study. A lunar error budget is planned; see TODOS.md,
# section 4 item 10b.
PNT_PRESETS = {
    "gnss_10m": PntParams(sigma_range_m=10.0, sigma_U_m=1.0, power_w=20.0),
    "gnss_5m": PntParams(sigma_range_m=5.0, sigma_U_m=1.0, power_w=50.0),
    "gnss_2m": PntParams(sigma_range_m=2.0, sigma_U_m=1.0, power_w=75.0),
    "gnss_1m": PntParams(sigma_range_m=1.0, sigma_U_m=1.0, power_w=100.0),
    # Values actually used by all runs before the sigma fix in pnt_performance.py
    # (the old max() started at 10 m, so every preset ran as 10 m / 10 m).
    # Ranging 10 m is conservative vs. Zurria et al. 2025 (a Mars study) UERE ~3.4 m.
    "gnss_10m_dem10": PntParams(sigma_range_m=10.0, sigma_U_m=10.0, power_w=75.0),
}

# --- Crosslink (orbiter-to-orbiter) ---
# References:
# - Iiyama et al. 2025 Table 5: Ka-band ISL with 40cm antennas
# - Tesat LCT135 datasheet: 1.8 Gbps @ 80k km, 135mm aperture, 2.2W, 1064nm, homodyne BPSK
# - Coherent detection sensitivity: ~20-25 photons/bit (back-calculated from Tesat performance)
#
# ISL TYPES. Each entry below is one type. Every satellite uses the same type for now, but that
# is a choice made in the config, not a limit in the code. To add a type:
#   1. Add a LinkParams entry here, with a source for each number. Set photons_per_bit for
#      optical, or noise_temp_K and required_ebn0_db for RF, and max_rate_bps for the modem.
#   2. Name it in a spacecraft's `crosslink_comms` in the config. Nothing else has to change.
# One design may mix types. Two satellites link only if their types are compatible; see
# throughput.combine_link_params for the rule. For example, a 1550 nm terminal can't link to the
# 1064 nm `optical` type below.
CROSSLINK_PRESETS = {
    # Ka-band ISL (Iiyama 2025 configuration)
    # Ref: Iiyama Table 5 - 40cm @ 50% eff, 470K system noise, 26.5 GHz
    # Performance: 48 Gbps @ 500 km before the cap, so the 1 Gbps placeholder sets the rate on
    # short links. 746 Mbps @ 4,000 km, 2.4 Mbps @ 70,000 km.
    # Note: ISL is space-to-space, 3 dB derating = link margin only (no atmosphere)
    "ka_band": LinkParams(
        wavelength_m=0.0113,  # 26.5 GHz Ka-band (Iiyama Table 5)
        tx_power_w=10.0,
        tx_effective_aperture_m2=0.0628,  # 40cm @ 50% eff
        rx_effective_aperture_m2=0.0628,  # 40cm @ 50% eff
        derating_factor_linear=2.0,  # 3 dB (link margin, no atmosphere)
        beams_per_terminal=1,
        noise_temp_K=470.0,
        required_ebn0_db=3.0,
        max_rate_bps=PLACEHOLDER_MAX_RATE_KA_BPS,
    ),
    # Optical ISL (Tesat LCT135-class, coherent detection)
    # Ref: Tesat LCT135 datasheet - 135mm aperture, 2.2W, 1064nm, homodyne BPSK
    # Performance: the 10 Gbps placeholder cap sets the rate on links between low lunar orbits.
    # 2.4 Gbps @ 70,000 km (low orbit to NRHO apolune), 1.8 Gbps @ 80,000 km.
    # Note: Uses coherent detection (homodyne BPSK), NOT direct detection APD
    # Coherent detection achieves ~20-25 photons/bit vs ~250 for APD (Giggenbach 2023)
    # 23 photons/bit calibrated to match Tesat 1.8 Gbps @ 80k km with 2.2W
    "optical": LinkParams(
        wavelength_m=1.064e-6,  # 1064 nm (Tesat LCT standard)
        tx_power_w=2.2,  # Tesat LCT135 datasheet
        tx_effective_aperture_m2=0.0072,  # 135mm dia @ 50% eff
        rx_effective_aperture_m2=0.0072,  # 135mm dia @ 50% eff
        derating_factor_linear=2.0,  # 3 dB (link margin, no atmosphere)
        beams_per_terminal=1,
        photons_per_bit=23.0,  # Coherent detection, calibrated to Tesat LCT135
        max_rate_bps=PLACEHOLDER_MAX_RATE_OPTICAL_ISL_BPS,
    ),
}


# --- DTE (orbiter-Earth) ---
# Sized for the Earth-Moon distance: about 384,400 km on average, 406,700 km at most.
# PLACEHOLDERS: the final numbers, and whether terminals are swept, are still to be decided
# (see TODOS.md, "Earth terminals").
#
# References:
# - LRO: 40 W Ka-band transmitter at 25.65 GHz (eoPortal). It sends 100 Mbps in
#   a 300 MHz band, far below what this link budget allows.
# - LLCD on LADEE: 0.5 W laser, 10.8 cm telescope, 1550 nm, four 40 cm ground telescopes,
#   622 Mbps from lunar orbit (eoPortal)
# - Chang et al. 2024: photon-counting receiver, ~2 photons/bit at high rates
DTE_PRESETS = {
    # Ka-band DTE (LRO-class to an 18 m ground station)
    # The dish and ground antenna sizes are from general knowledge of LRO, not checked.
    # Performance: about 9 Gbps of link budget at 384,400 km, so the cap below sets the rate.
    "ka_band": LinkParams(
        wavelength_m=0.01169,  # 25.65 GHz
        tx_power_w=40.0,
        tx_effective_aperture_m2=0.243,  # 0.75 m @ 55% eff
        rx_effective_aperture_m2=152.7,  # 18 m @ 60% eff
        derating_factor_linear=3.0,  # ~5 dB implementation loss
        beams_per_terminal=1,
        noise_temp_K=100.0,  # as ka_lunar_dte
        required_ebn0_db=3.0,
        max_rate_bps=PLACEHOLDER_MAX_RATE_KA_BPS,
    ),
    # Optical DTE (LLCD-class)
    # The aperture efficiencies are assumed. The derating is calibrated so this hardware gives
    # LLCD's 622 Mbps at 384,400 km.
    "optical": LinkParams(
        wavelength_m=1.55e-6,
        tx_power_w=0.5,
        tx_effective_aperture_m2=0.0055,  # 10.8 cm @ 60% eff
        rx_effective_aperture_m2=0.251,  # four 40 cm @ 50% eff
        derating_factor_linear=12.2,  # calibrated to LLCD, see above
        beams_per_terminal=1,
        photons_per_bit=2.0,  # photon-counting receiver (Chang et al. 2024)
        max_rate_bps=PLACEHOLDER_MAX_RATE_OPTICAL_DTE_BPS,
    ),
    # Optical DTE sized for 100 Mbps at the greatest Earth-Moon distance
    # Same terminal as `optical`, with power set to give 125 Mbps (25% margin) at 406,700 km.
    "optical_100": LinkParams(
        wavelength_m=1.55e-6,
        tx_power_w=0.113,
        tx_effective_aperture_m2=0.0055,
        rx_effective_aperture_m2=0.251,
        derating_factor_linear=12.2,
        beams_per_terminal=1,
        photons_per_bit=2.0,
        max_rate_bps=PLACEHOLDER_MAX_RATE_OPTICAL_DTE_BPS,
    ),
    # Lunar Ka-band DTE (small-sat class, sized for ~384,000 km Earth-Moon range)
    # A modest stand-in until terminals are sized from real requirements.
    # Assumptions (placeholder, not from a specific mission):
    #   - 26 GHz, within the LNIS/SFCG lunar Ka return band (~25.5-27 GHz)
    #   - 0.5 m spacecraft dish @ 55% eff, 5 W RF
    #   - 18 m ground station @ 60% eff (commercial/NSN-class rather than DSN 34 m)
    #   - T_sys 100 K, Eb/N0 3 dB, ~5 dB implementation loss (same derating as ka_band)
    # Performance: ~455 Mbps @ 406,000 km (apogee), higher at perigee.
    "ka_lunar_dte": LinkParams(
        wavelength_m=0.01153,  # 26 GHz (c / 26e9)
        tx_power_w=5.0,  # small-sat Ka SSPA
        tx_effective_aperture_m2=0.108,  # 0.5 m @ 55% eff (pi*0.25^2*0.55)
        rx_effective_aperture_m2=152.7,  # 18 m @ 60% eff (pi*9^2*0.6)
        derating_factor_linear=3.0,  # ~5 dB implementation loss
        beams_per_terminal=1,
        noise_temp_K=100.0,  # ground Ka receiver incl. atmosphere (clear sky)
        required_ebn0_db=3.0,
        max_rate_bps=PLACEHOLDER_MAX_RATE_KA_BPS,
    ),
}


# --- Spacecraft Bus Classes ---
# Each bus class defines power constraints for constellation modeling.
#
# Payload fraction sources:
#   - Small (44%): ESCAPADE empirical data (128 W payload / 288 W total)
#     Ref: NASA NSSDCA spacecraft database
#   - Medium (55%): Interpolated between small and large
#   - Large (66%): Interpolated between medium and XL
#   - XL (77%): GEO communications satellites average
#     Ref: Fortescue et al., Spacecraft Systems Engineering, 4th ed., Table 10.8
#
# Physical basis: Fixed overhead costs (avionics, star trackers, ADCS) are
# amortized over larger payloads, so payload fraction increases with size.


@dataclass
class BusSpec:
    """Specification for a spacecraft bus class.

    Attributes:
        payload_fraction: Fraction of total power allocated to payload (0-1).
                         Used to derive total power from payload power.
        max_payload_power_w: Maximum power available for communication/PNT payloads.
                            Used for validation warnings.
    """

    payload_fraction: float
    max_payload_power_w: float


BUS_SPECS = {
    "small": BusSpec(
        payload_fraction=0.44,
        max_payload_power_w=500.0,
    ),
    "medium": BusSpec(
        payload_fraction=0.55,
        max_payload_power_w=1000.0,
    ),
    "large": BusSpec(
        payload_fraction=0.66,
        max_payload_power_w=2000.0,
    ),
    "xl": BusSpec(
        payload_fraction=0.77,
        max_payload_power_w=3500.0,
    ),
}


def select_bus_class(payload_power_w: float) -> str:
    """Select appropriate bus class based on payload power.

    Thresholds based on max_payload_power_w for each class,
    with some margin to avoid edge cases.

    Args:
        payload_power_w: Peak payload power in watts

    Returns:
        Bus class name: 'small', 'medium', 'large', or 'xl'
    """
    if payload_power_w < 200.0:
        return "small"
    elif payload_power_w < 500.0:
        return "medium"
    elif payload_power_w < 1200.0:
        return "large"
    else:
        return "xl"


# --- Dry Mass Regression ---
# dry_mass_kg = DRY_MASS_INTERCEPT_KG + DRY_MASS_SLOPE_KG_PER_KW * total_power_kW
#
# Solar arrays are sized for sunlight at the Moon (1 AU). Everything else comes from an inherited
# fit to Mars orbiters (ESCAPADE, EMM/Hope, TGO, MRO; R^2 = 0.963), so the array share for sunlight
# at Mars is taken out of its slope and the lunar share put in. This assumes every array gives the
# same W/kg at 1 AU and just meets the fitted power at Mars. It ignores eclipse charging, aging and
# pointing.
#
# Placeholder until real buses, each with its own array, are available; see TODOS.md,
# "Satellite buses".
DRY_MASS_INTERCEPT_KG = 128.0
_MARS_FIT_SLOPE_KG_PER_KW = 547.0
_MARS_SUN_DISTANCE_AU = 1.524  # mean
# Array output per kg at 1 AU. NASA's Small Spacecraft Technology State of the Art report (power
# chapter) puts current missions near 30 W/kg.
_ARRAY_W_PER_KG_AT_1_AU = 30.0
_ARRAY_KG_PER_KW_AT_MOON = 1000.0 / _ARRAY_W_PER_KG_AT_1_AU  # about 33
_ARRAY_KG_PER_KW_AT_MARS = _ARRAY_KG_PER_KW_AT_MOON * _MARS_SUN_DISTANCE_AU**2  # about 77
DRY_MASS_SLOPE_KG_PER_KW = (  # about 503
    _MARS_FIT_SLOPE_KG_PER_KW - _ARRAY_KG_PER_KW_AT_MARS + _ARRAY_KG_PER_KW_AT_MOON
)
