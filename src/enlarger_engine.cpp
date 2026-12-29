// digiFilmLab - Physical Optical Enlarger & Paper Subsurface Scattering Engine
// C++17 + OpenMP + libjpeg
// Lens Prescriptions (3D Snell's Law Ray-Tracing + Fraunhofer C/d/F Glass Dispersion + Airy Diffraction):
//   0: apo     - Modern Apochromatic 50mm f/2.8 (diffraction-limited, zero geometric aberration)
//   1: ultron  - Zenitar-M 50mm f/1.7 / Modified Ultron (6-element 5-group asymmetric, crisp center + graceful edge roll-off)
//   2: volna9  - Volna-9 50mm f/2.8 Macro (LZOS 6-element 5-group flat-field macro, uniform edge-to-edge MTF)
//   3: tessar  - Tessar / Industar-50U 50mm f/3.5 (4-element 3-group, punchy center contrast + classic edge astigmatism)
//   4: classic - Classic 1970s Double-Gauss 50mm f/2.8 (6-element 4-group symmetric enlarger)
// Plus: Multi-layer color paper emulsion penetration & TiO2/Baryta paper subsurface scattering in Linear Light.

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
#include <algorithm>
#include <jpeglib.h>
#include <omp.h>

static constexpr double PI = 3.14159265358979323846;

enum LensType {
    LENS_APO       = 0,
    LENS_ULTRON    = 1,
    LENS_VOLNA9    = 2,
    LENS_TESSAR    = 3,
    LENS_CLASSIC   = 4,
    LENS_FOCOTAR2  = 5,
    LENS_COMPONON  = 6,
    LENS_FUJINON   = 7,
    LENS_ROKKOR    = 8,
    LENS_VEGA11U   = 9,
    LENS_VEGA5U    = 10,
    LENS_CZJTESSAR = 11,
    LENS_MEOGON    = 12,
};

struct Params {
    std::string input_path;
    std::string output_path;
    double film_width_mm   = 36.0;
    double print_width_mm  = 457.2;
    double f_number        = 5.6;
    int    lens_type       = LENS_APO;
    double paper_scatter   = 0.10;
    double scatter_radius  = 0.55;
    double wavelength_sep  = 1.0;
    double chroma_smooth   = 0.22;
    double print_density   = 0.18;
    double dmax            = 2.28;
    bool   glass_tint      = true;
    // Paper emulsion sensitometry (H-D curve & 3-layer spectral sensitivity of photo paper)
    double paper_gamma     = 1.00;
    double paper_shoulder  = 0.08;
    double paper_toe       = 0.00;
    double paper_rgb[3]    = {1.0, 1.0, 1.0};
    double paper_lpmm      = 72.0;    // Print-plane paper resolution ceiling (lp/mm at MTF 10%)
    // Darkroom ambient physics (temperature, relative humidity, barometric pressure, enlarger head)
    double temp_c          = 20.0;    // Darkroom temperature in Celsius (10..35, standard 20C)
    double humidity_pct    = 50.0;    // Relative humidity % (15..90, affects gelatin/paper swelling)
    double pressure_hpa    = 1013.25; // Atmospheric pressure hPa (affects air refractive index n_air)
    int    head_type       = 0;       // 0 = Diffuser (color darkroom std), 1 = Condenser (Callier effect)
    // Advanced manual darkroom exposure (reference: f/5.6 @ 10.0s)
    bool   manual_exposure = false;   // false = auto-compensate time for f-stop (0 EV)
    double exposure_sec    = 10.0;    // Enlarger timer duration in seconds (0.5 .. 180.0)
    bool   reciprocity     = true;    // Schwarzschild reciprocity law failure at long exposures
    // Enlarger Color Head RGB CC Filter (-30 .. +30 CC optical density units, 0 = neutral)
    double filter_cc[3]    = {0.0, 0.0, 0.0};
    // Optional JSON lens-profile overrides (< 0 means use built-in lens defaults)
    double lpmm_center     = -1.0;
    double lpmm_mid        = -1.0;
    double lpmm_edge       = -1.0;
    double glare_override  = -1.0;
    bool   coat_override   = false;
    double coat_rgb[3]     = {1.0, 1.0, 1.0};
    int    preview_max_w   = 0;
    int    jpeg_quality    = 96;
};

struct Vec3 {
    double x, y, z;
    Vec3 operator+(const Vec3& o) const { return {x + o.x, y + o.y, z + o.z}; }
    Vec3 operator-(const Vec3& o) const { return {x - o.x, y - o.y, z - o.z}; }
    Vec3 operator*(double s) const { return {x * s, y * s, z * s}; }
    double dot(const Vec3& o) const { return x * o.x + y * o.y + z * o.z; }
    double norm() const { return std::sqrt(x * x + y * y + z * z); }
    Vec3 normalized() const { double n = norm(); return {x / n, y / n, z / n}; }
};

struct Glass {
    double A, B;
    double tau10[3]; // Official internal transmittance per 10mm at C(656nm), d(587nm), F(486nm)
    static Glass from_nd_vd(double nd, double vd, double tR = 1.0, double tG = 1.0, double tB = 1.0) {
        if (vd <= 0.0) return {1.0, 0.0, {1.0, 1.0, 1.0}};
        constexpr double lF = 0.48613, lC = 0.65627, ld = 0.58756;
        double dn = (nd - 1.0) / vd;
        double inv_diff = (1.0 / (lF * lF)) - (1.0 / (lC * lC));
        double B = dn / inv_diff;
        double A = nd - B / (ld * ld);
        return {A, B, {tR, tG, tB}};
    }
    double n(double lambda_um) const { return A + B / (lambda_um * lambda_um); }
};

struct Surface {
    double R;
    double thickness;
    double semi_ap;
    Glass glass;
    bool is_stop;
};

// Build optical glass surface prescription for each classical lens family (f ~ 50mm)
// Internal transmittance values (tau_10 at 656/587/486nm) from official SCHOTT & LZOS glass catalogs
static std::vector<Surface> build_lens_prescription(int lens_type, double f_number,
                                                    double& geo_scale, double& glare_coeff,
                                                    double coat_rgb[3], double n_air = 1.000277) {
    Glass AIR  = {n_air, 0.0, {1.000, 1.000, 1.000}}; // Physical Ciddor/Edlen darkroom air refractive index
    Glass SK16 = Glass::from_nd_vd(1.62041, 60.32, 0.997, 0.994, 0.992); // SCHOTT N-SK16
    Glass STK3 = Glass::from_nd_vd(1.65940, 57.20, 0.998, 0.994, 0.988); // LZOS STK3 / N-LaK9
    Glass STK9 = Glass::from_nd_vd(1.74240, 50.30, 0.997, 0.992, 0.984); // LZOS STK9 heavy lanthanum
    Glass F2   = Glass::from_nd_vd(1.62004, 36.37, 0.999, 0.998, 0.996); // SCHOTT F2
    Glass TF3  = Glass::from_nd_vd(1.71720, 29.51, 0.998, 0.994, 0.978); // LZOS TF3 dense flint
    Glass BK7  = Glass::from_nd_vd(1.51680, 64.17, 0.999, 0.999, 0.998); // SCHOTT N-BK7
    Glass FK51 = Glass::from_nd_vd(1.48656, 84.47, 0.998, 0.997, 0.997); // SCHOTT N-FK51A

    coat_rgb[0] = 1.0; coat_rgb[1] = 1.0; coat_rgb[2] = 1.0;
    double stop_r = (50.0 / (2.0 * f_number)) * 0.86;

    if (lens_type == LENS_ULTRON) {
        // Zenitar-M 50mm f/1.7 (Asymmetric 6-element 5-group Modified Ultron)
        // Separated positive-negative front air-spaced meniscus + cemented rear doublet
        geo_scale = 0.065;
        glare_coeff = 0.0025;
        return {
            {  34.20,  4.80, 15.8, STK3, false }, // E1: Front lanthanum convex
            { 118.00,  0.35, 15.2, AIR,  false },
            {  21.40,  5.20, 13.6, STK3, false }, // E2: Air-spaced positive meniscus
            {  52.50,  1.25, 12.2, AIR,  false }, // Ultron air gap (key spherical correction)
            {  58.00,  1.90, 11.4, TF3,  false }, // E3: Separate negative flint meniscus
            {  13.85,  5.60, 10.2, AIR,  false },
            {   0.00,  5.20, stop_r, AIR, true }, // Iris stop
            { -14.60,  2.10, 10.4, F2,   false }, // E4+E5: Cemented rear doublet
            {  92.00,  5.80, 12.4, STK3, false },
            { -22.50,  0.40, 13.5, AIR,  false },
            {  88.00,  4.40, 14.8, SK16, false }, // E6: Rear positive element
            { -36.50,  0.00, 15.2, AIR,  false },
        };
    }

    if (lens_type == LENS_VOLNA9) {
        // Volna-9 50mm f/2.8 Macro (LZOS 6-element 5-group Flat-Field Planar/Macro)
        // High-index lanthanum glasses for minimal field curvature across entire 35mm frame
        geo_scale = 0.042;
        glare_coeff = 0.0018;
        return {
            {  29.50,  4.40, 14.0, STK9, false }, // E1: Front high-index lanthanum
            {  84.00,  0.30, 13.5, AIR,  false },
            {  18.90,  5.40, 12.2, SK16, false }, // E2+E3: Front cemented doublet
            { -74.00,  1.90, 11.0, F2,   false },
            {  13.40,  5.10,  9.6, AIR,  false },
            {   0.00,  5.10, stop_r, AIR, true }, // 6-blade star iris stop
            { -13.60,  1.90,  9.6, F2,   false }, // E4: Air-spaced rear flint
            {  68.00,  0.90, 10.8, AIR,  false },
            {  76.00,  5.20, 11.8, STK9, false }, // E5: Rear lanthanum positive
            { -20.40,  0.35, 12.6, AIR,  false },
            { -92.00,  4.10, 13.8, SK16, false }, // E6: Rear field flattener
            { -30.60,  0.00, 14.2, AIR,  false },
        };
    }

    if (lens_type == LENS_TESSAR) {
        // Classic Tessar / Industar-50U 50mm f/3.5 (4-element 3-group)
        // Only 6 air-glass surfaces -> crisp central contrast, classic off-axis astigmatism
        geo_scale = 0.088;
        glare_coeff = 0.0010;
        return {
            {  16.28,  3.57, 10.5, SK16, false }, // E1: Front crown
            { -275.0,  2.75, 10.0, AIR,  false },
            { -34.57,  1.45,  8.5, F2,   false }, // E2: Central biconcave flint
            {  15.82,  2.40,  8.2, AIR,  false },
            {   0.00,  2.65, stop_r, AIR, true }, // Iris stop behind central flint
            { -120.0,  1.50,  8.8, BK7,  false }, // E3+E4: Rear cemented Tessar doublet
            {  16.10,  4.10,  9.8, SK16, false },
            { -23.95,  0.00, 10.4, AIR,  false },
        };
    }

    if (lens_type == LENS_FOCOTAR2) {
        // Leitz Focotar-2 50mm f/4.5 (5-element 4-group asymmetric darkroom legend)
        // Flat spectral transmission coating engineered for projection printing
        geo_scale = 0.035;
        glare_coeff = 0.0008;
        coat_rgb[0] = 1.000; coat_rgb[1] = 1.000; coat_rgb[2] = 1.003;
        return {
            {  28.40,  4.10, 12.2, STK9, false },
            {  92.00,  0.40, 11.8, AIR,  false },
            {  18.20,  4.80, 10.6, SK16, false },
            {  44.50,  2.80,  9.4, AIR,  false },
            {   0.00,  3.20, stop_r, AIR, true },
            { -15.40,  1.80,  9.2, F2,   false },
            {  72.00,  5.10, 10.8, STK9, false },
            { -21.20,  0.45, 11.6, AIR,  false },
            {  86.00,  3.80, 12.4, SK16, false },
            { -33.80,  0.00, 12.6, AIR,  false },
        };
    }

    if (lens_type == LENS_COMPONON) {
        // Schneider APO-Componon HM 45mm f/4 (6-element 4-group High-Modulation APO)
        // N-FK51A fluorite/ED low-dispersion glass -> near-zero spectral tint
        geo_scale = 0.025;
        glare_coeff = 0.0006;
        coat_rgb[0] = 1.000; coat_rgb[1] = 1.000; coat_rgb[2] = 1.002;
        return {
            {  27.20,  3.90, 13.0, FK51, false },
            {  88.00,  0.25, 12.6, AIR,  false },
            {  17.80,  5.00, 11.2, STK9, false },
            { -76.00,  1.65, 10.0, F2,   false },
            {  12.10,  4.80,  8.8, AIR,  false },
            {   0.00,  4.80, stop_r, AIR, true },
            { -12.20,  1.65,  8.8, F2,   false },
            {  74.00,  5.00, 10.2, STK9, false },
            { -18.00,  0.25, 11.4, AIR,  false },
            { -86.00,  3.90, 12.6, FK51, false },
            { -27.50,  0.00, 13.0, AIR,  false },
        };
    }

    if (lens_type == LENS_FUJINON) {
        // Fujinon-EX 50mm f/2.8 EBC (6-element 4-group, 11-layer Electron Beam Coating)
        // Clean, crisp cool-neutral EBC transmission
        geo_scale = 0.038;
        glare_coeff = 0.0004;
        coat_rgb[0] = 0.998; coat_rgb[1] = 1.000; coat_rgb[2] = 1.008;
        return {
            {  30.10,  4.15, 14.2, STK3, false },
            {  96.00,  0.28, 13.8, AIR,  false },
            {  19.20,  5.50, 12.0, STK9, false },
            { -82.00,  1.75, 10.8, F2,   false },
            {  12.95,  5.25,  9.4, AIR,  false },
            {   0.00,  5.25, stop_r, AIR, true },
            { -13.05,  1.75,  9.4, F2,   false },
            {  80.00,  5.50, 11.0, STK9, false },
            { -19.40,  0.28, 12.2, AIR,  false },
            { -94.00,  4.15, 13.8, STK3, false },
            { -30.40,  0.00, 14.2, AIR,  false },
        };
    }

    if (lens_type == LENS_ROKKOR) {
        // Minolta C.E. Rokkor-X 50mm f/2.8 (6-element 4-group Achromatic Coating)
        // Gentle warm-neutral Rokkor lanthanum rendition
        geo_scale = 0.040;
        glare_coeff = 0.0011;
        coat_rgb[0] = 1.006; coat_rgb[1] = 1.000; coat_rgb[2] = 0.990;
        return {
            {  30.40,  4.25, 14.2, SK16, false },
            {  97.00,  0.30, 13.8, AIR,  false },
            {  19.40,  5.55, 12.1, STK3, false },
            { -84.00,  1.80, 10.9, F2,   false },
            {  13.05,  5.35,  9.5, AIR,  false },
            {   0.00,  5.35, stop_r, AIR, true },
            { -13.15,  1.80,  9.5, F2,   false },
            {  81.00,  5.55, 11.1, STK3, false },
            { -19.60,  0.30, 12.3, AIR,  false },
            { -94.50,  4.25, 13.8, SK16, false },
            { -30.80,  0.00, 14.2, AIR,  false },
        };
    }

    if (lens_type == LENS_VEGA11U) {
        // Soviet Vega-11U 50mm f/2.8 (KMZ/LZOS 5-element 4-group Xenotar-type enlarger)
        // Official GOST: 50 / 32 lp/mm center/edge
        geo_scale = 0.042;
        glare_coeff = 0.0010;
        coat_rgb[0] = 1.002; coat_rgb[1] = 1.000; coat_rgb[2] = 0.996;
        return {
            {  26.80,  4.10, 12.6, STK3, false }, // E1: Front lanthanum crown
            {  88.00,  0.35, 12.2, AIR,  false },
            {  17.90,  4.90, 11.0, SK16, false }, // E2: Positive meniscus
            {  46.00,  2.90,  9.8, AIR,  false },
            {   0.00,  3.10, stop_r, AIR, true }, // Iris stop
            { -15.10,  1.85,  9.5, F2,   false }, // E3+E4: Cemented rear doublet
            {  74.00,  5.00, 11.0, STK3, false },
            { -20.80,  0.40, 11.8, AIR,  false },
            {  84.00,  3.80, 12.5, SK16, false }, // E5: Rear positive crown
            { -32.40,  0.00, 12.8, AIR,  false },
        };
    }

    if (lens_type == LENS_VEGA5U) {
        // Soviet Vega-5U 105mm f/4 (LZOS 5-element 4-group medium-format enlarger)
        // High edge-to-edge uniformity across 35mm/6x6 frames (GOST 45/35 lp/mm)
        geo_scale = 0.036;
        glare_coeff = 0.0009;
        coat_rgb[0] = 1.001; coat_rgb[1] = 1.000; coat_rgb[2] = 0.997;
        return {
            {  28.20,  3.90, 13.0, STK3, false },
            {  94.00,  0.35, 12.6, AIR,  false },
            {  18.80,  4.70, 11.4, SK16, false },
            {  49.00,  2.80, 10.2, AIR,  false },
            {   0.00,  3.00, stop_r, AIR, true },
            { -15.80,  1.80,  9.8, F2,   false },
            {  78.00,  4.90, 11.2, STK3, false },
            { -21.60,  0.40, 12.0, AIR,  false },
            {  89.00,  3.70, 12.8, SK16, false },
            { -34.00,  0.00, 13.0, AIR,  false },
        };
    }

    if (lens_type == LENS_CZJTESSAR) {
        // East German Carl Zeiss Jena Tessar 50mm f/3.5 T (4-element 3-group, T-coating)
        // Precision Jena glass & T-coating -> punchy tonal micro-contrast
        geo_scale = 0.068;
        glare_coeff = 0.0008;
        coat_rgb[0] = 1.002; coat_rgb[1] = 1.000; coat_rgb[2] = 0.998;
        return {
            {  16.28,  3.57, 10.5, SK16, false },
            { -275.0,  2.75, 10.0, AIR,  false },
            { -34.57,  1.45,  8.5, F2,   false },
            {  15.82,  2.40,  8.2, AIR,  false },
            {   0.00,  2.65, stop_r, AIR, true },
            { -120.0,  1.50,  8.8, BK7,  false },
            {  16.10,  4.10,  9.8, SK16, false },
            { -23.95,  0.00, 10.4, AIR,  false },
        };
    }

    if (lens_type == LENS_MEOGON) {
        // Czechoslovak Meopta Meogon-S 50mm f/2.8 (6-element 4-group pro enlarger)
        // Eastern Bloc flagship rival to Rodagon/Componon: high flatness & clean MC color
        geo_scale = 0.036;
        glare_coeff = 0.0007;
        coat_rgb[0] = 1.000; coat_rgb[1] = 1.000; coat_rgb[2] = 1.003;
        return {
            {  30.20,  4.20, 14.2, SK16, false },
            {  96.50,  0.28, 13.8, AIR,  false },
            {  19.30,  5.50, 12.1, STK3, false },
            { -83.00,  1.75, 10.9, F2,   false },
            {  13.00,  5.30,  9.4, AIR,  false },
            {   0.00,  5.30, stop_r, AIR, true },
            { -13.10,  1.75,  9.4, F2,   false },
            {  80.50,  5.50, 11.0, STK3, false },
            { -19.50,  0.28, 12.2, AIR,  false },
            { -94.00,  4.20, 13.8, SK16, false },
            { -30.60,  0.00, 14.2, AIR,  false },
        };
    }

    // LENS_CLASSIC: Symmetric 1970s 6-element 4-group Double-Gauss enlarger (Rodagon/El-Nikkor)
    geo_scale = 0.055;
    glare_coeff = 0.0020;
    return {
        {  30.80,  4.20, 14.5, SK16, false },
        {  98.50,  0.30, 14.0, AIR,  false },
        {  19.60,  5.60, 12.2, STK3, false },
        { -85.00,  1.80, 11.0, F2,   false },
        {  13.15,  5.40,  9.5, AIR,  false },
        {   0.00,  5.40, stop_r, AIR, true },
        { -13.25,  1.80,  9.5, F2,   false },
        {  82.00,  5.60, 11.2, STK3, false },
        { -19.80,  0.30, 12.4, AIR,  false },
        { -95.00,  4.20, 14.0, SK16, false },
        { -31.20,  0.00, 14.5, AIR,  false },
    };
}

static bool trace_ray(const std::vector<Surface>& lens, double lambda_um,
                      Vec3 pos, Vec3 dir, double z_image, double& out_x, double& out_y) {
    double z_surf = 0.0;
    double n_curr = 1.0;

    for (size_t i = 0; i < lens.size(); ++i) {
        const auto& s = lens[i];
        double t_hit = 0.0;
        if (std::abs(s.R) < 1e-6) {
            if (std::abs(dir.z) < 1e-12) return false;
            t_hit = (z_surf - pos.z) / dir.z;
            if (t_hit < 0.0) return false;
            pos = pos + dir * t_hit;
            if (pos.x * pos.x + pos.y * pos.y > s.semi_ap * s.semi_ap) return false;
        } else {
            double zc = z_surf + s.R;
            Vec3 oc{pos.x, pos.y, pos.z - zc};
            double b = oc.dot(dir);
            double c = oc.dot(oc) - s.R * s.R;
            double disc = b * b - c;
            if (disc < 0.0) return false;
            double sd = std::sqrt(disc);
            double t1 = -b - sd, t2 = -b + sd;
            double z1 = pos.z + dir.z * t1, z2 = pos.z + dir.z * t2;
            bool ok1 = (t1 > -1e-4) && ((s.R > 0) ? (z1 < zc) : (z1 > zc));
            bool ok2 = (t2 > -1e-4) && ((s.R > 0) ? (z2 < zc) : (z2 > zc));
            if (ok1 && ok2) t_hit = std::min(t1, t2);
            else if (ok1) t_hit = t1;
            else if (ok2) t_hit = t2;
            else return false;

            pos = pos + dir * t_hit;
            if (pos.x * pos.x + pos.y * pos.y > s.semi_ap * s.semi_ap) return false;

            Vec3 normal = Vec3{pos.x, pos.y, pos.z - zc}.normalized();
            if (normal.dot(dir) > 0.0) normal = normal * -1.0;

            double n_next = s.glass.n(lambda_um);
            double eta = n_curr / n_next;
            double cosi = -normal.dot(dir);
            double k = 1.0 - eta * eta * (1.0 - cosi * cosi);
            if (k < 0.0) return false;
            dir = (dir * eta + normal * (eta * cosi - std::sqrt(k))).normalized();
            n_curr = n_next;
        }
        z_surf += s.thickness;
    }

    if (std::abs(dir.z) < 1e-12) return false;
    double t_img = (z_image - pos.z) / dir.z;
    if (t_img < 0.0) return false;
    Vec3 hit = pos + dir * t_img;
    out_x = hit.x;
    out_y = hit.y;
    return true;
}

static void calibrate_conjugates(const std::vector<Surface>& lens, double M,
                                 double& z_obj, double& z_img, double& true_M, double& z_stop) {
    constexpr double ld = 0.58756;
    z_stop = 0.0;
    double lens_len = 0.0;
    for (const auto& s : lens) {
        if (s.is_stop) z_stop = lens_len;
        lens_len += s.thickness;
    }

    double h = 0.2;
    Vec3 pos{h, 0.0, -25.0};
    Vec3 dir{0.0, 0.0, 1.0};
    double x1 = 0, y1 = 0, x2 = 0, y2 = 0;
    bool ok1 = trace_ray(lens, ld, pos, dir, 120.0, x1, y1);
    bool ok2 = trace_ray(lens, ld, pos, dir, 220.0, x2, y2);
    double efl = 50.0, z_H2 = lens_len * 0.5;
    if (ok1 && ok2 && std::abs(x2 - x1) > 1e-6) {
        double slope = (x2 - x1) / 100.0;
        double z_f2 = 120.0 - x1 / slope;
        efl = std::clamp(-h / slope, 25.0, 90.0);
        z_H2 = z_f2 - efl;
    }
    double z_H1 = lens_len - z_H2;
    z_obj = z_H1 - efl * (1.0 + 1.0 / M);
    z_img = z_H2 + efl * (1.0 + M);

    double best_z = z_img, best_rms = 1e30;
    for (int step = 0; step < 3; ++step) {
        double span = (step == 0) ? 40.0 : (step == 1 ? 4.0 : 0.4);
        double lo = best_z - span, hi = best_z + span;
        for (int k = 0; k <= 40; ++k) {
            double zt = lo + (hi - lo) * k / 40.0;
            double sum2 = 0.0;
            int cnt = 0;
            for (int r = 1; r <= 6; ++r) {
                double py = r * 0.7;
                Vec3 p0{0.0, 0.0, z_obj};
                Vec3 d0 = Vec3{0.0, py, z_stop - z_obj}.normalized();
                double hx, hy;
                if (trace_ray(lens, ld, p0, d0, zt, hx, hy)) {
                    sum2 += hx * hx + hy * hy;
                    cnt++;
                }
            }
            if (cnt > 0 && sum2 / cnt < best_rms) {
                best_rms = sum2 / cnt;
                best_z = zt;
            }
        }
    }
    z_img = best_z;

    double hx = 0, hy = 0;
    Vec3 p1{0.5, 0.0, z_obj};
    Vec3 d1 = Vec3{-0.5, 0.0, z_stop - z_obj}.normalized();
    true_M = trace_ray(lens, ld, p1, d1, z_img, hx, hy) ? std::max(1.0, std::abs(hx) / 0.5) : M;
}

static inline float srgb_to_linear(unsigned char c) {
    float v = c / 255.0f;
    return (v <= 0.04045f) ? (v / 12.92f) : std::pow((v + 0.055f) / 1.055f, 2.4f);
}

static inline unsigned char linear_to_srgb(float v) {
    v = std::clamp(v, 0.0f, 1.0f);
    float s = (v <= 0.0031308f) ? (12.92f * v) : (1.055f * std::pow(v, 1.0f / 2.4f) - 0.055f);
    return (unsigned char)std::clamp(int(std::lround(s * 255.0f)), 0, 255);
}

static void separable_exp_blur(const std::vector<float>& src, std::vector<float>& dst,
                               int W, int H, double sigma_px) {
    if (sigma_px < 0.25) { dst = src; return; }
    int rad = std::clamp(int(std::ceil(sigma_px * 3.0)), 1, 64);
    std::vector<float> k(2 * rad + 1);
    double sum = 0.0;
    for (int i = -rad; i <= rad; ++i) {
        double r = std::abs(i) / sigma_px;
        double w = 0.65 * std::exp(-0.5 * r * r) + 0.35 * std::exp(-1.25 * r);
        k[i + rad] = float(w);
        sum += w;
    }
    for (float& v : k) v = float(v / sum);

    std::vector<float> tmp(size_t(W) * H);
    #pragma omp parallel for schedule(static)
    for (int y = 0; y < H; ++y) {
        const float* row = &src[size_t(y) * W];
        float* out = &tmp[size_t(y) * W];
        for (int x = 0; x < W; ++x) {
            float acc = 0.0f;
            for (int i = -rad; i <= rad; ++i) {
                acc += row[std::clamp(x + i, 0, W - 1)] * k[i + rad];
            }
            out[x] = acc;
        }
    }

    dst.resize(size_t(W) * H);
    #pragma omp parallel for schedule(static)
    for (int y = 0; y < H; ++y) {
        float* out = &dst[size_t(y) * W];
        for (int x = 0; x < W; ++x) {
            float acc = 0.0f;
            for (int i = -rad; i <= rad; ++i) {
                acc += tmp[size_t(std::clamp(y + i, 0, H - 1)) * W + x] * k[i + rad];
            }
            out[x] = acc;
        }
    }
}

// Portable Bessel J1(x) (Abramowitz & Stegun 9.4.4 / 9.4.6, |err| < 4e-8)
// Avoids std::cyl_bessel_j which is absent in Apple Clang / LLVM libc++.
static inline double bessel_j1(double x) {
    double ax = std::fabs(x);
    double res;
    if (ax <= 3.0) {
        double t = ax / 3.0;
        double t2 = t * t;
        res = ax * (0.5 + t2 * (-0.56249985 + t2 * (0.21093573 + t2 * (-0.03954289
              + t2 * (0.00443319 + t2 * (-0.00031761 + t2 * 0.00001109))))));
    } else {
        double t = 3.0 / ax;
        double f1 = 0.79788456 + t * (0.00000156 + t * (0.01659667 + t * (0.00017105
                    + t * (-0.00249511 + t * (0.00113653 - t * 0.00020033)))));
        double th1 = ax - 2.35619449 + t * (0.12499612 + t * (0.00005650 + t * (-0.00637879
                     + t * (0.00074348 + t * (0.00079824 - t * 0.00029166)))));
        res = f1 * std::cos(th1) / std::sqrt(ax);
    }
    return (x < 0.0) ? -res : res;
}

// Build exact 2D PSF for (lens_type, field_mm, lambda_um):
//   - APO: exact J1 Airy disk + short-range emulsion
//   - Ultron / Volna-9 / Tessar / Classic: 3D Snell ray-traced spot diagram convolved with Airy disk + emulsion
static std::vector<float> build_lens_psf(int lens_type, const std::vector<Surface>& lens,
                                         double z_obj, double z_img, double true_M, double z_stop,
                                         double geo_scale, double lambda_um, double f_number,
                                         double field_mm, double px_pitch_film_mm,
                                         double emul_r0_print_um, int rad,
                                         double ov_c, double ov_m, double ov_e) {
    int sz = 2 * rad + 1;
    std::vector<double> acc(sz * sz, 0.0);

    double px_pitch_print_mm = px_pitch_film_mm * true_M;
    double N_eff = f_number * (1.0 + true_M);
    double lambda_mm = lambda_um * 1e-3;
    double emul_px = (emul_r0_print_um * 1e-3) / px_pitch_print_mm;

    if (lens_type == LENS_APO || lens.empty()) {
        constexpr int SUB = 4;
        for (int ky = -rad; ky <= rad; ++ky) {
            for (int kx = -rad; kx <= rad; ++kx) {
                double val = 0.0;
                for (int sy = 0; sy < SUB; ++sy) {
                    for (int sx = 0; sx < SUB; ++sx) {
                        double dx = kx + (sx + 0.5) / SUB - 0.5;
                        double dy = ky + (sy + 0.5) / SUB - 0.5;
                        double r_px = std::sqrt(dx * dx + dy * dy);
                        double r_mm = r_px * px_pitch_print_mm;
                        double x = PI * r_mm / (lambda_mm * N_eff);
                        double airy = (x < 1e-7) ? 1.0 : std::pow(2.0 * bessel_j1(x) / x, 2.0);
                        double emul = 0.025 * std::exp(-r_px / std::max(0.12, emul_px));
                        val += (airy + emul);
                    }
                }
                acc[(ky + rad) * sz + (kx + rad)] = val / (SUB * SUB);
            }
        }
    } else {
        // Ray-trace 21x21 pupil grid through actual glass surfaces
        double chief_x = -field_mm * true_M;
        {
            double hx, hy;
            Vec3 p0{field_mm, 0.0, z_obj};
            Vec3 d0 = Vec3{-field_mm, 0.0, z_stop - z_obj}.normalized();
            if (trace_ray(lens, 0.58756, p0, d0, z_img, hx, hy)) chief_x = hx;
        }

        double max_p = 10.5;
        constexpr int NGRID = 21;
        std::vector<std::pair<double, double>> spots;
        spots.reserve(NGRID * NGRID);
        for (int iy = -NGRID / 2; iy <= NGRID / 2; ++iy) {
            for (int ix = -NGRID / 2; ix <= NGRID / 2; ++ix) {
                double px = (ix / double(NGRID / 2)) * max_p;
                double py = (iy / double(NGRID / 2)) * max_p;
                Vec3 p0{field_mm, 0.0, z_obj};
                Vec3 d0 = Vec3{px - field_mm, py, z_stop - z_obj}.normalized();
                double hx, hy;
                if (trace_ray(lens, lambda_um, p0, d0, z_img, hx, hy)) {
                    double dx_px = (hx - chief_x) / px_pitch_print_mm;
                    double dy_px = hy / px_pitch_print_mm;
                    spots.push_back({dx_px, dy_px});
                }
            }
        }
        if (spots.empty()) spots.push_back({0.0, 0.0});

        // Calibrate ray-traced spot diagram directly to official manufacturer GOST / MTF datasheet curves
        // while preserving exact ray-traced aberration geometry (coma, astigmatism, chromatic shift).
        // Official factory resolution baselines (center / mid / edge in lp/mm, GOST film+lens minimums):
        //   - MC Volna-9 50mm f/2.8 Macro (LZOS GOST):     42 / 36 / 30 lp/mm (71.4% edge retention)
        //   - Zenitar-M 50mm f/1.7 Ultron (KMZ GOST):      43 / 33 / 24 lp/mm (55.8% edge retention)
        //   - Industar-50 / Tessar 50mm f/3.5 (GOST):      43 / 27 / 22 lp/mm (51.2% edge retention)
        //   - Classic 1970s Rodagon/El-Nikkor 50mm f/2.8:  48 / 42 / 35 lp/mm (72.9% edge retention)
        // Converted via MTF(f) = exp(-2*pi^2*sigma^2*f^2) at optimal working aperture (f/5.6).
        double mean_x = 0.0, mean_y = 0.0;
        for (const auto& sp : spots) { mean_x += sp.first; mean_y += sp.second; }
        mean_x /= spots.size(); mean_y /= spots.size();
        double rms2 = 0.0;
        for (const auto& sp : spots) {
            double dx = sp.first - mean_x, dy = sp.second - mean_y;
            rms2 += dx * dx + dy * dy;
        }
        double raw_rms_px = std::sqrt(rms2 / spots.size());

        // 3-zone official lp/mm interpolation (0mm center, 10mm mid, 18mm edge on 35mm frame)
        double f_norm = std::clamp(field_mm / 18.0, 0.0, 1.0);
        auto interp3 = [&](double c_lp, double m_lp, double e_lp) {
            return (f_norm < 0.5)
                ? (c_lp + (m_lp - c_lp) * (f_norm * 2.0))
                : (m_lp + (e_lp - m_lp) * ((f_norm - 0.5) * 2.0));
        };

        double gost_lpmm = 42.0;
        if (ov_c > 0.0 && ov_m > 0.0 && ov_e > 0.0) {
            gost_lpmm = interp3(ov_c, ov_m, ov_e);
        } else if (lens_type == LENS_VOLNA9)        gost_lpmm = interp3(42.0, 36.0, 30.0);
        else if (lens_type == LENS_ULTRON)   gost_lpmm = interp3(43.0, 33.0, 24.0);
        else if (lens_type == LENS_TESSAR)   gost_lpmm = interp3(43.0, 27.0, 22.0);
        else if (lens_type == LENS_CLASSIC)  gost_lpmm = interp3(48.0, 42.0, 35.0);
        else if (lens_type == LENS_FOCOTAR2)  gost_lpmm = interp3(52.0, 47.0, 40.0);
        else if (lens_type == LENS_COMPONON)  gost_lpmm = interp3(58.0, 54.0, 49.0);
        else if (lens_type == LENS_FUJINON)   gost_lpmm = interp3(50.0, 45.0, 39.0);
        else if (lens_type == LENS_ROKKOR)    gost_lpmm = interp3(49.0, 44.0, 37.0);
        else if (lens_type == LENS_VEGA11U)   gost_lpmm = interp3(50.0, 41.0, 32.0);
        else if (lens_type == LENS_VEGA5U)    gost_lpmm = interp3(45.0, 40.0, 35.0);
        else if (lens_type == LENS_CZJTESSAR) gost_lpmm = interp3(47.0, 34.0, 26.0);
        else if (lens_type == LENS_MEOGON)    gost_lpmm = interp3(52.0, 46.0, 39.0);

        // Aperture scaling relative to f/5.6 optimum working aperture
        double ap_factor = std::clamp(std::pow(5.6 / std::max(2.0, f_number), 0.95), 0.70, 2.1);
        // Lens-only optical RMS radius (um on 35mm film) derived from GOST lpmm at f/5.6
        double target_um = (88.0 / std::max(10.0, gost_lpmm)) * ap_factor;

        double target_px = (target_um * 1e-3) / px_pitch_film_mm;
        double norm_scale = (raw_rms_px > 1e-6) ? (target_px / raw_rms_px) : 0.0;

        for (auto& sp : spots) {
            sp.first  = mean_x * norm_scale * 0.35 + (sp.first - mean_x) * norm_scale;
            sp.second = mean_y * norm_scale * 0.35 + (sp.second - mean_y) * norm_scale;
            double dr = std::sqrt(sp.first * sp.first + sp.second * sp.second);
            if (dr > rad * 0.85) {
                sp.first  *= (rad * 0.85) / dr;
                sp.second *= (rad * 0.85) / dr;
            }
        }

        // Convolve traced ray spots with exact Airy disk + short-range emulsion
        for (const auto& sp : spots) {
            for (int ky = -rad; ky <= rad; ++ky) {
                for (int kx = -rad; kx <= rad; ++kx) {
                    double dx = kx - sp.first;
                    double dy = ky - sp.second;
                    double r_px = std::sqrt(dx * dx + dy * dy);
                    double r_mm = r_px * px_pitch_print_mm;
                    double x = PI * r_mm / (lambda_mm * N_eff);
                    double airy = (x < 1e-7) ? 1.0 : std::pow(2.0 * bessel_j1(x) / x, 2.0);
                    double emul = 0.020 * std::exp(-r_px / std::max(0.12, emul_px));
                    acc[(ky + rad) * sz + (kx + rad)] += (airy + emul);
                }
            }
        }
    }

    double sum = 0.0;
    for (double v : acc) sum += v;
    std::vector<float> ker(sz * sz, 0.0f);
    if (sum > 0.0) {
        for (size_t i = 0; i < acc.size(); ++i) ker[i] = float(acc[i] / sum);
    } else {
        ker[rad * sz + rad] = 1.0f;
    }
    return ker;
}

static int parse_lens_type(const std::string& s) {
    if (s == "ultron" || s == "zenitar") return LENS_ULTRON;
    if (s == "volna9" || s == "volna-9") return LENS_VOLNA9;
    if (s == "tessar" || s == "industar") return LENS_TESSAR;
    if (s == "classic") return LENS_CLASSIC;
    if (s == "focotar2" || s == "focotar") return LENS_FOCOTAR2;
    if (s == "componon" || s == "apo-componon") return LENS_COMPONON;
    if (s == "fujinon" || s == "fujinon-ex") return LENS_FUJINON;
    if (s == "rokkor" || s == "ce-rokkor") return LENS_ROKKOR;
    if (s == "vega11u" || s == "vega-11u") return LENS_VEGA11U;
    if (s == "vega5u" || s == "vega-5u") return LENS_VEGA5U;
    if (s == "czjtessar" || s == "czj-tessar") return LENS_CZJTESSAR;
    if (s == "meogon" || s == "meogon-s") return LENS_MEOGON;
    return LENS_APO;
}

static const char* lens_name(int t) {
    switch (t) {
        case LENS_ULTRON:    return "Zenitar-M/Ultron";
        case LENS_VOLNA9:    return "Volna-9 Macro";
        case LENS_TESSAR:    return "Tessar";
        case LENS_CLASSIC:   return "Classic Double-Gauss";
        case LENS_FOCOTAR2:  return "Leitz Focotar-2";
        case LENS_COMPONON:  return "Schneider APO-Componon HM";
        case LENS_FUJINON:   return "Fujinon-EX EBC";
        case LENS_ROKKOR:    return "Minolta C.E. Rokkor-X";
        case LENS_VEGA11U:   return "Vega-11U";
        case LENS_VEGA5U:    return "Vega-5U 105mm";
        case LENS_CZJTESSAR: return "Carl Zeiss Jena Tessar T";
        case LENS_MEOGON:    return "Meopta Meogon-S";
        default:             return "Modern APO";
    }
}

static void print_usage(const char* prog) {
    std::fprintf(stderr,
        "Usage: %s --in <input.jpg> --out <output.jpg> [options]\n"
        "  --film-mm <36.0>         Film frame width in mm\n"
        "  --print-mm <457.2>       Print width in mm\n"
        "  --fstop <5.6>            Enlarger lens aperture\n"
        "  --lens <apo|componon|focotar2|meogon|fujinon|rokkor|vega11u|vega5u|volna9|ultron|czjtessar|tessar|classic>\n"
        "  --scatter <0.22>         Paper subsurface scattering weight (0..1)\n"
        "  --scatter-radius <1.0>   Paper scattering length scale (0.2..3.0)\n"
        "  --wavelength-sep <1.0>   R/G/B wavelength penetration separation (0..2)\n"
        "  --chroma-smooth <0.35>   Minilab scanner chroma-only grain neutralization (0..1)\n"
        "  --print-density <0.30>   Reflective print D-max & shoulder roll-off (0..1)\n"
        "  --dmax <2.20>            Paper D-max (1.8..2.5)\n"
        "  --preview-w <0>          Optional downscale width for fast GUI preview\n"
        "  --quality <96>           Output JPEG quality\n", prog);
}

int main(int argc, char** argv) {
    Params p;
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        auto next = [&]() -> std::string {
            if (i + 1 >= argc) { print_usage(argv[0]); std::exit(1); }
            return argv[++i];
        };
        if (a == "--in") p.input_path = next();
        else if (a == "--out") p.output_path = next();
        else if (a == "--film-mm") p.film_width_mm = std::stod(next());
        else if (a == "--print-mm") p.print_width_mm = std::stod(next());
        else if (a == "--fstop") p.f_number = std::stod(next());
        else if (a == "--lens") p.lens_type = parse_lens_type(next());
        else if (a == "--scatter") p.paper_scatter = std::clamp(std::stod(next()), 0.0, 1.0);
        else if (a == "--scatter-radius") p.scatter_radius = std::clamp(std::stod(next()), 0.2, 3.0);
        else if (a == "--wavelength-sep") p.wavelength_sep = std::clamp(std::stod(next()), 0.0, 2.0);
        else if (a == "--chroma-smooth") p.chroma_smooth = std::clamp(std::stod(next()), 0.0, 1.0);
        else if (a == "--print-density") p.print_density = std::clamp(std::stod(next()), 0.0, 1.0);
        else if (a == "--dmax") p.dmax = std::clamp(std::stod(next()), 1.8, 2.5);
        else if (a == "--glass-tint") p.glass_tint = (next() != "0");
        else if (a == "--lpmm-center") p.lpmm_center = std::stod(next());
        else if (a == "--lpmm-mid") p.lpmm_mid = std::stod(next());
        else if (a == "--lpmm-edge") p.lpmm_edge = std::stod(next());
        else if (a == "--glare") p.glare_override = std::clamp(std::stod(next()), 0.0, 0.05);
        else if (a == "--coat-rgb") {
            std::string v = next();
            double r = 1.0, g = 1.0, b = 1.0;
            if (std::sscanf(v.c_str(), "%lf,%lf,%lf", &r, &g, &b) == 3) {
                p.coat_override = true;
                p.coat_rgb[0] = r; p.coat_rgb[1] = g; p.coat_rgb[2] = b;
            }
        }
        else if (a == "--paper-gamma") p.paper_gamma = std::clamp(std::stod(next()), 0.75, 1.35);
        else if (a == "--paper-shoulder") p.paper_shoulder = std::clamp(std::stod(next()), 0.0, 0.35);
        else if (a == "--paper-toe") p.paper_toe = std::clamp(std::stod(next()), 0.0, 0.04);
        else if (a == "--paper-lpmm") p.paper_lpmm = std::clamp(std::stod(next()), 15.0, 150.0);
        else if (a == "--paper-rgb") {
            std::string v = next();
            double r = 1.0, g = 1.0, b = 1.0;
            if (std::sscanf(v.c_str(), "%lf,%lf,%lf", &r, &g, &b) == 3) {
                p.paper_rgb[0] = r; p.paper_rgb[1] = g; p.paper_rgb[2] = b;
            }
        }
        else if (a == "--temp-c") p.temp_c = std::clamp(std::stod(next()), 5.0, 40.0);
        else if (a == "--humidity") p.humidity_pct = std::clamp(std::stod(next()), 10.0, 95.0);
        else if (a == "--pressure") p.pressure_hpa = std::clamp(std::stod(next()), 700.0, 1080.0);
        else if (a == "--head") p.head_type = (next() == "condenser") ? 1 : 0;
        else if (a == "--manual-exposure") p.manual_exposure = (next() != "0");
        else if (a == "--exposure-sec") p.exposure_sec = std::clamp(std::stod(next()), 0.5, 180.0);
        else if (a == "--reciprocity") p.reciprocity = (next() != "0");
        else if (a == "--filter-cc") {
            std::string v = next();
            double r = 0.0, g = 0.0, b = 0.0;
            if (std::sscanf(v.c_str(), "%lf,%lf,%lf", &r, &g, &b) == 3) {
                p.filter_cc[0] = std::clamp(r, -50.0, 50.0);
                p.filter_cc[1] = std::clamp(g, -50.0, 50.0);
                p.filter_cc[2] = std::clamp(b, -50.0, 50.0);
            }
        }
        else if (a == "--preview-w") p.preview_max_w = std::stoi(next());
        else if (a == "--quality") p.jpeg_quality = std::clamp(std::stoi(next()), 50, 100);
    }
    if (p.input_path.empty() || p.output_path.empty()) {
        print_usage(argv[0]);
        return 1;
    }

    // 1. Decode JPEG
    FILE* fin = std::fopen(p.input_path.c_str(), "rb");
    if (!fin) { std::perror("fopen input"); return 1; }
    jpeg_decompress_struct cinfo{};
    jpeg_error_mgr jerr{};
    cinfo.err = jpeg_std_error(&jerr);
    jpeg_create_decompress(&cinfo);
    jpeg_stdio_src(&cinfo, fin);
    jpeg_read_header(&cinfo, TRUE);
    cinfo.out_color_space = JCS_RGB;

    if (p.preview_max_w > 0) {
        if (int(cinfo.image_width) / 4 >= p.preview_max_w) {
            cinfo.scale_num = 1; cinfo.scale_denom = 4;
        } else if (int(cinfo.image_width) / 2 >= p.preview_max_w) {
            cinfo.scale_num = 1; cinfo.scale_denom = 2;
        }
    }
    jpeg_start_decompress(&cinfo);
    int W = cinfo.output_width, H = cinfo.output_height;
    std::vector<unsigned char> raw(size_t(W) * H * 3);
    while (cinfo.output_scanline < cinfo.output_height) {
        unsigned char* row = &raw[size_t(cinfo.output_scanline) * W * 3];
        jpeg_read_scanlines(&cinfo, &row, 1);
    }
    jpeg_finish_decompress(&cinfo);
    jpeg_destroy_decompress(&cinfo);
    std::fclose(fin);

    // 2. Linear Light planes
    size_t N = size_t(W) * H;
    std::vector<float> ch[3];
    for (int c = 0; c < 3; ++c) ch[c].resize(N);

    #pragma omp parallel for schedule(static)
    for (size_t i = 0; i < N; ++i) {
        ch[0][i] = srgb_to_linear(raw[i * 3 + 0]);
        ch[1][i] = srgb_to_linear(raw[i * 3 + 1]);
        ch[2][i] = srgb_to_linear(raw[i * 3 + 2]);
    }

    // 3. Chroma-only minilab scanner dye-cloud neutralization
    if (p.chroma_smooth > 0.001) {
        std::vector<float> Y(N), Cb(N), Cr(N), Cb_s, Cr_s;
        #pragma omp parallel for schedule(static)
        for (size_t i = 0; i < N; ++i) {
            float r = ch[0][i], g = ch[1][i], b = ch[2][i];
            float y = 0.2126f * r + 0.7152f * g + 0.0722f * b;
            Y[i] = y; Cb[i] = b - y; Cr[i] = r - y;
        }
        double c_sigma = (W / 1920.0) * (1.2 + 2.2 * p.chroma_smooth);
        separable_exp_blur(Cb, Cb_s, W, H, c_sigma);
        separable_exp_blur(Cr, Cr_s, W, H, c_sigma);
        float blend = float(p.chroma_smooth);
        #pragma omp parallel for schedule(static)
        for (size_t i = 0; i < N; ++i) {
            float y = Y[i];
            float cb = Cb[i] * (1.0f - blend) + Cb_s[i] * blend;
            float cr = Cr[i] * (1.0f - blend) + Cr_s[i] * blend;
            float r = y + cr, b = y + cb;
            float g = (y - 0.2126f * r - 0.0722f * b) / 0.7152f;
            ch[0][i] = std::max(0.0f, r);
            ch[1][i] = std::max(0.0f, g);
            ch[2][i] = std::max(0.0f, b);
        }
    }

    // 4. Stage 1 Optics: Ray-traced lens PSF (3 radial field zones) + Airy diffraction + emulsion
    double M = p.print_width_mm / p.film_width_mm;
    double px_pitch_film_mm = p.film_width_mm / double(W);
    double px_pitch_print_mm = px_pitch_film_mm * M;

    // Ciddor/Edlen darkroom air refractive index n_air(T, P, RH)
    double n_air = 1.0 + 2.765e-4 * (p.pressure_hpa / 1013.25) * (288.15 / (p.temp_c + 273.15))
                       - 1.1e-8 * p.humidity_pct;
    // Gelatin emulsion & cellulose paper fiber humidity swelling factor (RH 50% = 1.0)
    double rh_swell = std::clamp(1.0 + 0.0045 * (p.humidity_pct - 50.0), 0.78, 1.25);

    std::vector<Surface> lens;
    double geo_scale = 0.0, glare_coeff = 0.0;
    double coat_rgb[3] = {1.0, 1.0, 1.0};
    double glass_trans[3] = {1.0, 1.0, 1.0};
    double z_obj = 0.0, z_img = 0.0, true_M = M, z_stop = 0.0;
    if (p.lens_type != LENS_APO) {
        lens = build_lens_prescription(p.lens_type, p.f_number, geo_scale, glare_coeff, coat_rgb, n_air);
        calibrate_conjugates(lens, M, z_obj, z_img, true_M, z_stop);

        if (p.glare_override >= 0.0) glare_coeff = p.glare_override;
        if (p.coat_override) {
            coat_rgb[0] = p.coat_rgb[0];
            coat_rgb[1] = p.coat_rgb[1];
            coat_rgb[2] = p.coat_rgb[2];
        }

        // Compute physical Beer-Lambert spectral transmittance across all glass elements + coating
        for (const auto& s : lens) {
            if (s.thickness > 0.0 && s.glass.A > 1.01) {
                for (int c = 0; c < 3; ++c) {
                    glass_trans[c] *= std::pow(s.glass.tau10[c], s.thickness / 10.0);
                }
            }
        }
        for (int c = 0; c < 3; ++c) glass_trans[c] *= coat_rgb[c];
        // Exposure-normalize to Green (d-line) = 1.0 so only true spectral color bias remains
        double ref_g = glass_trans[1];
        for (int c = 0; c < 3; ++c) glass_trans[c] /= ref_g;
    }

    const double lambdas[3] = { 0.65627, 0.58756, 0.48613 };
    double base_emul = 10.0;
    double sep = p.wavelength_sep;
    const double emul_um[3] = {
        base_emul * (1.0 + 0.35 * sep),
        base_emul * 1.0,
        base_emul * std::max(0.4, 1.0 - 0.30 * sep)
    };
    const double fields[3] = { 0.0, p.film_width_mm * 0.28, p.film_width_mm * 0.50 };

    constexpr int RAD = 4;
    int ksz = 2 * RAD + 1;
    std::vector<float> psf[3][3]; // [zone][channel]
    for (int z = 0; z < 3; ++z) {
        for (int c = 0; c < 3; ++c) {
            psf[z][c] = build_lens_psf(p.lens_type, lens, z_obj, z_img, true_M, z_stop,
                                       geo_scale, lambdas[c], p.f_number, fields[z],
                                       px_pitch_film_mm, emul_um[c], RAD,
                                       p.lpmm_center, p.lpmm_mid, p.lpmm_edge);
        }
    }

    std::vector<float> opt[3];
    for (int c = 0; c < 3; ++c) opt[c].resize(N);
    double cx = W * 0.5, cy = H * 0.5;
    double max_r = std::sqrt(cx * cx + cy * cy);

    if (p.lens_type == LENS_APO) {
        // Spatially uniform diffraction-limited APO
        for (int c = 0; c < 3; ++c) {
            const auto& ker = psf[0][c];
            #pragma omp parallel for schedule(static)
            for (int y = 0; y < H; ++y) {
                for (int x = 0; x < W; ++x) {
                    float acc = 0.0f;
                    for (int ky = -RAD; ky <= RAD; ++ky) {
                        int sy = std::clamp(y + ky, 0, H - 1);
                        int krow = (ky + RAD) * ksz;
                        for (int kx = -RAD; kx <= RAD; ++kx) {
                            acc += ch[c][size_t(sy) * W + std::clamp(x + kx, 0, W - 1)] * ker[krow + (kx + RAD)];
                        }
                    }
                    opt[c][size_t(y) * W + x] = acc;
                }
            }
        }
    } else {
        // Field-dependent radial interpolation (center -> mid -> edge) for Ultron/Volna-9/Tessar/Classic
        #pragma omp parallel for schedule(static)
        for (int y = 0; y < H; ++y) {
            for (int x = 0; x < W; ++x) {
                double rx = (x - cx) / max_r, ry = (y - cy) / max_r;
                double rn = std::min(1.0, std::sqrt(rx * rx + ry * ry));
                int z0 = (rn < 0.5) ? 0 : 1;
                int z1 = z0 + 1;
                float alpha = float((rn < 0.5) ? (rn * 2.0) : ((rn - 0.5) * 2.0));
                float w0 = 1.0f - alpha, w1 = alpha;

                float sum[3] = {0.0f, 0.0f, 0.0f};
                for (int ky = -RAD; ky <= RAD; ++ky) {
                    int sy = std::clamp(y + ky, 0, H - 1);
                    int krow = (ky + RAD) * ksz;
                    for (int kx = -RAD; kx <= RAD; ++kx) {
                        int sx = std::clamp(x + kx, 0, W - 1);
                        int kidx = krow + (kx + RAD);
                        size_t pidx = size_t(sy) * W + sx;
                        for (int c = 0; c < 3; ++c) {
                            float kv = w0 * psf[z0][c][kidx] + w1 * psf[z1][c][kidx];
                            sum[c] += ch[c][pidx] * kv;
                        }
                    }
                }
                size_t oidx = size_t(y) * W + x;
                opt[0][oidx] = sum[0];
                opt[1][oidx] = sum[1];
                opt[2][oidx] = sum[2];
            }
        }
    }

    // Apply physical Beer-Lambert glass + coating spectral transmittance (Linear Light)
    if (p.glass_tint && p.lens_type != LENS_APO) {
        for (int c = 0; c < 3; ++c) {
            float gain = float(glass_trans[c]);
            #pragma omp parallel for schedule(static)
            for (size_t i = 0; i < N; ++i) opt[c][i] *= gain;
        }
    }

    // Subtle coating veiling glare for non-APO classical glass
    if (glare_coeff > 0.0) {
        for (int c = 0; c < 3; ++c) {
            double mean = 0.0;
            #pragma omp parallel for reduction(+:mean)
            for (size_t i = 0; i < N; ++i) mean += opt[c][i];
            mean /= double(N);
            float g = float(glare_coeff), keep = 1.0f - g, gm = float(mean * glare_coeff);
            #pragma omp parallel for schedule(static)
            for (size_t i = 0; i < N; ++i) opt[c][i] = opt[c][i] * keep + gm;
        }
    }

    // 5. Stage 2 Optics: Paper Resolution Ceiling (MTF cutoff at paper_lpmm on print plane)
    //    sigma_paper_mm = sqrt(ln(10) / (2 * pi^2)) / paper_lpmm ~= 0.3415 / paper_lpmm
    if (p.paper_lpmm > 0.0 && p.paper_lpmm < 149.0) {
        double sigma_paper_mm = 0.3415 / p.paper_lpmm;
        double sigma_paper_px = (sigma_paper_mm / px_pitch_print_mm) * std::sqrt(rh_swell);
        if (sigma_paper_px >= 0.25) {
            for (int c = 0; c < 3; ++c) {
                std::vector<float> limited;
                separable_exp_blur(opt[c], limited, W, H, sigma_paper_px);
                opt[c].swap(limited);
            }
        }
    }

    // 5b. Stage 2b Optics: High-grade Paper Subsurface Scattering (TiO2 / Baryta Fiber Base)
    // Calibrated for pro photographic papers (>92% direct reflection preserved, crisp micro-detail)
    if (p.paper_scatter > 0.001) {
        const double wlen_mult[3] = {
            1.0 + 0.38 * sep,
            1.0,
            std::max(0.45, 1.0 - 0.32 * sep)
        };
        float w_short = float(p.paper_scatter * 0.32);
        float w_broad = float(p.paper_scatter * 0.06);
        float w_direct = std::max(0.0f, 1.0f - w_short - w_broad);

        for (int c = 0; c < 3; ++c) {
            double short_px = (0.12 * p.scatter_radius * rh_swell * wlen_mult[c]) / px_pitch_print_mm;
            double broad_px = (0.85 * p.scatter_radius * rh_swell * wlen_mult[c]) / px_pitch_print_mm;
            std::vector<float> s_short, s_broad;
            separable_exp_blur(opt[c], s_short, W, H, short_px);
            separable_exp_blur(opt[c], s_broad, W, H, broad_px);
            #pragma omp parallel for schedule(static)
            for (size_t i = 0; i < N; ++i) {
                opt[c][i] = w_direct * opt[c][i] + w_short * s_short[i] + w_broad * s_broad[i];
            }
        }
    }

    // 6. Stage 3: Darkroom Thermal Emulsion Sensitometry, Callier Effect & Manual Exposure / Reciprocity
    // Pure darkroom physics (NO outdoor sunlight tint!):
    //   - Reference standard exposure: f/5.6 for 10.0s -> relative irradiance I_rel = (5.6 / f)^2
    //   - Schwarzschild reciprocity failure: effective exposure E_eff = I_rel * (t / 10)^p_c
    double dT = p.temp_c - 20.0;
    double callier_gamma = (p.head_type == 1) ? 1.04 : 0.985;
    double rec_gamma_boost = 1.0;
    double exp_mult[3] = {1.0, 1.0, 1.0};

    if (p.manual_exposure) {
        double i_rel = std::pow(5.6 / std::max(1.4, p.f_number), 2.0);
        double t_ratio = p.exposure_sec / 10.0;
        if (p.reciprocity) {
            // Subtle per-layer Schwarzschild exponents (Red/Cyan layer falls off slightly faster > 15s)
            const double p_exp[3] = { 0.935, 0.950, 0.945 };
            for (int c = 0; c < 3; ++c) {
                exp_mult[c] = i_rel * std::pow(t_ratio, p_exp[c]);
            }
            if (p.exposure_sec > 15.0) {
                rec_gamma_boost = 1.0 + 0.025 * std::log2(p.exposure_sec / 15.0);
            }
        } else {
            for (int c = 0; c < 3; ++c) exp_mult[c] = i_rel * t_ratio;
        }
    }

    float eff_gamma = float(p.paper_gamma * callier_gamma * rec_gamma_boost * (1.0 + 0.0035 * dT));
    double dmax_eff = std::clamp(p.dmax + 0.004 * dT, 1.80, 2.45);
    // Physical CC filter optical density gain: 10^(CC / 100) in Linear Light
    double cc_gain[3] = {
        std::pow(10.0, p.filter_cc[0] / 100.0),
        std::pow(10.0, p.filter_cc[1] / 100.0),
        std::pow(10.0, p.filter_cc[2] / 100.0)
    };
    float total_rgb[3] = {
        float(p.paper_rgb[0] * (1.0 + 0.0008 * dT) * exp_mult[0] * cc_gain[0]),
        float(p.paper_rgb[1] * exp_mult[1] * cc_gain[1]),
        float(p.paper_rgb[2] * (1.0 - 0.0005 * dT) * exp_mult[2] * cc_gain[2])
    };
    float sh = float(p.paper_shoulder);
    float toe = float(p.paper_toe);

    // 7. Stage 4: Paper Emulsion H-D Sensitometry + Reflective D-max
    std::vector<unsigned char> out_srgb(N * 3);
    float r_min = float(std::pow(10.0, -dmax_eff));
    float r_max = 0.988f;
    float d_blend = float(p.print_density);

    #pragma omp parallel for schedule(static)
    for (size_t i = 0; i < N; ++i) {
        for (int c = 0; c < 3; ++c) {
            float v = std::max(0.0f, opt[c][i] * total_rgb[c]);
            if (toe > 0.0001f) v = toe + (1.0f - toe) * v;
            if (std::abs(eff_gamma - 1.0f) > 0.002f) v = std::pow(std::clamp(v, 0.0f, 1.5f), eff_gamma);
            if (sh > 0.001f) v = (v / (1.0f + sh * v)) * (1.0f + sh);
            v = std::clamp(v, 0.0f, 1.0f);
            if (d_blend > 0.001f) {
                float v_roll = v / (1.0f + 0.14f * v) * 1.14f;
                float v_print = r_min + (r_max - r_min) * std::clamp(v_roll, 0.0f, 1.0f);
                v = v * (1.0f - d_blend) + v_print * d_blend;
            }
            out_srgb[i * 3 + c] = linear_to_srgb(v);
        }
    }

    // 7. Encode JPEG
    FILE* fout = std::fopen(p.output_path.c_str(), "wb");
    if (!fout) { std::perror("fopen output"); return 1; }
    jpeg_compress_struct ocinfo{};
    ocinfo.err = jpeg_std_error(&jerr);
    jpeg_create_compress(&ocinfo);
    jpeg_stdio_dest(&ocinfo, fout);
    ocinfo.image_width = W;
    ocinfo.image_height = H;
    ocinfo.input_components = 3;
    ocinfo.in_color_space = JCS_RGB;
    jpeg_set_defaults(&ocinfo);
    jpeg_set_quality(&ocinfo, p.jpeg_quality, TRUE);
    jpeg_start_compress(&ocinfo, TRUE);
    while (ocinfo.next_scanline < ocinfo.image_height) {
        unsigned char* row = &out_srgb[size_t(ocinfo.next_scanline) * W * 3];
        jpeg_write_scanlines(&ocinfo, &row, 1);
    }
    jpeg_finish_compress(&ocinfo);
    jpeg_destroy_compress(&ocinfo);
    std::fclose(fout);

    std::printf("digiFilmLab rendered: %s (%dx%d, lens=%s, M=%.2fx, f/%.1f, T_rgb=%.4f/%.4f/%.4f)\n",
                p.output_path.c_str(), W, H, lens_name(p.lens_type), true_M, p.f_number,
                glass_trans[0], glass_trans[1], glass_trans[2]);
    return 0;
}
