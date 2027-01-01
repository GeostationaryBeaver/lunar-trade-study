import math
from dataclasses import replace
from typing import Optional

# throughput.py
from constants import C, BOLTZMANN_CONSTANT, PLANCK_CONSTANT
from presets import LinkParams


# Two terminals can only talk if their wavelengths agree within this fraction.
BAND_TOLERANCE = 0.05


def combine_link_params(tx: LinkParams, rx: LinkParams) -> Optional[LinkParams]:
    """
    Link budget for one direction of a link between two different terminals.

    Returns None if the terminals are incompatible: one RF and one optical, or
    wavelengths that differ by more than BAND_TOLERANCE.

    Which end each term comes from:
        - transmitter: power, transmit aperture, wavelength, derating
        - receiver: receive aperture, noise temperature and required Eb/N0 (RF),
          photons per bit (optical)
        - both: max_rate_bps is the lower of the two ends' caps

    Derating is one lumped loss for the whole link, so taking both ends' values
    would count it twice. For identical terminals the result equals the input.
    """
    if (tx.photons_per_bit is None) != (rx.photons_per_bit is None):
        return None
    longest = max(tx.wavelength_m, rx.wavelength_m)
    if abs(tx.wavelength_m - rx.wavelength_m) > BAND_TOLERANCE * longest:
        return None

    caps = [p.max_rate_bps for p in (tx, rx) if p.max_rate_bps is not None]
    return replace(
        tx,
        rx_effective_aperture_m2=rx.rx_effective_aperture_m2,
        noise_temp_K=rx.noise_temp_K,
        required_ebn0_db=rx.required_ebn0_db,
        photons_per_bit=rx.photons_per_bit,
        max_rate_bps=min(caps) if caps else None,
    )


def _apply_rate_cap(data_rate_bps: float, p: LinkParams) -> float:
    """Limit a link-budget rate to the terminal's max_rate_bps, if it has one."""
    if p.max_rate_bps is None:
        return data_rate_bps
    return min(data_rate_bps, p.max_rate_bps)


def estimate_data_rate(
    distance_m: float, p: LinkParams, additional_losses_db: float = 0.0
) -> dict:
    """
    Estimate data rate for RF or optical links (auto-selects model).

    Automatically chooses between RF (thermal noise) and optical (photon-counting)
    models based on which parameters are set in LinkParams:
        - If photons_per_bit is set -> optical model
        - If noise_temp_K and required_ebn0_db are set -> RF model

    Both models limit the result to p.max_rate_bps when it is set.

    Args:
        distance_m: Link distance in meters
        p: LinkParams with hardware specifications
        additional_losses_db: Additional losses in dB (e.g., atmospheric)

    Returns:
        dict with data_rate_bps and other link budget details
    """
    if p.photons_per_bit is not None:
        return estimate_data_rate_optical(distance_m, p, additional_losses_db)
    elif p.noise_temp_K is not None and p.required_ebn0_db is not None:
        return estimate_data_rate_fspl(distance_m, p, additional_losses_db)
    else:
        raise ValueError(
            "LinkParams must have either photons_per_bit (optical) or "
            "noise_temp_K + required_ebn0_db (RF) set"
        )


def estimate_data_rate_optical(
    distance_m: float, p: LinkParams, additional_losses_db: float = 0.0
) -> dict:
    """
    Estimate data rate for optical links using photon-counting model.

    Based on Giggenbach et al. (2023) and NASA optical link formulations.
    Uses receiver sensitivity in photons/bit rather than thermal noise.

    Physics:
        - Photon energy: E_photon = hc/wavelength
        - Required Rx power: P_rx = (photons/bit) * data_rate * E_photon
        - Data rate = P_rx_available / (photons/bit * E_photon)

    Args:
        distance_m: Link distance in meters
        p: LinkParams with hardware specifications (must have photons_per_bit set)
        additional_losses_db: Additional losses in dB (e.g., atmospheric)

    Returns:
        dict with data_rate_bps, data_rate_kBps, pr_dbw, tx_g_db, rx_g_db, fspl_db,
             photon_energy_j, rx_photons_per_sec

    References:
        - Giggenbach et al. 2023: ~250 photons/bit for optimized APD at 1550nm
        - Edwards et al. 2016: 100s-1000s photons/bit for Mars surface-to-orbiter
          links with a simpler APD
        - DSOC: ~1-10 photons/bit with SNSPD detectors
    """
    if p.photons_per_bit is None:
        raise ValueError("photons_per_bit must be set for optical link calculation")

    # Antenna gains from effective aperture: G = 4*pi*Ae / wavelength^2
    tx_g_db = 10 * math.log10(
        p.tx_effective_aperture_m2 * 4 * math.pi / (p.wavelength_m**2)
    )
    rx_g_db = 10 * math.log10(
        p.rx_effective_aperture_m2 * 4 * math.pi / (p.wavelength_m**2)
    )

    # Free-space path loss with derating factor (linear) and additional losses (dB)
    fspl_linear = (
        4 * math.pi * distance_m / p.wavelength_m
    ) ** 2 * p.derating_factor_linear
    fspl_db = -10 * math.log10(fspl_linear) - additional_losses_db

    # Received power in dBW and Watts
    tx_dbw = 10 * math.log10(p.tx_power_w)
    pr_dbw = tx_dbw + tx_g_db + rx_g_db + fspl_db
    pr_w = 10 ** (pr_dbw / 10)

    # Photon energy: E = hc/wavelength
    photon_energy_j = PLANCK_CONSTANT * C / p.wavelength_m

    # Received photon rate
    rx_photons_per_sec = pr_w / photon_energy_j

    # Data rate from photon budget: R = photons_received / photons_per_bit
    data_rate_bps = _apply_rate_cap(rx_photons_per_sec / p.photons_per_bit, p)

    return {
        "data_rate_bps": data_rate_bps,
        "data_rate_kBps": data_rate_bps / 8 / 1_000,
        "pr_dbw": pr_dbw,
        "tx_g_db": tx_g_db,
        "rx_g_db": rx_g_db,
        "fspl_db": fspl_db,
        "photon_energy_j": photon_energy_j,
        "rx_photons_per_sec": rx_photons_per_sec,
    }


def estimate_data_rate_fspl(
    distance_m: float, p: LinkParams, additional_losses_db: float = 0.0
) -> dict:
    """
    Estimate data rate using free-space path loss model.

    Automatically selects between RF (Shannon/thermal) and optical (photon-counting)
    models based on whether photons_per_bit is set in LinkParams.

    Args:
        distance_m: Link distance in meters
        p: LinkParams with hardware specifications
        additional_losses_db: Additional losses in dB (e.g., atmospheric, scenario-specific)

    Returns:
        dict with data_rate_bps, data_rate_kBps, pr_dbw, tx_g_db, rx_g_db, fspl_db
        (optical links also include photon_energy_j, rx_photons_per_sec)
    """
    # Auto-select optical model if photons_per_bit is specified
    if p.photons_per_bit is not None:
        return estimate_data_rate_optical(distance_m, p, additional_losses_db)

    # RF model using Shannon capacity with thermal noise
    # Validate RF parameters are set
    if p.noise_temp_K is None or p.required_ebn0_db is None:
        raise ValueError(
            "RF link requires noise_temp_K and required_ebn0_db to be set. "
            "For optical links, set photons_per_bit instead."
        )

    # Antenna gains from effective aperture: G = 4*pi*Ae / wavelength^2
    tx_g_db = 10 * math.log10(
        p.tx_effective_aperture_m2 * 4 * math.pi / (p.wavelength_m**2)
    )
    rx_g_db = 10 * math.log10(
        p.rx_effective_aperture_m2 * 4 * math.pi / (p.wavelength_m**2)
    )

    # Free-space path loss with derating factor (linear) and additional losses (dB)
    fspl_linear = (
        4 * math.pi * distance_m / p.wavelength_m
    ) ** 2 * p.derating_factor_linear
    fspl_db = -10 * math.log10(fspl_linear) - additional_losses_db

    tx_dbw = 10 * math.log10(p.tx_power_w)
    pr_dbw = tx_dbw + tx_g_db + rx_g_db + fspl_db

    n0_w_per_hz = p.noise_temp_K * BOLTZMANN_CONSTANT
    n0_dbw_per_hz = 10 * math.log10(n0_w_per_hz)

    data_rate_db_hz = pr_dbw - p.required_ebn0_db - n0_dbw_per_hz
    data_rate_bps = _apply_rate_cap(10 ** (data_rate_db_hz / 10), p)
    return {
        "data_rate_bps": data_rate_bps,
        "data_rate_kBps": data_rate_bps / 8 / 1_000,
        "pr_dbw": pr_dbw,
        "tx_g_db": tx_g_db,
        "rx_g_db": rx_g_db,
        "fspl_db": fspl_db,
    }
