#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the patched Cocoa handlers even on a host that cannot run the arm64 app."""
from pathlib import Path
import subprocess
import sys
import tempfile

vlc = Path(sys.argv[1])
gui = vlc / "modules/gui/macosx"
manager = (gui / "VLCInputManager.m").read_text()
view = (gui / "VLCVoutView.m").read_text()
dvdnav = (vlc / "modules/access/dvdnav.c").read_text()


def between(source, start, stop):
    i = source.index(start)
    return source[i:source.index(stop, i)]


# Substitute the VLC callbacks and surface, but keep the real decision logic,
# URL classification, coordinate map and dvdnav's synchronous mouse callback.
program = r'''
#import <Cocoa/Cocoa.h>
#include <assert.h>
#include <stdbool.h>
#include "mac_review_gesture.h"

typedef struct { bool repeat, loop, disc, menu, buttons, hit; const char *url; }
    playlist_t, input_thread_t, input_item_t, vout_thread_t, intf_thread_t;
static playlist_t player;
#define getIntf() (&player)
#define pl_Get(p) (p)
#define var_InheritBool(p,k) false
#define var_Type(p,k) 0
#define input_GetItem(p) (p)
#define input_item_GetURI(p) strdup((p)->url)
#define toNSStr(s) [NSString stringWithUTF8String:(s)]
static bool *flag(playlist_t *p, const char *key) {
    if (!strcmp(key, "repeat")) return &p->repeat;
    if (!strcmp(key, "loop")) return &p->loop;
    if (!strcmp(key, "dvd-video")) return &p->disc;
    if (!strcmp(key, "dvd-menu-domain")) return &p->menu;
    if (!strcmp(key, "mac-dvd-button-hit")) return &p->hit;
    assert(!strcmp(key, "dvd-interactive"));
    return &p->buttons;
}
#define var_SetBool(p,k,v) (*flag(p,k) = (v))
#define var_GetBool(p,k) (*flag(p,k))

@interface Input : NSObject {
    input_thread_t *p_current_input;
''' + between(manager, '    BOOL _manageFileRepeat', '    NSString *_resumeKey') + r'''
}
@end
@implementation Input
- (void)start {
    intf_thread_t *p_intf = p_current_input = getIntf();
''' + between(manager, '        playlist_t *playlist = pl_Get(p_intf);', '        var_AddCallback') + r'''
}
''' + between(manager, 'static NSURL *LocalMediaURL(input_thread_t *input)\n{', 'static BOOL IsFolderVideo') + r'''
@end

static int toggles, clicks, moves;
@interface VLCCoreInteraction : NSObject
@end
@implementation VLCCoreInteraction
+ (instancetype)sharedInstance { return [self new]; }
- (void)toggleFullscreen { ++toggles; }
@end

typedef union { void *p_address; struct { int x, y; } coords; } vlc_value_t;
typedef vout_thread_t vlc_object_t;
typedef struct { int x_start, x_end, y_start, y_end; } btni_t;
typedef struct {
    bool button_packet_valid;
    struct { int lock; bool pending, click; int x, y; unsigned button_count; btni_t buttons[2]; } mouse;
} demux_sys_t;
typedef struct { demux_sys_t *p_sys; } demux_t;
static demux_sys_t state;
static demux_t dvd = {&state};
#define vlc_mutex_lock(p) ((void)(p))
#define vlc_mutex_unlock(p) ((void)(p))
#define read_test_flag(p) (*(p))
#define VLC_SUCCESS 0
#define var_Change(p,k,op,v,a) ((void)(v))
static int var_SetAddress(vout_thread_t *p, const char *k, mac_dvd_layout_t *layout) {
    *layout = (mac_dvd_layout_t){720,576,0,0,720,576,0,0,720,576};
    return VLC_SUCCESS;
}
''' + between(dvdnav, 'static int EventMouse( vlc_object_t *p_vout,',
              'static void UpdateMouse(').replace('atomic_load(', 'read_test_flag(') + r'''
static void var_SetCoords(vout_thread_t *p, const char *key, int x, int y) {
    vlc_value_t val = { .coords = { x, y } };
    EventMouse(p, key, val, val, &dvd);
    if (!strcmp(key, "mouse-moved")) ++moves;
    else if (p->hit) ++clicks;
}

@interface VLCVoutView : NSObject {
@public
''' + between(view, '    unichar _heldKey', '\n}') + r'''
}
@end
@implementation VLCVoutView
- (instancetype)window { return self; }
- (BOOL)makeFirstResponder:(id)view { return YES; }
- (BOOL)isHiddenOrHasHiddenAncestor { return NO; }
- (BOOL)reviewHitVideo:(NSEvent *)event { return YES; }
- (NSRect)bounds { return NSMakeRect(0,0,720,576); }
- (BOOL)isFlipped { return YES; }
- (NSPoint)convertPoint:(NSPoint)p fromView:(id)view { return p; }
- (void)mouseMoved:(NSEvent *)e {}
- (void)cancelInspectionGesture {}
''' + between(view, '- (void)cancelReviewInput\n', '- (void)resetReviewRotation') + between(
    view, '- (BOOL)sendDVDPointer:', '    if (menu)\n        [self cancelReviewInput];') + r'''
    return NO;
}
@end

static void sendMouse(VLCVoutView *v, NSEventType type, int count, int x) {
    NSEvent *event = [NSEvent mouseEventWithType:type location:NSMakePoint(x,288)
        modifierFlags:0 timestamp:NSProcessInfo.processInfo.systemUptime
        windowNumber:0 context:nil eventNumber:1 clickCount:count pressure:0];
    assert(event && [v handleReviewEvent:event]);
}
static void tap(VLCVoutView *v, int count, int x) {
    sendMouse(v, NSLeftMouseDown, count, x);
    sendMouse(v, NSLeftMouseUp, count, x);
}
int main(void) {
    @autoreleasepool {
        Input *in = [Input new];
        player.loop = true;
        [in start];
        player.url = "file:///clip.mp4";
        [in updateFileRepeatMode];
        assert(player.repeat && !player.loop);
        player.url = "file:///disc.ISO";
        [in updateFileRepeatMode];
        assert(!player.repeat && !player.loop);
        player.url = "file:///next.mov";
        [in updateFileRepeatMode];
        assert(player.repeat && !player.loop);
        player.repeat = false;
        [in updateFileRepeatMode];
        assert(!player.repeat && !player.loop);
        player.loop = true;
        player.disc = true;
        [in updateFileRepeatMode];
        assert(!player.repeat && !player.loop);
        player.disc = false;
        player.url = "dvdnav:///dev/disk2";
        [in updateFileRepeatMode];
        assert(!player.repeat && !player.loop);
        player.url = "file:///movie.mkv";
        [in updateFileRepeatMode];
        assert(!player.repeat && player.loop);
        puts("PASS: local Repeat One, ISO, DVD, manual selection and file restore");

        VLCVoutView *v = [VLCVoutView new];
        v->p_vout = &player;
        player.menu = true;
        state.button_packet_valid = true;
        state.mouse.button_count = 2;
        state.mouse.buttons[0] = (btni_t){64,497,120,200};
        state.mouse.buttons[1] = (btni_t){64,497,264,389};
        // A click must already be in dvdnav before release or a run-loop turn.
        sendMouse(v, NSLeftMouseDown, 1, 360);
        assert(clicks == 1 && state.mouse.pending && state.mouse.click);
        assert(state.mouse.x == 360 && state.mouse.y == 288);
        sendMouse(v, NSMouseMoved, 0, 600);
        assert(moves == 1 && state.mouse.click && state.mouse.x == 360);
        player.menu = false;  // title starts before release
        sendMouse(v, NSLeftMouseUp, 1, 360);
        tap(v,2,360);
        assert(clicks == 1 && toggles == 0);
        player.menu = true;
        tap(v,1,64);
        tap(v,1,497);
        assert(clicks == 3 && toggles == 0);
        tap(v,1,498); tap(v,2,498);
        assert(toggles == 1 && clicks == 3);
        tap(v,1,600); tap(v,2,600);
        assert(toggles == 2 && clicks == 3);
        player.menu = false;
        player.buttons = true;
        tap(v,1,360); tap(v,2,360);
        assert(clicks == 4 && toggles == 2);
        tap(v,1,600); tap(v,2,600);
        assert(clicks == 4 && toggles == 3);
        puts("PASS: synchronous DVD press, rapid taps, title change, button edges and fullscreen both ways");
    }
    return 0;
}
'''

with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp) / "probe.m"
    exe = src.with_suffix("")
    src.write_text(program)
    subprocess.run(["xcrun", "clang", "-fobjc-arc", "-Wno-deprecated-declarations",
                    "-I" + str(vlc / "modules/video_output"), "-framework", "Cocoa",
                    str(src), "-o", str(exe)], check=True)
    subprocess.run([str(exe)], timeout=20, check=True)
