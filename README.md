# digiFilmLab

Physical optical enlarger and high-grade photographic paper subsurface scattering simulator with a GTK3 GUI.

## Optical Physics Model
- **Wavelength-dependent Airy disk diffraction**: Exact `J1` Bessel function PSF at Fraunhofer `C (656.3 nm)`, `d (587.6 nm)`, and `F (486.1 nm)` wavelengths for Modern APO (diffraction-limited) or Classic 1970s Double-Gauss enlarger lenses (`35mm` / `6x4.5` / `6x7` to `5R`–`20R`).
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
