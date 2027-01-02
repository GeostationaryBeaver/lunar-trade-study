# Reference

[Task index](../TODOS.md) · [Decisions](decisions.md)

## Lunar values

Verify these before citing them.

| Quantity | Value | Note |
|---|---|---|
| μ_Moon | 4902.800 km³/s² | DE440 |
| Mean radius | 1737.4 km | IAU |
| Sidereal rotation / orbit | 27.3217 d | Synchronous rotation |
| Synodic month | 29.53 d | Lighting cycle |
| Earth–Moon distance | ≈ 356,500–406,700 km | Nearly constant compared with Mars–Earth |
| Moon Hill radius | ≈ 61,500 km | a·(m/3M)^(1/3) with a = 384,400 km |
| "Lunar-stationary" radius | ≈ 88,450 km | Outside the Hill sphere, so not viable |
| Earth–Moon L1 / L2 distance from Moon | ≈ 58,000 / 64,500 km | |
| Gateway NRHO (9:2, southern) | Perilune radius ≈ 3,200–3,400 km (altitude ≈ 1,500–1,700 km); apolune radius ≈ 70,000 km; period ≈ 6.56 d | Apolune over the south pole |
| Lunar libration amplitude | ≈ ±7.9° longitude, ±6.7° latitude | Sets Earth visibility at near-limb sites |
| SPICE kernels to add | `moon_pa_de440_*.bpc`, `moon_de440_*.tf`, Earth high-precision PCK, `earthstns_itrf93` | Current: `naif0012.tls`, `pck00011.tpc`, `de440s.bsp` |
| Optical lunar demos | LLCD 622 Mbps downlink; O2O ≤ 260 Mbps | |

The Moon is tidally locked, so there is no useful stationary orbit around it. Orbits near Earth–Moon L1 and L2 do that job instead: they stay roughly over the near side or far side. Queqiao relays to the far side from an L2 halo orbit. Queqiao-2 does it from an elliptical frozen orbit around the Moon.

## Documents to check

These should supply the requirement values, frequencies and reference designs that the tasks ask for. The NASA ones are linked from NASA's own pages.

- [LunaNet Interoperability Specification (LNIS)](https://www.nasa.gov/directorates/somd/space-communications-navigation-program/lunanet-interoperability-specification/). Version 5 was current in January 2027
- [Lunar Relay Services Requirements Document (SRD)](https://www.nasa.gov/wp-content/uploads/2025/08/lunar-relay-services-requirements-document-srd.pdf)
- [LCRNS Reference Constellation 3.1](https://www.nasa.gov/wp-content/uploads/2025/08/nasa-lunar-communications-relay-and-navigation-systems-lcrns-reference-constellation-3-1.pdf)
- The RASC-AL theme document for the current competition year

## Terms

| Term | Meaning |
|---|---|
| CPNT | Communications, positioning, navigation and timing |
| CR3BP | Circular restricted three-body problem: a simple model of motion under Earth's and the Moon's gravity |
| DRO | Distant retrograde orbit |
| DTE | Direct-to-Earth link |
| DTN | Delay-tolerant networking, which stores data and forwards it later |
| ELFO | Elliptical lunar frozen orbit |
| ISL | Inter-satellite link, also called a crosslink |
| LCRNS | NASA's Lunar Communications Relay and Navigation Systems project |
| LLO | Low lunar orbit |
| LOLA DEM | Lunar terrain heights measured by LRO's laser altimeter |
| LunaNet, LNIS | The planned shared lunar network, and its interoperability specification |
| NRHO | Near-rectilinear halo orbit |
| PNT | Positioning, navigation and timing |
| RASC-AL | Revolutionary Aerospace Systems Concepts - Academic Linkage, NASA's student design competition |
| ROI | Region of interest: the landing site and the area around it |
| SPK | SPICE file that stores a trajectory |
| SRP | Solar radiation pressure |
| UERE | User equivalent range error |
