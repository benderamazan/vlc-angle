/* SPDX-License-Identifier: GPL-2.0-or-later
 * Exercise the packaged Cocoa interface and OpenGL output together. Events
 * stay in this process. No accessibility permission or system event posting.
 */
#import <Cocoa/Cocoa.h>
#import <CoreGraphics/CoreGraphics.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <vlc/vlc.h>

/* Only public libvlc headers ship in the app. These are the VLC 3 core
 * callback ABI and the plugin selectors used by the probe. */
typedef union { bool boolean; int64_t integer; void *address; struct { int32_t x, y; } coords; } Value;
typedef int (*Callback)(void *, const char *, Value, Value, void *);
extern int var_GetChecked(void *, const char *, int, Value *);
extern int var_Type(void *, const char *);
extern void var_AddCallback(void *, const char *, Callback, void *);
extern void var_DelCallback(void *, const char *, Callback, void *);
extern void vlc_object_release(void *);

@protocol ReviewView
- (void *)voutThread;
@end
@protocol VideoWindow
- (NSView<ReviewView> *)videoView;
@end
// The packaged NSApplication category reads INPUT_GET_STATE in process.
@interface NSApplication (ScriptSupport)
- (BOOL)playing;
@end

static const char *command = "mac-review-command", *area = "mac-review-area";
static int commands, areas;
static int64_t lastCommand;
static BOOL passed, inactive, dvd;
static int dvdClicks, dvdX, dvdY;

static int observe(void *obj, const char *name, Value old, Value value, void *opaque)
{
    if (!strcmp(name, "mouse-clicked")) {
        ++dvdClicks;
        dvdX = value.coords.x;
        dvdY = value.coords.y;
    } else if (!strcmp(name, command)) {
        ++commands;
        lastCommand = value.integer;
    } else if (value.address)
        ++areas;
    return 0;
}

static NSEvent *key(NSWindow *window, NSString *s, unsigned short code, NSEventType type)
{
    return [NSEvent keyEventWithType:type location:NSZeroPoint modifierFlags:0
                           timestamp:NSProcessInfo.processInfo.systemUptime
                        windowNumber:window.windowNumber context:nil characters:s
         charactersIgnoringModifiers:s isARepeat:NO keyCode:code];
}

static NSEvent *scroll(NSWindow *window, NSPoint point)
{
    // NSEvent may attach the window or report a windowless event with
    // screen coordinates. Keep the resulting locationInWindow over video.
    CGEventRef wheel = CGEventCreateScrollWheelEvent(NULL, kCGScrollEventUnitPixel, 1, 48);
    if (!wheel) return nil;
    CGEventSetFlags(wheel, 0);
    NSPoint screen = [window convertPointToScreen:point];
    CGFloat top = NSMaxY(NSScreen.screens.firstObject.frame);
    CGEventSetLocation(wheel, CGPointMake(screen.x, top - screen.y));
    NSEvent *event = [NSEvent eventWithCGEvent:wheel];
    if (!event.window) {
        CGEventSetLocation(wheel, CGPointMake(point.x, top - point.y));
        event = [NSEvent eventWithCGEvent:wheel];
    }
    CFRelease(wheel);
    return event;
}

#define CHECK(test, label) do { if (!(test)) { \
    fprintf(stderr, "[event-test] FAIL %s (commands=%d last=%lld areas=%d)\n", \
            label, commands, (long long)lastCommand, areas); return NO; } } while (0)

static BOOL exercise(NSView<ReviewView> *view)
{
    NSWindow *window = view.window;
    CHECK(NSApp.keyWindow == window, "video window did not become key");
    void (^send)(NSEvent *) = ^(NSEvent *event) { [NSApp sendEvent:event]; };

    send(key(window, @"q", 12, NSEventTypeKeyDown));
    send(key(window, @"q", 12, NSEventTypeKeyUp));
    CHECK(commands == 1 && lastCommand, "Q");
    int64_t ultra = lastCommand;
    // The same physical key produces љ on the Serbian Cyrillic layout.
    send(key(window, @"љ", 12, NSEventTypeKeyDown));
    send(key(window, @"љ", 12, NSEventTypeKeyUp));
    CHECK(commands == 2 && lastCommand != ultra, "double Q, Serbian Cyrillic layout");
    send(key(window, @"1", 18, NSEventTypeKeyDown));
    send(key(window, @"1", 18, NSEventTypeKeyUp));
    CHECK(areas == 1, "1 at cursor");

    NSRect bounds = view.bounds;
    NSPoint center = [view convertPoint:NSMakePoint(NSMidX(bounds), NSMidY(bounds)) toView:nil];
    NSEvent *wheel = scroll(window, center);
    CHECK(wheel && (!wheel.window || wheel.window == window), "local scroll event");
    send(key(window, @"2", 19, NSEventTypeKeyDown));
    send(wheel);
    send(key(window, @"2", 19, NSEventTypeKeyUp));
    CHECK(commands == 3, "2 + vertical scroll");

    NSEventType drag[] = {NSEventTypeLeftMouseDown, NSEventTypeLeftMouseDragged, NSEventTypeLeftMouseUp};
    for (int i = 0; i < 3; ++i) {
        NSPoint point = center;
        point.x += (i ? .2 : -.2) * NSWidth(bounds);
        point.y += (i ? .2 : -.2) * NSHeight(bounds);
        send([NSEvent mouseEventWithType:drag[i] location:point modifierFlags:NSEventModifierFlagShift
                               timestamp:NSProcessInfo.processInfo.systemUptime
                            windowNumber:window.windowNumber context:nil eventNumber:i + 1
                              clickCount:1 pressure:i == 2 ? 0 : 1]);
        CHECK(areas == (i == 2 ? 2 : 1), "Shift drag, one selection on release");
    }
    for (int i = 0; i < 3; ++i) {
        NSPoint point = center;
        point.x += i * .05 * NSWidth(bounds);
        point.y -= i * .05 * NSHeight(bounds);
        send([NSEvent mouseEventWithType:drag[i] location:point modifierFlags:NSEventModifierFlagControl
                               timestamp:NSProcessInfo.processInfo.systemUptime
                            windowNumber:window.windowNumber context:nil eventNumber:i + 1
                              clickCount:1 pressure:i == 2 ? 0 : 1]);
        CHECK(areas == 2 + i, "Control drag and release");
    }
    fprintf(stderr, "[event-test] sendEvent delivered Q, double Q, 1, 2 + scroll, Shift and Control drag\n");
    return YES;
}

static void click(NSView *view)
{
    NSPoint p = [view convertPoint:NSMakePoint(NSMidX(view.bounds), NSMidY(view.bounds)) toView:nil];
    for (int up = 0; up <= 1; ++up) {
        NSEvent *event = [NSEvent mouseEventWithType:up ? NSEventTypeLeftMouseUp : NSEventTypeLeftMouseDown
                                            location:p modifierFlags:0 timestamp:NSProcessInfo.processInfo.systemUptime
                                        windowNumber:view.window.windowNumber context:nil
                                         eventNumber:4 + up clickCount:1 pressure:!up];
        [NSApp sendEvent:event];
    }
}

// Do not block AppKit while the input thread processes playlist_TogglePause.
static void waitForPlayback(NSView *view, BOOL playing, int attempt)
{
    if (attempt >= 40 || !view.window || view.isHiddenOrHasHiddenAncestor) {
        fprintf(stderr, "[event-test] FAIL left click did not %s playback\n", playing ? "resume" : "pause");
        [NSApp terminate:nil];
        return;
    }
    if (attempt >= 3 && ([NSApp playing] != NO) == playing) {
        if (playing) {
            fprintf(stderr, "[event-test] single left clicks changed playing -> paused -> playing\n");
            passed = YES;
            [NSApp terminate:nil];
            return;
        }
        click(view);
        waitForPlayback(view, YES, 0);
        return;
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 20),
                   dispatch_get_main_queue(), ^{ waitForPlayback(view, playing, attempt + 1); });
}

// Both ISO fixtures start in a two-button PAL menu. Do not move the
// pointer to button 2 before pressing it: a stale hover must not win.
static BOOL pressDVD(NSView *view, int count, BOOL button)
{
    NSRect bounds = view.bounds;
    CGFloat y = button ? .57 : .06;
    NSPoint p = [view convertPoint:NSMakePoint(NSMinX(bounds) + .4 * NSWidth(bounds),
                    NSMinY(bounds) + (view.isFlipped ? y : 1 - y) * NSHeight(bounds)) toView:nil];
    BOOL immediate = NO;
    for (int up = 0; up <= 1; ++up) {
        [NSApp sendEvent:[NSEvent mouseEventWithType:up ? NSEventTypeLeftMouseUp : NSEventTypeLeftMouseDown
                          location:p modifierFlags:0 timestamp:NSProcessInfo.processInfo.systemUptime
                          windowNumber:view.window.windowNumber context:nil eventNumber:100 + 2 * count + up
                          clickCount:count pressure:!up]];
        if (!up)
            immediate = dvdClicks == 1;
    }
    return immediate;
}

static void checkDVD(NSView *view, void *vout, int phase)
{
    // Toggle fullscreen on the backdrop, then check button 2 on mouse-down.
    Value fs;
    if (!view.window || var_GetChecked(vout, "fullscreen", 0x0020 /* VLC_VAR_BOOL */, &fs) ||
        fs.boolean != (phase == 1)) {
        fprintf(stderr, "[event-test] FAIL DVD fullscreen phase=%d\n", phase);
    } else if (phase < 2) {
        pressDVD(view, 1, NO);
        pressDVD(view, 2, NO);
        // Give the window animation time to finish before measuring its bounds.
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 1250 * NSEC_PER_MSEC),
                       dispatch_get_main_queue(), ^{ checkDVD(view, vout, phase + 1); });
        return;
    } else {
        var_AddCallback(vout, "mouse-clicked", observe, NULL);
        fprintf(stderr, "[event-test] DVD press without preceding mouseMoved\n");
        BOOL immediate = pressDVD(view, 1, YES);
        var_DelCallback(vout, "mouse-clicked", observe, NULL);
        fprintf(stderr, "[event-test] DVD clicks=%d source=%d,%d immediate=%d\n",
                dvdClicks, dvdX, dvdY, immediate);
        passed = immediate && dvdClicks == 1 && dvdX >= 64 && dvdX < 498 && dvdY >= 264 && dvdY < 390;
    }
    vlc_object_release(vout);
    // Let dvdnav handle the command and play the short second title.
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, passed ? 6 * NSEC_PER_SEC : 0),
                   dispatch_get_main_queue(), ^{ [NSApp terminate:nil]; });
}

static void poll(int attempt)
{
    for (NSWindow *window in NSApp.windows) {
        if (![window respondsToSelector:@selector(videoView)] || !window.isVisible) continue;
        NSView<ReviewView> *view = [(id<VideoWindow>)window videoView];
        if (view.window != window || view.isHiddenOrHasHiddenAncestor ||
            NSWidth(view.bounds) < 32 || NSHeight(view.bounds) < 32) continue;
        void *vout = [view voutThread]; // returns a held reference
        if (!vout) continue;
        if (var_Type(vout, command) && var_Type(vout, area) && [NSApp playing] &&
            ((NSApp.isActive && NSApp.keyWindow == window) || attempt >= 40)) {
            if (!NSApp.isActive) {
                vlc_object_release(vout);
                inactive = YES;
                [NSApp terminate:nil];
                return;
            }
            if (dvd) {
                if (attempt < 18 || !var_Type(vout, "mac-dvd-layout")) {
                    vlc_object_release(vout);
                    continue;
                }
                checkDVD(view, vout, 0);
                return;
            }
            var_AddCallback(vout, command, observe, NULL);
            var_AddCallback(vout, area, observe, NULL);
            BOOL delivered = exercise(view);
            var_DelCallback(vout, area, observe, NULL);
            var_DelCallback(vout, command, observe, NULL);
            vlc_object_release(vout);
            if (delivered && [NSApp playing]) {
                click(view);
                waitForPlayback(view, NO, 0);
            } else
                [NSApp terminate:nil];
            return;
        }
        vlc_object_release(vout);
    }
    if (attempt >= 150) {
        fprintf(stderr, "[event-test] FAIL no visible video with live review callbacks\n");
        [NSApp terminate:nil];
        return;
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 10),
                   dispatch_get_main_queue(), ^{ poll(attempt + 1); });
}

int main(int argc, char **argv)
{
    if (argc != 2) return 2;
    dvd = strstr(argv[1], ".iso") != NULL;
    signal(SIGPIPE, SIG_IGN);
    @autoreleasepool {
        // Match darwinvlc.m. Do not instantiate NSApplication before OpenIntf.
        const char *args[] = {"-I", "macosx", "--ignore-config", "--no-media-library",
            "--no-metadata-network-access", "--no-macosx-recentitems", "--no-audio",
            "--no-video-title-show", "--no-fullscreen", "-vv", argv[1]};
        libvlc_instance_t *vlc = libvlc_new(sizeof(args) / sizeof(*args), args);
        if (!vlc) return 1;
        libvlc_add_intf(vlc, "hotkeys,none");
        if (!libvlc_add_intf(vlc, NULL)) {
            fprintf(stderr, "[event-test] NSApp=%s\n", NSStringFromClass(NSApp.class).UTF8String);
            if ([NSApp respondsToSelector:@selector(playing)]) {
                libvlc_playlist_play(vlc, -1, 0, NULL);
                dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 2),
                               dispatch_get_main_queue(), ^{ poll(0); });
                [NSApp run];
            }
        }
        libvlc_release(vlc);
    }
    if (inactive) {
        fprintf(stderr, "[event-test] SKIP inactive AppKit session\n");
        return 0;
    }
    if (!passed) return 1;
    fprintf(stderr, "[event-test] PASS callbacks and clean shutdown\n");
    return 0;
}
