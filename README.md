# digiFilmLab

Physical optical enlarger and high-grade photographic paper subsurface scattering simulator with a GTK3 GUI.

## Optical Physics Model
- **Enlarger Lens Prescriptions (3D Snell's Law Ray-Tracing + Airy Diffraction)**:
  - **Modern APO 50mm f/2.8**: Diffraction-limited (`J1` Bessel Airy disk at Fraunhofer `C/d/F` wavelengths).
  - **Zenitar-M 50mm f/1.7 (Ultron 6-element 5-group)**: Asymmetric modified Ultron with air-spaced front meniscus and lanthanum/heavy-flint dispersion (crisp center, graceful off-axis roll-off).
  - **Volna-9 50mm f/2.8 Macro (6-element 5-group)**: Flat-field Soviet lanthanum macro prescription with uniform edge-to-edge MTF.
  - **Tessar / Industar-50U 50mm f/3.5 (4-element 3-group)**: 6 air-glass surfaces for punchy central contrast with classic off-axis astigmatism.
  - **Classic 1970s Double-Gauss 50mm (6-element 4-group)**: Symmetric Rodagon/El-Nikkor enlarger topology.
- **Multi-layer emulsion & paper subsurface scattering**: Kubelka-Munk lateral light transport in Linear Light space (`R > G > B` penetration depth in BaSO4 baryta / TiO2 paper bases) modeling optical dot gain while preserving fine edge detail.
- **Chroma-only scanner neutralization**: Neutralizes minilab scanner RGB chroma grain without blurring luminance detail.
- **Reflective print density (`D-max`)**: Smooth neutral paper highlight shoulder and reflective optical density floor.

## Build & Run

Dependencies (Debian/Ubuntu):
```bash
sudo apt install g++ libjpeg-dev python3-gi gir1.2-gtk-3.0
```

Build and launch:
```bash
make
./digiFilmLab
```
