import math

BOLTZMANN_CONSTANT = 1.380649e-23  # Boltzmann constant (J/K)
PLANCK_CONSTANT = 6.62607015e-34  # Planck constant (J·s)
C = 299792458  # speed of light (m/s)

# Central body: the Moon (point mass, spherical occluder).
# Radius matches poliastro.bodies.Moon.R and SPICE pck00011 so the orbit radius
# and the occultation sphere agree.
MOON_RADIUS_KM = 1737.4  # mean radius (km)

# One lunar sidereal day (27.321661 d). This is the user-facing time unit for
# `duration_lunar_days` / `steps_lunar_days` in the YAML configs.
LUNAR_DAY_SECONDS = 2_360_591.5
MOON_ROT_RATE_RAD_S = 2.0 * math.pi / LUNAR_DAY_SECONDS  # synchronous rotation rate
