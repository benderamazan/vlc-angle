"""Exercise the CAOpenGLLayer draw order even on CI hosts without a GPU.

Compile VLC's viewport code, GL matrix operations and uniform upload together.
Record what the vertex shader receives, since a correct selection in the input
item can still be discarded later in the draw loop. No Cocoa context needed.
"""
from pathlib import Path
import subprocess
import sys
import tempfile


def section(source, start, stop):
    i = source.index(start)
    return source[i:source.index(stop, i)]


PRELUDE = r"""
#include <assert.h>
#include <math.h>
#include <vlc_common.h>
#include <vlc_vout_display.h>
#include <vlc_input.h>
#include <vlc_vout.h>
#define MACOS_OPENGL 1
#define GL_FALSE 0
#define SPHERE_RADIUS 1.f
#define sincosf(t,s,c) do { *(s)=sinf(t); *(c)=cosf(t); } while (0)
typedef float GLfloat;
typedef int GLint, GLsizei;
typedef unsigned GLuint;
typedef struct vlc_gl_t vlc_gl_t;
typedef struct vout_display_opengl_t vout_display_opengl_t;
typedef struct {
    void (*UniformMatrix4fv)(int, int, int, const float *);
    int (*GetUniformLocation)(GLuint, const char *);
} opengl_vtable_t;

/* Both programs are already linked. Only the choice of program matters. */
typedef struct converter {
    opengl_vtable_t *vt;
    char *review_source;
    GLuint fshader;
    void (*pf_fetch_locations)(struct converter *, GLuint);
} opengl_tex_converter_t;
#define opengl_fragment_shader_review(tc) 0
#define opengl_link_program(p) VLC_EGENERIC
static void locations(opengl_tex_converter_t *tc, GLuint id) {}
"""

CASES = r"""
#undef var_GetBool
#define var_GetBool(obj,name) false
#define vlc_mutex_lock(lock) ((void)0)
#define vlc_mutex_unlock(lock) ((void)0)
#include "mac_review.h"

static float matrix[16];
static void capture(int location, int count, int transpose, const float *m)
{
    if (location == 1) {
        assert(count == 1 && !transpose);
        memcpy(matrix, m, sizeof(matrix));
    }
}

static vout_display_t vd;
static mac_review_t review;
static vout_display_cfg_t cfg = { .display = { .width = 1920, .height = 1080 } };

static void draw(vout_display_opengl_t *gl, float xx, float xy, float yx, float yy,
                 float tx, float ty, unsigned width)
{
    /* Supply the fitted rectangle that PlacePicture produces for the fixture.
     * Refresh aspect *after* applying the gesture, as CAOpenGLLayer does. */
    vout_display_place_t place = { .width = 1920, .height = 1080 };
    if (vd.source.i_visible_height == 3840)
        place = (vout_display_place_t){ .x = 656, .width = 608, .height = 1080 };
    MacReviewApply(&review, &vd, gl, &cfg, &place);
    assert(place.width == width && place.height == 1080);
    vout_display_opengl_SetWindowAspectRatio(gl, (float)place.width / place.height);
    struct prgm *video = ReviewProgram(gl);
    assert(video == (review.view.enhancement ? &gl->review.program : gl->prgm));
    memset(matrix, 0, sizeof(matrix));
    upload(gl, video);
    const float expected[] = {xx,xy,0,0, yx,yy,0,0, 0,0,1,0, tx,ty,0,1};
    for (int i = 0; i < 16; ++i) {
        if (!(fabsf(matrix[i] - expected[i]) < 1e-5f)) {
            fprintf(stderr, "ZoomMatrix[%d]: got %g, expected %g (Ultra mode %d)\n",
                    i, matrix[i], expected[i], review.view.enhancement);
            exit(1);
        }
    }
}

int main(void)
{
    opengl_tex_converter_t tc = { .pf_fetch_locations = locations };
    vout_display_opengl_t gl = { .vt.UniformMatrix4fv = capture, .f_fovx = 1 };
    gl.prgm = &gl.prgms[0];
    gl.prgm->id = 1;
    gl.prgm->tc = &tc;
    gl.review.program.id = 2;
    gl.review.program.tc = &tc;
    gl.prgm->uloc.ZoomMatrix = gl.review.program.uloc.ZoomMatrix = 1;
    init(&gl);
    for (unsigned effect = 0; effect <= INSPECTION_ULTRA_PLUS; ++effect) {
        review = (mac_review_t){ .active = true, .view.enhancement = effect };
        vd.source.i_visible_width = 7680;
        vd.source.i_visible_height = 4320;
        draw(&gl, 1,0,0,1, 0,0, 1920);
        mac_review_gesture_t cursor = { .native_pixels = true, .x0 = .75, .y0 = .75 };
        MacReviewArea(&review, &cursor);
        draw(&gl, 4,0,0,4, -2,2, 1920);
        MacReviewArea(&review, &cursor);
        draw(&gl, 1,0,0,1, 0,0, 1920);
        MacReviewArea(&review, &(mac_review_gesture_t){
            .x0=.125, .y0=.25, .x1=.625, .y1=.75 });
        draw(&gl, 2,0,0,2, .5,0, 1920);
        MacReviewArea(&review, &(mac_review_gesture_t){
            .pan=true, .x0=.5, .y0=.5, .x1=.25, .y1=.75 });
        draw(&gl, 2,0,0,2, 0,-.5, 1920);

        /* Selecting the upper half of a portrait video must preserve its width. */
        review.view.mode = INSPECTION_FIT;
        vd.source.i_visible_width = 2160;
        vd.source.i_visible_height = 3840;
        draw(&gl, 1,0,0,1, 0,0, 608);
        MacReviewArea(&review, &(mac_review_gesture_t){ .x1=1, .y1=.5 });
        draw(&gl, 1,0,0,2, 0,-1, 1215);
        review.view.mode = INSPECTION_FIT;
        review.view.turns = 1;
        draw(&gl, 0,-1,1,0, 0,0, 1920);
        MacReviewArea(&review, &cursor);
        draw(&gl, 0,-2,2,0, -1,1, 1920);
    }
    puts("PASS: GL uniform after aspect refresh, 8K cursor, Shift, pan, portrait, rotation, Ultra and Ultra+");
}
"""


def main(root):
    video = root / "modules/video_output"
    gl = (video / "opengl/vout_helper.c").read_text()
    # Keep the actual shader-program switch and uniform selection. Omit texture
    # uploads and buffer draws, which require a live graphics context.
    draw = section(gl, "static void DrawWithShaders(", "/* A single mirror")
    matrices = draw[draw.index("vgl->vt.UniformMatrix4fv("):draw.rindex("#ifdef")]
    harness = "\n".join([
        PRELUDE,
        section(gl, "typedef struct {\n    GLuint   texture;", "static void getOrientationTransformMatrix("),
        section(gl, "static void UpdateZ(", "int vout_display_opengl_SetViewpoint("),
        section(gl, "void vout_display_opengl_SetWindowAspectRatio(", "void vout_display_opengl_Viewport("),
        section(gl, "#ifdef MACOS_OPENGL\nvoid vout_display_opengl_SetOrientation(", "static void DrawWithShaders("),
        "static void init(vout_display_opengl_t *vgl) {",
        section(gl, "vgl->gl = gl;", "#if defined(USE_OPENGL_ES2)").replace("vgl->gl = gl;", ""),
        "}",
        "static void upload(vout_display_opengl_t *vgl, struct prgm *prgm) {",
        matrices, "}", CASES,
    ])
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "matrix"
        subprocess.run(["cc", "-std=gnu11", "-O2", "-I", root / "include", "-I", video,
                        "-x", "c", "-", "-lm", "-o", exe], input=harness, text=True, check=True)
        subprocess.run([exe], check=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
