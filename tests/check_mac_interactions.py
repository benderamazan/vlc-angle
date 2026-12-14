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


def between(source, start, stop):
    i = source.index(start)
    return source[i:source.index(stop, i)]


# Substitute the VLC callbacks and surface, but keep the real decision logic,
# URL classification, Cocoa double-click interval, coordinate map and timers.
program = r'''
#import <Cocoa/Cocoa.h>
#include <assert.h>
#include <stdbool.h>
#include "mac_review_gesture.h"

typedef struct { bool repeat, loop, disc, menu, buttons; const char *url; }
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

typedef union { void *p_address; } vlc_value_t;
#define VLC_SUCCESS 0
#define var_Change(p,k,op,v,a) ((void)(v))
static int var_SetAddress(vout_thread_t *p, const char *k, mac_dvd_layout_t *layout) {
    *layout = (mac_dvd_layout_t){720,576,0,0,720,576,0,0,720,576};
    return VLC_SUCCESS;
}
static void var_SetCoords(vout_thread_t *p, const char *key, int x, int y) {
    if (!strcmp(key, "mouse-moved")) { ++moves; return; }
    assert(!strcmp(key, "mouse-clicked") && x == 360 && y == 288);
    ++clicks;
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
    view, '- (void)queueDVDClick\n', '    if (menu)\n        [self cancelReviewInput];') + r'''
    return NO;
}
@end

static void sendMouse(VLCVoutView *v, NSEventType type, int count, int x) {
    NSEvent *event = [NSEvent mouseEventWithType:type location:NSMakePoint(x,288)
        modifierFlags:0 timestamp:NSProcessInfo.processInfo.systemUptime
        windowNumber:0 context:nil eventNumber:1 clickCount:count pressure:0];
    assert(event && [v handleReviewEvent:event]);
}
static void tap(VLCVoutView *v, int count) {
    sendMouse(v, NSLeftMouseDown, count, 360);
    sendMouse(v, NSLeftMouseUp, count, 360);
}
static void settle(void) {
    [[NSRunLoop mainRunLoop] runUntilDate:
        [NSDate dateWithTimeIntervalSinceNow:[NSEvent doubleClickInterval] + .15]];
}
int main(void) {
    @autoreleasepool {
        [[NSRunLoop mainRunLoop] addPort:[NSPort port] forMode:NSDefaultRunLoopMode];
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
        tap(v,1); tap(v,2);
        assert(toggles == 1 && clicks == 0);
        settle();
        assert(clicks == 0);
        tap(v,1); tap(v,2);
        settle();
        assert(toggles == 2 && clicks == 0);
        tap(v,1);
        sendMouse(v, NSMouseMoved, 0, 120);
        assert(moves == 1 && clicks == 0);
        settle();
        assert(clicks == 1);
        tap(v,1);
        [v cancelReviewInput];
        settle();
        assert(clicks == 1);
        player.menu = false;
        player.buttons = true;
        tap(v,1); tap(v,2);
        settle();
        assert(toggles == 3 && clicks == 1);
        puts("PASS: DVD single tap, hover, fullscreen both ways, cancellation and title buttons");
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
