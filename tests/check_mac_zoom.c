/* Exercise the same crop calculations used by both macOS OpenGL displays.
 * Compile with cc -std=gnu11 -O2 -Ivlc/include -Ivlc/modules/video_output
 * tests/check_mac_zoom.c -lm -o check_mac_zoom. No display required. */
#include <assert.h>
#include <math.h>
#include <vlc_common.h>
#include <vlc_vout_display.h>
#include <vlc_input.h>
#include <vlc_vout.h>

/* Isolate the viewport math from the GL context and the playback thread. */
typedef struct { double zx, zy, tx, ty; } vout_display_opengl_t;
#define vout_display_opengl_SetReview(...) ((void)0)
#define vout_display_opengl_SetOrientation(gl,a,b,x,y,u,v) \
    (*(gl) = (vout_display_opengl_t){(x),(y),(u),(v)})
#undef var_GetBool
#define var_GetBool(obj,name) false
#define vlc_mutex_lock(lock) ((void)0)
#define vlc_mutex_unlock(lock) ((void)0)
#include "mac_review.h"

static void press(mac_review_t *r, double x, double y)
{
    mac_review_gesture_t cursor = { .native_pixels = true, .x0 = x, .y0 = y };
    MacReviewArea(r, &cursor);
}

int main(void)
{
    mac_review_t r = { .active = true };
    r.view.exposure_set = true;
    r.view.exposure = 0.75f;
    r.view.enhancement = INSPECTION_ULTRA_PLUS;
    vout_display_t vd = {0};
    video_format_t *video = &vd.source;
    video->i_visible_width = 7680;
    video->i_visible_height = 4320;
    vout_display_opengl_t gl;
    vout_display_cfg_t cfg = { .display = { .width = 3840, .height = 2160 } };
    vout_display_place_t place = { .width = 3840, .height = 2160 };
    MacReviewApply(&r, &vd, &gl, &cfg, &place);
    press(&r, .01, .99);
    MacReviewApply(&r, &vd, &gl, &cfg, &place);
    assert(gl.zx == 2 && gl.zy == 2 && gl.tx == 1 && gl.ty == 1);
    assert(r.left == 0 && r.top == -1);
    press(&r, .85, .02);
    assert(r.view.mode == INSPECTION_FIT && r.view.center_x == .5 && r.view.center_y == .5);
    assert(r.view.exposure == .75f && r.view.enhancement == INSPECTION_ULTRA_PLUS);

    /* Shift zoom, then Control pan, then point at an off-center detail. */
    MacReviewApply(&r, &vd, &gl, &cfg, &place);
    const mac_review_gesture_t area = { .x0 = .25, .y0 = .25, .x1 = .75, .y1 = .75 };
    MacReviewArea(&r, &area);
    MacReviewApply(&r, &vd, &gl, &cfg, &place);
    const mac_review_gesture_t pan = { .pan = true, .x0 = .5, .x1 = .25 };
    MacReviewArea(&r, &pan);
    MacReviewApply(&r, &vd, &gl, &cfg, &place);
    press(&r, .25, .25);
    assert(r.view.center_x == .5 && r.view.center_y == .375);
    press(&r, -1, -1);

    /* Portrait fit with side bars, then a point in a margin. */
    place = (vout_display_place_t){ .x = 1440, .width = 960, .height = 2160 };
    MacReviewApply(&r, &vd, &gl, &cfg, &place);
    press(&r, .5625, .125);
    assert(r.view.center_x == .75 && r.view.center_y == .125);
    press(&r, .5, .5);
    press(&r, .1, .8);
    assert(r.view.center_x == .5 && r.view.center_y == .5);
    press(&r, .5, .5);
    r.view.turns = 1;
    r.view.flips = 1;
    MacReviewApply(&r, &vd, &gl, &cfg, &place);
    press(&r, .5, .75);
    MacReviewApply(&r, &vd, &gl, &cfg, &place);
    assert(r.view.turns == 1 && r.view.flips == 1 && r.view.center_y == .75);
    assert(r.left <= 0 && r.top <= 0 && r.left + r.width >= 1 && r.top + r.height >= 1);
    /* A PAL menu in a Retina drawable, with its own nonsquare pixels.
     * Click button 2 without a preceding mouse movement. */
    r = (mac_review_t){ .active = true, .bottom_origin = true };
    video->i_visible_width = 720;
    video->i_visible_height = 576;
    cfg.display.width = 2880;
    cfg.display.height = 1800;
    place = (vout_display_place_t){ .x = 240, .width = 2400, .height = 1800 };
    MacReviewApply(&r, &vd, &gl, &cfg, &place);
    int x, y;
    assert(MacDVDMap(&r.dvd, .4, .57, &x, &y) && x == 273 && y == 328);
    assert(!MacDVDMap(&r.dvd, .03, .57, &x, &y));
    assert(!MacDVDMap(&r.dvd, .97, .57, &x, &y));
    assert(!MacDVDMap(&r.dvd, .5, 1., &x, &y));
    assert(!MacDVDMap(&(mac_dvd_layout_t){0}, .5, .5, &x, &y));
    /* Distinguish a lower-left GL viewport from a top-left view and
     * preserve source offsets on a cropped NTSC frame. */
    video->i_visible_height = 480;
    video->i_x_offset = 8;
    video->i_y_offset = 2;
    place = (vout_display_place_t){ .y = 150, .width = 2880, .height = 1200 };
    MacReviewApply(&r, &vd, &gl, &cfg, &place);
    assert(!MacDVDMap(&r.dvd, .5, .2, &x, &y));
    assert(MacDVDMap(&r.dvd, .5, .5, &x, &y) && x == 368 && y == 182);
    r.bottom_origin = false;
    MacReviewApply(&r, &vd, &gl, &cfg, &place);
    assert(MacDVDMap(&r.dvd, .5, .5, &x, &y) && x == 368 && y == 302);
    puts("PASS: DVD hit testing, Retina, margins, PAL/NTSC, offsets, both GL origins");
    puts("PASS: 1:1 zoom, edge clamp, fit, Shift region, pan, margins and rotated view");
}
