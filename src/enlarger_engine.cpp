// digiFilmLab - Physical Optical Enlarger & Paper Subsurface Scattering Engine
// C++17 + OpenMP + libjpeg
// Models:
//   1. Wavelength-dependent Airy disk diffraction (Fraunhofer C=656.3nm, d=587.6nm, F=486.1nm)
//      for Modern APO or Classic Double-Gauss enlarger lenses (35mm/MF -> 5R..20R)
//   2. Multi-layer color paper emulsion penetration & TiO2/Baryta paper subsurface scattering
//      (Yule-Nielsen / Kubelka-Munk optical dot gain in Linear Light space)
//   3. Chroma-only minilab scanner dye-cloud smoothing (zero luma detail loss)
//   4. Reflective print optical density (D-max & shoulder roll-off) with neutral paper base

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

struct Params {
    std::string input_path;
    std::string output_path;
    double film_width_mm   = 36.0;   // 35mm=36, 645=56, 6x7=70
    double print_width_mm  = 457.2;  // 12R full-frame (18"x12") = 457.2mm
    double f_number        = 5.6;    // Aperture f/2.8 .. f/16
    int    lens_type       = 0;      // 0 = Modern APO, 1 = Classic Double-Gauss
    double paper_scatter   = 0.22;   // 0.0 .. 1.0 (Paper subsurface scattering weight)
    double scatter_radius  = 1.0;    // 0.2 .. 3.0 (Scale of paper subsurface scattering length)
    double wavelength_sep  = 1.0;    // 0.0 .. 2.0 (R/G/B penetration depth separation)
    double chroma_smooth   = 0.35;   // 0.0 .. 1.0 (Scanner RGB chroma-only grain neutralization)
    double print_density   = 0.30;   // 0.0 .. 1.0 (Reflective paper D-max & highlight roll-off)
    double dmax            = 2.20;   // Paper D-max (Glossy ~2.25, Lustre ~2.12, Baryta ~2.00)
    int    preview_max_w   = 0;      // >0: fast downscaled preview for GUI
    int    jpeg_quality    = 96;
};

static inline float srgb_to_linear(unsigned char c) {
    float v = c / 255.0f;
    return (v <= 0.04045f) ? (v / 12.92f) : std::pow((v + 0.055f) / 1.055f, 2.4f);
}

static inline unsigned char linear_to_srgb(float v) {
    v = std::clamp(v, 0.0f, 1.0f);
    float s = (v <= 0.0031308f) ? (12.92f * v) : (1.055f * std::pow(v, 1.0f / 2.4f) - 0.055f);
    return (unsigned char)std::clamp(int(std::lround(s * 255.0f)), 0, 255);
}

// Fast 1D separable exponential/Gaussian subsurface scattering blur on a single plane
static void separable_exp_blur(const std::vector<float>& src, std::vector<float>& dst,
                               int W, int H, double sigma_px) {
    if (sigma_px < 0.25) {
        dst = src;
        return;
    }
    int rad = std::clamp(int(std::ceil(sigma_px * 3.0)), 1, 64);
    std::vector<float> k(2 * rad + 1);
    double sum = 0.0;
    for (int i = -rad; i <= rad; ++i) {
        // Hybrid exponential-Gaussian profile matching Kubelka-Munk paper diffusion
        double r = std::abs(i) / sigma_px;
        double w = 0.65 * std::exp(-0.5 * r * r) + 0.35 * std::exp(-1.25 * r);
        k[i + rad] = float(w);
        sum += w;
    }
    for (float& v : k) v = float(v / sum);

    std::vector<float> tmp(size_t(W) * H);

    // Horizontal pass
    #pragma omp parallel for schedule(static)
    for (int y = 0; y < H; ++y) {
        const float* row = &src[size_t(y) * W];
        float* out = &tmp[size_t(y) * W];
        for (int x = 0; x < W; ++x) {
            float acc = 0.0f;
            for (int i = -rad; i <= rad; ++i) {
                int sx = std::clamp(x + i, 0, W - 1);
                acc += row[sx] * k[i + rad];
            }
            out[x] = acc;
        }
    }

    // Vertical pass
    dst.resize(size_t(W) * H);
    #pragma omp parallel for schedule(static)
    for (int y = 0; y < H; ++y) {
        float* out = &dst[size_t(y) * W];
        for (int x = 0; x < W; ++x) {
            float acc = 0.0f;
            for (int i = -rad; i <= rad; ++i) {
                int sy = std::clamp(y + i, 0, H - 1);
                acc += tmp[size_t(sy) * W + x] * k[i + rad];
            }
            out[x] = acc;
        }
    }
}

// Build exact 2D Airy disk diffraction + short-range emulsion PSF for a specific wavelength
static std::vector<float> build_lens_emulsion_psf(double lambda_um, double f_number,
                                                  double M, double px_pitch_film_mm,
                                                  double emul_r0_print_um,
                                                  int lens_type, int rad) {
    int sz = 2 * rad + 1;
    std::vector<double> acc(sz * sz, 0.0);

    double px_pitch_print_mm = px_pitch_film_mm * M;
    double N_eff = f_number * (1.0 + M);
    double lambda_mm = lambda_um * 1e-3;
    double emul_px = (emul_r0_print_um * 1e-3) / px_pitch_print_mm;

    // Classic Double-Gauss adds mild residual spherical/chromatic softening; Modern APO is diffraction-limited
    double classic_sigma_px = (lens_type == 1) ? (0.38 * (lambda_um / 0.5876)) : 0.0;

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
                    double airy = (x < 1e-7) ? 1.0 : std::pow(2.0 * std::cyl_bessel_j(1, x) / x, 2.0);
                    double emul = 0.025 * std::exp(-r_px / std::max(0.12, emul_px));
                    double classic = (classic_sigma_px > 0.0)
                        ? 0.25 * std::exp(-0.5 * (r_px * r_px) / (classic_sigma_px * classic_sigma_px))
                        : 0.0;
                    val += (airy + emul + classic);
                }
            }
            acc[(ky + rad) * sz + (kx + rad)] = val / (SUB * SUB);
        }
    }

    double sum = 0.0;
    for (double v : acc) sum += v;
    std::vector<float> ker(sz * sz);
    for (size_t i = 0; i < acc.size(); ++i) ker[i] = float(acc[i] / sum);
    return ker;
}

static void print_usage(const char* prog) {
    std::fprintf(stderr,
        "Usage: %s --in <input.jpg> --out <output.jpg> [options]\n"
        "  --film-mm <36.0>         Film frame width in mm\n"
        "  --print-mm <457.2>       Print width in mm (12R=457.2, 8R=304.8, 16R=508.0)\n"
        "  --fstop <5.6>            Enlarger lens aperture\n"
        "  --lens <apo|classic>     Enlarger lens model\n"
        "  --scatter <0.22>         Paper subsurface scattering weight (0..1)\n"
        "  --scatter-radius <1.0>   Paper scattering length scale (0.2..3.0)\n"
        "  --wavelength-sep <1.0>   R/G/B wavelength penetration separation (0..2)\n"
        "  --chroma-smooth <0.35>   Minilab scanner chroma-only grain neutralization (0..1)\n"
        "  --print-density <0.30>   Reflective print D-max & shoulder roll-off (0..1)\n"
        "  --dmax <2.20>            Paper D-max (2.00..2.35)\n"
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
        else if (a == "--lens") p.lens_type = (next() == "classic") ? 1 : 0;
        else if (a == "--scatter") p.paper_scatter = std::clamp(std::stod(next()), 0.0, 1.0);
        else if (a == "--scatter-radius") p.scatter_radius = std::clamp(std::stod(next()), 0.2, 3.0);
        else if (a == "--wavelength-sep") p.wavelength_sep = std::clamp(std::stod(next()), 0.0, 2.0);
        else if (a == "--chroma-smooth") p.chroma_smooth = std::clamp(std::stod(next()), 0.0, 1.0);
        else if (a == "--print-density") p.print_density = std::clamp(std::stod(next()), 0.0, 1.0);
        else if (a == "--dmax") p.dmax = std::clamp(std::stod(next()), 1.8, 2.5);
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

    // Fast DCT scaling if preview_max_w is requested
    if (p.preview_max_w > 0) {
        if (int(cinfo.image_width) / 4 >= p.preview_max_w) {
            cinfo.scale_num = 1; cinfo.scale_denom = 4;
        } else if (int(cinfo.image_width) / 2 >= p.preview_max_w) {
            cinfo.scale_num = 1; cinfo.scale_denom = 2;
        }
    }
    jpeg_start_decompress(&cinfo);
    int W = cinfo.output_width;
    int H = cinfo.output_height;
    std::vector<unsigned char> raw(size_t(W) * H * 3);
    while (cinfo.output_scanline < cinfo.output_height) {
        unsigned char* row = &raw[size_t(cinfo.output_scanline) * W * 3];
        jpeg_read_scanlines(&cinfo, &row, 1);
    }
    jpeg_finish_decompress(&cinfo);
    jpeg_destroy_decompress(&cinfo);
    std::fclose(fin);

    // 2. Convert to Linear Light planes (R, G, B)
    size_t N = size_t(W) * H;
    std::vector<float> ch[3];
    for (int c = 0; c < 3; ++c) ch[c].resize(N);

    #pragma omp parallel for schedule(static)
    for (size_t i = 0; i < N; ++i) {
        ch[0][i] = srgb_to_linear(raw[i * 3 + 0]);
        ch[1][i] = srgb_to_linear(raw[i * 3 + 1]);
        ch[2][i] = srgb_to_linear(raw[i * 3 + 2]);
    }

    // 3. Optional Chroma-only scanner dye-cloud neutralization (zero luma detail loss)
    if (p.chroma_smooth > 0.001) {
        std::vector<float> Y(N), Cb(N), Cr(N), Cb_s, Cr_s;
        #pragma omp parallel for schedule(static)
        for (size_t i = 0; i < N; ++i) {
            float r = ch[0][i], g = ch[1][i], b = ch[2][i];
            float y = 0.2126f * r + 0.7152f * g + 0.0722f * b;
            Y[i]  = y;
            Cb[i] = b - y;
            Cr[i] = r - y;
        }
        // Scale radius proportionally to image width (at 6774px, sigma ~ 3.5 * chroma_smooth)
        double c_sigma = (W / 1920.0) * (1.2 + 2.2 * p.chroma_smooth);
        separable_exp_blur(Cb, Cb_s, W, H, c_sigma);
        separable_exp_blur(Cr, Cr_s, W, H, c_sigma);
        float blend = float(p.chroma_smooth);
        #pragma omp parallel for schedule(static)
        for (size_t i = 0; i < N; ++i) {
            float y  = Y[i];
            float cb = Cb[i] * (1.0f - blend) + Cb_s[i] * blend;
            float cr = Cr[i] * (1.0f - blend) + Cr_s[i] * blend;
            float r  = y + cr;
            float b  = y + cb;
            float g  = (y - 0.2126f * r - 0.0722f * b) / 0.7152f;
            ch[0][i] = std::max(0.0f, r);
            ch[1][i] = std::max(0.0f, g);
            ch[2][i] = std::max(0.0f, b);
        }
    }

    // 4. Stage 1 Optics: Wavelength-dependent Airy Diffraction + 3-Layer Emulsion PSF
    double M = p.print_width_mm / p.film_width_mm;
    double px_pitch_film_mm = p.film_width_mm / double(W);
    double px_pitch_print_mm = px_pitch_film_mm * M;

    // Fraunhofer C(656.3nm), d(587.6nm), F(486.1nm)
    const double lambdas[3] = { 0.65627, 0.58756, 0.48613 };
    // Emulsion depth separation: Red(bottom) penetrates deeper than Green(mid) and Blue(top)
    double base_emul = 10.0; // um on print plane
    double sep = p.wavelength_sep;
    const double emul_um[3] = {
        base_emul * (1.0 + 0.35 * sep), // Red: deepest emulsion layer
        base_emul * 1.0,                // Green: middle layer
        base_emul * std::max(0.4, 1.0 - 0.30 * sep) // Blue: top layer
    };

    constexpr int RAD = 4;
    int ksz = 2 * RAD + 1;
    std::vector<float> opt[3];
    for (int c = 0; c < 3; ++c) {
        auto ker = build_lens_emulsion_psf(lambdas[c], p.f_number, M, px_pitch_film_mm,
                                           emul_um[c], p.lens_type, RAD);
        opt[c].resize(N);
        #pragma omp parallel for schedule(static)
        for (int y = 0; y < H; ++y) {
            for (int x = 0; x < W; ++x) {
                float acc = 0.0f;
                for (int ky = -RAD; ky <= RAD; ++ky) {
                    int sy = std::clamp(y + ky, 0, H - 1);
                    int krow = (ky + RAD) * ksz;
                    for (int kx = -RAD; kx <= RAD; ++kx) {
                        int sx = std::clamp(x + kx, 0, W - 1);
                        acc += ch[c][size_t(sy) * W + sx] * ker[krow + (kx + RAD)];
                    }
                }
                opt[c][size_t(y) * W + x] = acc;
            }
        }
    }

    // 5. Stage 2 Optics: High-grade Paper Subsurface Scattering (TiO2 / Baryta Fiber Base)
    // Kubelka-Munk multi-scale lateral light transport inside paper fibers:
    //   - Short subsurface halo (~180-320um on 12R print): fills micro grain gaps (Yule-Nielsen optical dot gain)
    //   - Broad paper fiber scatter (~1.2-2.2mm on 12R print): subtle luminous paper glow
    // Wavelength dependence: longer wavelengths (Red) travel further through paper fibers than Blue.
    if (p.paper_scatter > 0.001) {
        const double wlen_mult[3] = {
            1.0 + 0.38 * sep,               // Red: deepest paper fiber penetration
            1.0,                            // Green: reference
            std::max(0.45, 1.0 - 0.32 * sep) // Blue: shallower Rayleigh-scattered reflection
        };

        float w_short = float(p.paper_scatter * 0.65); // Micro paper scatter (optical dot gain)
        float w_broad = float(p.paper_scatter * 0.14); // Broad fiber luminescence
        float w_direct = std::max(0.0f, 1.0f - w_short - w_broad);

        for (int c = 0; c < 3; ++c) {
            double short_mm = 0.24 * p.scatter_radius * wlen_mult[c]; // ~0.24mm on 12R print
            double broad_mm = 1.60 * p.scatter_radius * wlen_mult[c]; // ~1.60mm on 12R print
            double short_px = short_mm / px_pitch_print_mm;
            double broad_px = broad_mm / px_pitch_print_mm;

            std::vector<float> s_short, s_broad;
            separable_exp_blur(opt[c], s_short, W, H, short_px);
            separable_exp_blur(opt[c], s_broad, W, H, broad_px);

            #pragma omp parallel for schedule(static)
            for (size_t i = 0; i < N; ++i) {
                // Direct specular/emulsion reflection + subsurface paper scatter (energy-conserving)
                opt[c][i] = w_direct * opt[c][i] + w_short * s_short[i] + w_broad * s_broad[i];
            }
        }
    }

    // 6. Stage 3: Reflective Paper Optical Density (D-max & Neutral Highlight Shoulder)
    // Converts emissive monitor light into physical reflective print reflectance:
    //   R_min = 10^(-Dmax), R_max = 0.985 (neutral high-white paper base, no vintage yellow cast)
    std::vector<unsigned char> out_srgb(N * 3);
    float r_min = float(std::pow(10.0, -p.dmax)); // e.g., Dmax 2.20 -> 0.0063 linear reflectance
    float r_max = 0.988f;
    float d_blend = float(p.print_density);

    #pragma omp parallel for schedule(static)
    for (size_t i = 0; i < N; ++i) {
        for (int c = 0; c < 3; ++c) {
            float v = std::clamp(opt[c][i], 0.0f, 1.0f);
            if (d_blend > 0.001f) {
                // Smooth paper shoulder roll-off (highlights never hard-clip like digital)
                // and physical paper D-max floor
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

    std::printf("digiFilmLab rendered: %s (%dx%d, M=%.2fx, f/%.1f, scatter=%.2f)\n",
                p.output_path.c_str(), W, H, M, p.f_number, p.paper_scatter);
    return 0;
}
