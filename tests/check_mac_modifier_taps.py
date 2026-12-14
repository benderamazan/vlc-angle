#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Run VLCApplication's modifier state machine with keyboard and mapped mouse events."""
from pathlib import Path
import subprocess
import sys
import tempfile

app = (Path(sys.argv[1]) / 'modules/gui/macosx/VLCApplication.m').read_text()
start = app.index('typedef struct {\n    NSUInteger down, last;')
end = app.index('@interface VLCApplication ()', start)
probe = r'''
#include <assert.h>
#include <stdio.h>
typedef unsigned long NSUInteger;
typedef long NSInteger;
typedef double NSTimeInterval;
typedef int BOOL;
typedef enum { NSFlagsChanged, NSKeyDown, NSKeyUp, NSOtherMouseDown, NSOtherMouseUp,
    NSOtherMouseDragged, NSLeftMouseDown, NSLeftMouseDragged, NSLeftMouseUp,
    NSScrollWheel, NSRightMouseDown } NSEventType;
enum { NSShiftKeyMask=1<<17, NSControlKeyMask=1<<18, NSAlternateKeyMask=1<<19,
    NSCommandKeyMask=1<<20, NSFunctionKeyMask=1<<23 };
''' + app[start:end] + r'''
#define SHIFT NSShiftKeyMask
#define CTRL NSControlKeyMask
#define STEP(kind,code,flags,buttons,time) ReviewModifierTap(&s,kind,code,flags,buttons,time)
static unsigned tap(ReviewTapState *s, int key, unsigned mask, unsigned buttons, double t) {
    assert(!ReviewModifierTap(s,NSFlagsChanged,key,mask,buttons,t));
    return ReviewModifierTap(s,NSFlagsChanged,key,0,buttons,t+.05);
}
int main(void) {
    ReviewTapState s={0};
    for (int k=0; k<2; ++k) {
        assert(!tap(&s,k?60:56,SHIFT,0,1));
        assert(tap(&s,k?60:56,SHIFT,0,1.2)==SHIFT);
        assert(!tap(&s,k?62:59,CTRL,0,2));
        assert(tap(&s,k?62:59,CTRL,0,2.2)==CTRL);
    }
    for(int key=0;key<=60;key+=60) {
        for(int i=0;i<2;i++) {
            double t=3+i*.2;
            assert(!STEP(NSOtherMouseDown,3,0,8,t));
            assert(!STEP(NSFlagsChanged,key,SHIFT,8,t+.01));
            assert(!STEP(NSOtherMouseDragged,3,SHIFT,8,t+.02));
            assert(STEP(NSFlagsChanged,key,0,8,t+.04)==(i?SHIFT:0));
            assert(!STEP(NSOtherMouseUp,3,0,0,t+.05));
        }
    }
    for(int i=0;i<2;i++) {
        double t=4+i*.2;
        assert(!STEP(NSKeyDown,56,0,16,t));
        assert(!STEP(NSOtherMouseDown,4,SHIFT,16,t+.01));
        assert(!STEP(NSFlagsChanged,56,SHIFT,16,t+.02));
        assert(!STEP(NSOtherMouseUp,4,SHIFT,0,t+.03));
        assert(STEP(NSKeyUp,56,SHIFT,0,t+.04)==(i?SHIFT:0));
        assert(!STEP(NSFlagsChanged,56,0,0,t+.05));
    }
    NSEventType cancel[]={NSLeftMouseDown,NSLeftMouseDragged,NSLeftMouseUp,NSRightMouseDown,
                          NSScrollWheel,NSKeyDown,NSOtherMouseDown};
    for(unsigned i=0;i<sizeof(cancel)/sizeof(*cancel);i++) {
        s=(ReviewTapState){0};
        assert(!STEP(NSFlagsChanged,56,SHIFT,8,5));
        assert(!STEP(cancel[i],2,SHIFT,8,5.02));
        assert(!STEP(NSFlagsChanged,56,0,0,5.07));
        assert(!tap(&s,56,SHIFT,8,5.2));
    }
    s=(ReviewTapState){0};
    assert(!tap(&s,56,SHIFT,1,6));
    assert(!tap(&s,56,SHIFT,1,6.2));
    assert(!STEP(NSFlagsChanged,56,SHIFT,8,7));
    assert(!STEP(NSFlagsChanged,56,0,0,7.6));
    assert(!tap(&s,56,SHIFT,8,7.7));
    assert(!tap(&s,56,SHIFT,8,8.6));
    assert(!STEP(NSOtherMouseDown,3,0,8,8.7));
    assert(!STEP(NSOtherMouseUp,3,0,0,8.75));
    assert(!STEP(NSOtherMouseDown,3,0,8,8.8));
    assert(!STEP(NSOtherMouseUp,3,0,0,8.85));
    puts("PASS: keyboard, mapped Shift, side-button order, duplicate reports, drag and shortcut cancellation");
}
'''
with tempfile.TemporaryDirectory() as tmp:
    source = Path(tmp) / 'modifier.c'
    source.write_text(probe)
    exe = source.with_suffix('')
    subprocess.run(['cc','-std=gnu11','-Wall','-Wextra','-Werror',str(source),'-o',str(exe)],check=True)
    subprocess.run([str(exe)],check=True)
