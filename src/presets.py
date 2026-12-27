# Central place for hardware presets used by all performance scripts.
#
# Sources and references:
# - NASA DSOC: JPL Press Kit, demonstrated 267 Mbps @ 31M km, 25 Mbps @ 226M km
# - MRO: JPL DESCANSO monograph (Taylor et al. 2006), 35W Ka-band TWTA, 3m HGA
# - DSN 34m: 66% aperture efficiency at Ka-band (ScienceDirect)
# - Tesat LCT135: 1.8-5.6 Gbps @ 45-80k km, 135mm aperture, 1064nm
# - Electra UHF: 390-450 MHz, up to 2 Mbps adaptive rate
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


# --- Proximity (surface-to-orbiter, rover-to-rover) ---
# References:
# - Edwards et al. 2016 Table 3: HGA-to-HGA relay link rates at 19,500 km
# - Iiyama et al. 2025 Table 5: Ka-band link budget parameters (T_sys=470K)
# - Gladden et al. 2021: Commsat throughput study (T_sys=118.6K)
# - Electra UHF: L3Harris, MRO relay ops (390-450 MHz, up to 2 Mbps)
#
# RF link budget cross-validated against all three sources:
#   - Edwards Table 3: X-band 5.6/5.8 Mbps (check), Ka-band 69/70 Mbps (check) @ 19.5k km
#   - Gladden throughput: consistent when accounting for averaging over geometry
#   - Iiyama RGT distance: exceeds >125 Mbps target @ 3.5k km (check)
#
# Common parameters (from Iiyama Table 5 + Edwards calibration):
#   T_sys = 470 K, Eb/N0 = 3 dB, implementation_loss = 10 dB
PROXIMITY_PRESETS = {
    # UHF proximity link (Electra-class)
    # Ref: Edwards 2016 - "16 kbps return link from MSL-like lander" with 10 dBi MGA
    # Note: Electra max rate is 2 Mbps (hardware limit, not link limit)
    "uhf_electra": LinkParams(
        wavelength_m=0.75,  # ~400 MHz UHF
        tx_power_w=10.0,
        tx_effective_aperture_m2=0.045,  # 10 dBi gain at UHF
        rx_effective_aperture_m2=0.10,  # Orbiter UHF antenna
        derating_factor_linear=10.0,
        beams_per_terminal=1,
        noise_temp_K=470.0,
        required_ebn0_db=3.0,
    ),
    # X-band proximity (Edwards Table 3: 30cm/15W -> 1m = 5.8 Mbps @ 19.5k km)
    # Ref: Edwards 2016 - "effectively equivalent to X-band DTE on MER and MSL"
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
    # Ka-band proximity (Edwards Table 3: 30cm/15W -> 1m = 70 Mbps @ 19.5k km)
    # Ref: Edwards 2016 - "12X improvement over X-band"
    "ka_band": LinkParams(
        wavelength_m=0.0094,  # 32 GHz Ka-band
        tx_power_w=15.0,
        tx_effective_aperture_m2=0.0424,  # 30cm @ 60% eff
        rx_effective_aperture_m2=0.471,  # 1m @ 60% eff
        derating_factor_linear=10.0,
        beams_per_terminal=1,
        noise_temp_K=470.0,
        required_ebn0_db=3.0,
    ),
    # Ka-band proximity compact (Iiyama 2025: 40cm/10W <-> 40cm)
    # Ref: Iiyama Figure 6 - >125 Mbps @ 3.5k km (RGT), >50 Mbps @ 20k km (areo)
    # Works well from LEO through areostationary due to symmetric 40cm antennas
    # Performance: 9.5 Gbps @ 500 km, 596 Mbps @ 2k km, 195 Mbps @ 3.5k km, 8 Mbps @ 17k km
    "ka_band_compact": LinkParams(
        wavelength_m=0.0113,  # 26.5 GHz Ka-band (Iiyama)
        tx_power_w=10.0,
        tx_effective_aperture_m2=0.0628,  # 40cm @ 50% eff
        rx_effective_aperture_m2=0.0628,  # 40cm @ 50% eff (symmetric)
        derating_factor_linear=10.0,
        beams_per_terminal=1,
        noise_temp_K=470.0,
        required_ebn0_db=3.0,
    ),
    # X-band proximity compact (40cm/10W <-> 40cm, symmetric)
    # Consistent with ka_band_compact but at X-band frequency
    # Performance: 654 Mbps @ 500 km, 41 Mbps @ 2k km, 13 Mbps @ 3.5k km, 0.6 Mbps @ 17k km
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
    # Scaled for Mars proximity: 4W laser (vs 1W LEO) for 17,000 km distances
    # Clear performance: ~310 Mbps @ 17,000 km; crossover with Ka-band at tau ~0.35
    "optical": LinkParams(
        wavelength_m=1.55e-6,  # 1550 nm C-band (Giggenbach Table 1, Section 5.2)
        tx_power_w=4.0,  # 4W laser (scaled from 1W OSIRISv2 for Mars distance)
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


PNT_PRESETS = {
    "gnss_10m": PntParams(sigma_range_m=10.0, sigma_U_m=1.0, power_w=20.0),
    "gnss_5m": PntParams(sigma_range_m=5.0, sigma_U_m=1.0, power_w=50.0),
    "gnss_2m": PntParams(sigma_range_m=2.0, sigma_U_m=1.0, power_w=75.0),
    "gnss_1m": PntParams(sigma_range_m=1.0, sigma_U_m=1.0, power_w=100.0),
    # Values actually used by all runs before the sigma fix in pnt_performance.py
    # (the old max() started at 10 m, so every preset ran as 10 m / 10 m).
    # Ranging 10 m is conservative vs. Zurria et al. 2025 UERE ~3.4 m.
    "gnss_10m_dem10": PntParams(sigma_range_m=10.0, sigma_U_m=10.0, power_w=75.0),
}

# --- Crosslink (orbiter-to-orbiter) ---
# References:
# - Iiyama et al. 2025 Table 5 & Figure 6: Ka-band ISL with 40cm antennas
# - Tesat LCT135 datasheet: 1.8 Gbps @ 80k km, 135mm aperture, 2.2W, 1064nm, homodyne BPSK
# - Coherent detection sensitivity: ~20-25 photons/bit (back-calculated from Tesat performance)
CROSSLINK_PRESETS = {
    # Ka-band ISL (Iiyama 2025 configuration)
    # Ref: Iiyama Table 5 - 40cm @ 50% eff, 470K system noise, 26.5 GHz
    # Ref: Iiyama Figure 6 - >50 Mbps RGT-RGT (~22k km), >10 Mbps Areo-Areo (~39k km)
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
    ),
    # Optical ISL (Tesat LCT135-class, coherent detection)
    # Ref: Tesat LCT135 datasheet - 135mm aperture, 2.2W, 1064nm, homodyne BPSK
    # Performance: 1.8 Gbps bidirectional @ 80,000 km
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
    ),
}


# --- DTE (orbiter-Earth) ---
# References:
# - MRO: JPL DESCANSO monograph (Taylor et al. 2006), 35W Ka-band, 3m HGA
#        Demonstrated 0.5-6 Mbps depending on Earth-Mars distance
# - DSN 34m: 66% aperture efficiency, T_sys ~40K at Ka-band
# - NASA DSOC: Biswas et al. 2017 (IEEE ICSOS), 4W laser, 22cm aperture
#        Demonstrated 267 Mbps @ 31M km, 25 Mbps @ 140M km
# - SNSPD sensitivity: Chang et al. 2024, ~2 photons/bit at high rates
#
# Note: DTE uses DSN low-noise receivers (T_sys ~40K vs 470K for proximity)
DTE_PRESETS = {
    # Ka-band DTE (MRO-class to DSN 34m)
    # Ref: MRO HGA 3m @ 50% eff, 35W Ka-band TWTA
    # Performance: ~5 Mbps @ 225M km, calibrated with 4.8 dB derating
    "ka_band": LinkParams(
        wavelength_m=0.0094,  # 32 GHz Ka-band
        tx_power_w=35.0,  # MRO Ka-band TWTA
        tx_effective_aperture_m2=3.53,  # 3m @ 50% eff
        rx_effective_aperture_m2=599.0,  # DSN 34m @ 66% eff
        derating_factor_linear=3.0,  # ~5 dB implementation loss
        beams_per_terminal=1,
        noise_temp_K=40.0,  # DSN low-noise Ka-band receiver
        required_ebn0_db=3.0,
    ),
    # Optical DTE (DSOC-class)
    # Ref: Biswas et al. 2017 (IEEE ICSOS) - 4W laser, 22cm aperture, 5.1m Hale Telescope
    # Demonstrated: 267 Mbps @ 31M km, 25 Mbps @ 140M km, 8.3 Mbps @ 240M km
    # Ref: Chang et al. 2024 - SNSPD receiver ~2 photons/bit at high data rates
    # Model predicts ~2x higher than demonstrated due to ground receiver losses
    "optical": LinkParams(
        wavelength_m=1.55e-6,  # 1550 nm (DSOC standard)
        tx_power_w=4.0,  # DSOC flight laser
        tx_effective_aperture_m2=0.023,  # 22cm aperture @ 60% eff (pi*0.11^2*0.6)
        rx_effective_aperture_m2=10.2,  # 5.1m Hale @ 50% eff (pi*2.55^2*0.5)
        derating_factor_linear=1.2,  # ~0.8 dB atmospheric/pointing losses
        beams_per_terminal=1,
        photons_per_bit=2.0,  # SNSPD per Chang et al. 2024 (~1.5-3.4 @ high rates)
    ),
    # Optical DTE scaled for 100 Mbps at conjunction (worst-case 400M km)
    # Same DSOC architecture with increased power to meet threshold at max distance
    # Power scaling chosen over aperture (pointing penalty) or receiver (near quantum limit)
    # 63W achieves ~125 Mbps @ 400M km (25% margin over 100 Mbps threshold)
    "optical_100": LinkParams(
        wavelength_m=1.55e-6,  # 1550 nm (DSOC standard)
        tx_power_w=63.0,  # ~16x DSOC power for 100 Mbps @ conjunction with 25% margin
        tx_effective_aperture_m2=0.023,  # 22cm aperture @ 60% eff (unchanged)
        rx_effective_aperture_m2=10.2,  # 5.1m Hale @ 50% eff (unchanged)
        derating_factor_linear=1.2,  # ~0.8 dB (unchanged)
        beams_per_terminal=1,
        photons_per_bit=2.0,  # SNSPD (unchanged)
    ),
    # Lunar Ka-band DTE (small-sat class, sized for ~384,000 km Earth-Moon range)
    # The deep-space presets above are calibrated to Mars range and give ~Tbps at the
    # Moon, so this is a modest stand-in until terminals are sized from real requirements.
    # Assumptions (placeholder, not from a specific mission):
    #   - 26 GHz, within the LNIS/SFCG lunar Ka return band (~25.5-27 GHz)
    #   - 0.5 m spacecraft dish @ 55% eff, 5 W RF
    #   - 18 m ground station @ 60% eff (commercial/NSN-class rather than DSN 34 m)
    #   - T_sys 100 K, Eb/N0 3 dB, ~5 dB implementation loss (same derating as ka_band)
    # Performance: ~455 Mbps @ 406,000 km (apogee), higher at perigee. Uncapped: no
    # modem/rate ceiling is modelled (see prelim_recs.md §4 item 5).
    "ka_lunar_dte": LinkParams(
        wavelength_m=0.01153,  # 26 GHz (c / 26e9)
        tx_power_w=5.0,  # small-sat Ka SSPA
        tx_effective_aperture_m2=0.108,  # 0.5 m @ 55% eff (pi*0.25^2*0.55)
        rx_effective_aperture_m2=152.7,  # 18 m @ 60% eff (pi*9^2*0.6)
        derating_factor_linear=3.0,  # ~5 dB implementation loss
        beams_per_terminal=1,
        noise_temp_K=100.0,  # ground Ka receiver incl. atmosphere (clear sky)
        required_ebn0_db=3.0,
    ),
}


# --- Mars Atmospheric Dust Conditions ---
# Based on Mars Science Laboratory (MSL) optical depth measurements (Lemmon et al. 2019)
# Each bin represents a percentile of observed atmospheric conditions at Gale Crater


@dataclass
class DustCondition:
    """Mars atmospheric dust properties at a given percentile.

    Attributes:
        label: Percentile label (e.g., "P50" for median)
        tau_670: Optical depth at 670 nm (zenith column)
        r_eff_um: Effective radius (um) for lognormal particle distribution
        r_bar_um: Mean radius (um) = r_eff / exp(2.5 * sigma2_eff)
        sigma2_eff: Effective variance for lognormal distribution
        probability: Base probability of this condition (percentile range width)
    """

    label: str
    tau_670: float
    r_eff_um: float
    r_bar_um: float
    sigma2_eff: float
    probability: float


MARS_DUST_BINS = [
    DustCondition(
        label="P25",
        tau_670=0.475,
        r_eff_um=1.31,
        r_bar_um=0.619,
        sigma2_eff=0.3,
        probability=0.25,  # 0-25th percentile range
    ),
    DustCondition(
        label="P50",
        tau_670=0.714,
        r_eff_um=1.53,
        r_bar_um=0.723,
        sigma2_eff=0.3,
        probability=0.25,  # 25-50th percentile range
    ),
    DustCondition(
        label="P75",
        tau_670=0.935,
        r_eff_um=1.78,
        r_bar_um=0.841,
        sigma2_eff=0.3,
        probability=0.25,  # 50-75th percentile range
    ),
    DustCondition(
        label="P90",
        tau_670=1.486,
        r_eff_um=2.06,
        r_bar_um=0.973,
        sigma2_eff=0.3,
        probability=0.15,  # 75-90th percentile range
    ),
    DustCondition(
        label="P95",
        tau_670=4.516,
        r_eff_um=3.22,
        r_bar_um=1.521,
        sigma2_eff=0.3,
        probability=0.05,  # 90-95th percentile range (storm_multiplier applies)
    ),
    DustCondition(
        label="P99",
        tau_670=6.309,
        r_eff_um=4.93,
        r_bar_um=2.329,
        sigma2_eff=0.3,
        probability=0.04,  # 95-99th percentile range (storm_multiplier applies)
    ),
    DustCondition(
        label="P99.7",
        tau_670=6.745,
        r_eff_um=6.04,
        r_bar_um=2.853,
        sigma2_eff=0.3,
        probability=0.003,  # 99-99.7th percentile range (storm_multiplier applies)
    ),
]
# Total probability: 1.000
# storm_multiplier (from YAML) applies to P95, P99, P99.7, then probabilities are renormalized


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
# Linear regression from total spacecraft power to dry mass.
# Derived from Mars orbiters: ESCAPADE, EMM/Hope, TGO, MRO.
# Includes Mars-specific solar array sizing (no separate correction needed).
#
# dry_mass_kg = DRY_MASS_INTERCEPT_KG + DRY_MASS_SLOPE_KG_PER_KW * total_power_kW
#
# R^2 = 0.963
DRY_MASS_INTERCEPT_KG = 128.0
DRY_MASS_SLOPE_KG_PER_KW = 547.0
