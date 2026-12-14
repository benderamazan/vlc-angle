#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise VLC's edit timing and software history without an arm64 display."""
from pathlib import Path
import subprocess
import sys
import tempfile

vlc = Path(sys.argv[1])
mp4 = (vlc / "modules/demux/mp4/mp4.c").read_text()
decoder = (vlc / "src/input/decoder.c").read_text()


def extract(s, a, b):
    start = s.index(a)
    return s[start:s.index(b, start)]


# Use the production timestamp and cache routines. Substitute only the
# container structures, picture storage and the final vout/locking operations.
source = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifndef __APPLE__
#define __APPLE__ 1
#endif
#define __MAX(a,b) ((a)>(b)?(a):(b))
#define __MIN(a,b) ((a)<(b)?(a):(b))
#define VLC_UNUSED(x) (void)(x)
#define VLC_TICK_INVALID 0
#define CLOCK_FREQ 1000000
#define VIDEO_ES 1
#define VLC_CODEC_H264 2
#define VLC_FOURCC(a,b,c,d) ((a)|((b)<<8)|((c)<<16)|((d)<<24))
typedef int64_t vlc_tick_t, stime_t;
typedef struct { unsigned i_width, i_height, i_frame_rate, i_frame_rate_base; } video_format_t;
typedef struct { int i_cat, i_codec, i_original_fourcc; video_format_t video; } es_format_t;
typedef struct { uint64_t i_first_dts; unsigned i_entries_dts, i_entries_pts;
    uint32_t *p_sample_count_dts, *p_sample_delta_dts, *p_sample_count_pts, *p_sample_offset_pts;
    unsigned i_sample_first; } mp4_chunk_t;
typedef struct { int i_entry_count; int64_t i_media_time[1];
    int i_media_rate_integer[1], i_media_rate_fraction[1]; } MP4_Box_data_elst_t;
#define BOXDATA(x) x
typedef struct { mp4_chunk_t *chunk; unsigned i_chunk, i_sample, i_timescale;
    es_format_t fmt; MP4_Box_data_elst_t *p_elst; int i_elst; int64_t i_elst_time; } mp4_track_t;
typedef struct { struct { uint64_t i_timescale; } *p_sys; } demux_t;
typedef __typeof__(*(((demux_t *)0)->p_sys)) demux_sys_t;
static int64_t MP4_rescale(int64_t x, int64_t from, int64_t to) { return x*to/from; }
#define MP4_rescale_mtime(x,ts) MP4_rescale(x,ts,CLOCK_FREQ)
''' + extract(mp4, 'static stime_t MP4_ChunkGetSampleDTS(', 'static inline mtime_t MP4_GetSamplesDuration') + r'''
typedef struct { int i_pitch,i_lines; } plane_t;
typedef struct { vlc_tick_t date, media_pts; void *context; int i_planes; plane_t p[1];
    video_format_t format; unsigned id; } picture_t;
static void picture_Release(picture_t *p) { free(p); }
#define picture_NewFromFormat(fmt) calloc(1,sizeof(picture_t))
#define video_format_IsSimilar(a,b) (!memcmp(a,b,sizeof(*(a))))
#define picture_Copy(dst,src) (*(dst)=*(src))
typedef struct { unsigned id; } vout_thread_t;
static bool vout_DisplayCachedPicture(vout_thread_t *v, picture_t *pic) {
    v->id = pic->id; return true;
}
#define vout_StepDvdPicture(...) false
#define vout_StepReadyPicture(...) false
#define vlc_mutex_lock(x) ((void)0)
#define vlc_mutex_unlock(x) ((void)0)
#define vlc_fifo_Lock(x) ((void)0)
#define vlc_fifo_Unlock(x) ((void)0)
''' + extract(decoder, '#define FRAME_STEP_CACHE_COUNT', '#ifdef __APPLE__') + extract(
    decoder, '#ifdef MAC_AVC_HISTORY\n# define FRAME_HISTORY_COUNT', 'struct decoder_owner_sys_t') + r'''
typedef struct {
    bool keep_step_history, paused, flushing, step_canceled;
    vlc_tick_t step_last_decoded_pts, step_boundary, queued_video_pts;
    unsigned step_cache_count;
    size_t step_cache_bytes;
    frame_step_cache_entry_t step_cache[FRAME_HISTORY_COUNT];
    vout_thread_t *p_vout;
} decoder_owner_sys_t;
typedef struct { decoder_owner_sys_t *p_owner; } decoder_t;
''' + extract(decoder, 'static bool MacAVCHistoryFormat(', '#endif') + extract(
    decoder, 'static void DecoderClearFrameCache(', 'static int DecoderPlayVideo(') + extract(
    decoder, 'bool input_DecoderStepBuffered(', 'void input_DecoderCancelFramePreview(') + r'''
int main(void) {
    enum { N=488, D=512, TS=15360 };
    uint32_t count=N, duration=D, lengths[N], offsets[N];
    uint32_t order[N]={0};
    for (unsigned i=0; i<N; ++i) {
        unsigned k;
        assert(scanf("%u",&k) == 1 && k<N);
        order[i]=k;
        assert(k+2>=i);
        offsets[i]=(k+2-i)*D;
        lengths[i]=1;
    }
    mp4_chunk_t ck={0,1,N,&count,&duration,lengths,offsets,0};
    MP4_Box_data_elst_t edit={1,{2*D},{1},{0}};
    demux_sys_t sys={1000};
    demux_t dm={&sys};
    mp4_track_t t={.chunk=&ck,.p_elst=&edit,.i_timescale=TS,
        .fmt={VIDEO_ES,VLC_CODEC_H264,VLC_FOURCC('a','v','c','1'),{480,854,30,1}}};
    assert(MacAVCHistoryFormat(&t.fmt));
    es_format_t large = t.fmt;
    large.video.i_width=3840; large.video.i_height=2160;
    assert(!MacAVCHistoryFormat(&large));
    int64_t pts[N]={0};
    for(unsigned i=0;i<N;i++) {
        t.i_sample=i;
        vlc_tick_t delta;
        assert(MP4_TrackGetPTSDelta(&dm,&t,&delta));
        int64_t stamp=MP4_TrackGetDTS(&dm,&t)+delta;
        assert(llabs(stamp-(int64_t)order[i]*CLOCK_FREQ/30)<=1);
        pts[order[i]]=1+stamp;
    }
    vout_thread_t vout={0};
    decoder_owner_sys_t state={.p_vout=&vout,.keep_step_history=true,.paused=true};
    decoder_t dec={&state};
    bool ready=false, need=false;
    unsigned refills=0;
    for (unsigned end=N-1; end>0;) {
        DecoderClearFrameCache(&state);
        state.step_boundary=refills ? pts[end] : VLC_TICK_INVALID;
        for(unsigned i=end/150*150-(end%150==0 ? 150 : 0);i<=end;i++) {
            picture_t pic={.date=pts[i],.id=i,.format=t.fmt.video,.i_planes=1,.p={{720,864}}};
            DecoderCacheFrame(&state,&pic);
            assert(state.step_cache_count<=64 && state.step_cache_bytes<=64*1024*1024);
        }
        unsigned prev=end;
        while (end && input_DecoderStepBuffered(&dec,pts[end],true,&ready,false,&need,false)) {
            assert(vout.id==end-1);
            if(end==prev) {
                assert(input_DecoderStepBuffered(&dec,pts[end-1],false,&ready,false,&need,false));
                assert(vout.id==end);
                assert(input_DecoderStepBuffered(&dec,pts[end],true,&ready,false,&need,false));
                assert(vout.id==end-1);
            }
            --end;
        }
        assert(prev>end);
        ++refills;
    }
    DecoderClearFrameCache(&state);
    printf("PASS: 488 ordered AVC timestamps, 487 reverse steps, direction changes and %u history fills\n",refills);
}
'''

def synthetic():
    # Reference picture followed by B-pyramid coding order within closed GOPs.
    for start in range(0, 488, 150):
        yield start
        prev = start
        while prev < min(start + 149, 487):
            nxt = min(prev + 4, start + 149, 487)
            yield nxt
            if nxt - prev == 4:
                yield from [prev + 2, prev + 1, prev + 3]
            else:
                yield from range(prev + 1, nxt)
            prev = nxt


order = sys.stdin.read() if '--stdin' in sys.argv else ' '.join(map(str, synthetic()))
with tempfile.TemporaryDirectory() as tmp:
    src = Path(tmp) / 'history.c'
    src.write_text(source)
    exe = src.with_suffix('')
    subprocess.run(['cc', '-std=gnu11', '-DMAC_AVC_HISTORY', '-O2', str(src), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], input=order, text=True, timeout=12, check=True)
