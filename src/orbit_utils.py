from poliastro.bodies import Mars
from poliastro.twobody import Orbit
from astropy import units as u

"""
This is a helper file used to create the orbit of the satellite in 
Keplerian elements given the orbital parameters. 
It is used in roi_coverage.py files.

"""

def create_orbit(params):
    a = (Mars.R + params["altitude_km"] * u.km).to(u.km)
    ecc = params["eccentricity"] * u.one
    inc = params["inclination_deg"] * u.deg
    raan = params["raan_deg"] * u.deg
    argp = params["arg_perigee_deg"] * u.deg
    nu = params["true_anomaly_deg"] * u.deg

    return Orbit.from_classical(Mars, a, ecc, inc, raan, argp, nu)