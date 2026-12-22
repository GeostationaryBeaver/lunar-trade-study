import math

# throughput.py
from constants import C, BOLTZMANN_CONSTANT, PLANCK_CONSTANT
from presets import LinkParams


def estimate_data_rate(
    distance_m: float, p: LinkParams, additional_losses_db: float = 0.0
) -> dict:
    """
    Estimate data rate for RF or optical links (auto-selects model).

    Automatically chooses between RF (thermal noise) and optical (photon-counting)
    models based on which parameters are set in LinkParams:
        - If photons_per_bit is set -> optical model
        - If noise_temp_K and required_ebn0_db are set -> RF model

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
        - Edwards et al. 2016: 100s-1000s photons/bit for Mars proximity (simpler APD)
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
    data_rate_bps = rx_photons_per_sec / p.photons_per_bit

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
    data_rate_bps = 10 ** (data_rate_db_hz / 10)
    return {
        "data_rate_bps": data_rate_bps,
        "data_rate_kBps": data_rate_bps / 8 / 1_000,
        "pr_dbw": pr_dbw,
        "tx_g_db": tx_g_db,
        "rx_g_db": rx_g_db,
        "fspl_db": fspl_db,
    }


def atmospheric_losses_rf_db(
    elev_deg: float,
    wavelength_m: float,
    optical_depth: float,
    particle_size_microns: float,
) -> float:
    """
    Estimate atmospheric losses for RF links through Mars dust.

    Based on Dou et al. 2024 Eq. 7 using Rayleigh scattering with
    Mars dust simulant dielectric constants.

    Args:
        elev_deg: Elevation angle in degrees
        wavelength_m: Wavelength in meters
        optical_depth: Optical depth at 670 nm (zenith column)
        particle_size_microns: Mean particle radius in microns (typical 2-10 um)

    Returns:
        float: Atmospheric losses in dB

    References:
        Dou et al. 2024, "Attenuation of electromagnetic wave propagation
        in Martian dust storms", Applied Physics B, 130:73
        - Dielectric constants from Mars simulant JMSS-1 (Table 1)
        - Eq. 7: A = 163.6 * (tau*r/lambda) * eps_imag / [(eps_real+2)^2 + eps_imag^2]
    """
    # Dou et al. 2024 Table 1: Mars dust simulant dielectric constants
    # Format: frequency_ghz: (Re(eps_r), Im(eps_r))
    MARS_DUST_DIELECTRIC = {
        0.4: (3.1, 0.18),  # UHF (400 MHz)
        2.4: (4.56, 0.1),  # S-band
        8.4: (5.9, 0.07),  # X-band
        32.0: (4.0, 1.33),  # Ka-band
    }

    # Convert wavelength to frequency
    c = 299792458.0  # m/s
    freq_ghz = c / wavelength_m / 1e9

    # Find nearest dielectric constant
    freqs = sorted(MARS_DUST_DIELECTRIC.keys())
    closest_freq = min(freqs, key=lambda f: abs(f - freq_ghz))
    eps_real, eps_imag = MARS_DUST_DIELECTRIC[closest_freq]

    # Convert wavelength to microns
    wavelength_um = wavelength_m * 1e6

    # Dou et al. Eq. 7 (zenith attenuation)
    numerator = eps_imag
    denominator = (eps_real + 2) ** 2 + eps_imag**2
    zenith_atten_db = (
        163.6
        * (optical_depth * particle_size_microns / wavelength_um)
        * (numerator / denominator)
    )

    # Slant path correction
    elev_rad = math.radians(max(elev_deg, 1.0))
    slant_atten_db = zenith_atten_db / math.sin(elev_rad)

    return slant_atten_db


def atmospheric_losses_optical_db(elev_deg: float, optical_depth: float) -> float:
    """
    Estimate atmospheric losses for optical links through Mars dust.

    Uses Beer-Lambert law with slant path correction.
    Based on JPL formulation: I = I_0 * e^(-tau/sin(theta))

    Args:
        elev_deg: Elevation angle in degrees (0 = horizon, 90 = zenith)
        optical_depth: Columnar optical depth at zenith (tau)
                       0.0 = clear, 0.5 = typical, 5.0+ = global storm

    Returns:
        Atmospheric losses in dB

    Note:
        For optical wavelengths (~1 um) comparable to particle size,
        attenuation is significant (several dB even in clear conditions).
    """
    elev_rad = math.radians(max(elev_deg, 1.0))
    tau_slant = optical_depth / math.sin(elev_rad)

    # Beer-Lambert law: I/I_0 = e^(-tau_slant)
    # Convert to dB: -10*log10(e^(-tau)) = 10*tau*log10(e) = 4.343*tau
    attenuation_db = 4.343 * tau_slant

    return attenuation_db
