/* A virtual Mac can report an accelerated display without offering either
 * accelerated pixel format VLC uses. Probe each one before testing output. */
#define GL_SILENCE_DEPRECATION
#import <Cocoa/Cocoa.h>
#import <OpenGL/OpenGL.h>
#include <stdio.h>

static int layer(int depth, int accelerated)
{
    CGLPixelFormatAttribute attrs[] = {
        kCGLPFAAllowOfflineRenderers, kCGLPFADoubleBuffer,
        kCGLPFAColorSize, 24, kCGLPFAAlphaSize, 8, kCGLPFADepthSize, depth,
        kCGLPFASupportsAutomaticGraphicsSwitching,
        accelerated ? kCGLPFAAccelerated : 0, kCGLPFANoRecovery, 0
    };
    CGLPixelFormatObj fmt = NULL;
    CGLContextObj ctx = NULL;
    GLint count = 0;
    CGLError status = CGLChoosePixelFormat(attrs, &fmt, &count);
    if (fmt && !status) status = CGLCreateContext(fmt, NULL, &ctx);
    int ok = !status && ctx != NULL;
    if (ctx) CGLDestroyContext(ctx);
    if (fmt) CGLDestroyPixelFormat(fmt);
    return ok;
}

static int view(int depth, int accelerated)
{
    NSOpenGLPixelFormatAttribute attrs[] = {
        NSOpenGLPFADoubleBuffer, NSOpenGLPFAColorSize, 24, NSOpenGLPFAAlphaSize, 8,
        NSOpenGLPFADepthSize, depth, NSOpenGLPFAWindow, NSOpenGLPFAAllowOfflineRenderers,
        accelerated ? NSOpenGLPFAAccelerated : 0, NSOpenGLPFANoRecovery, 0
    };
    NSOpenGLPixelFormat *fmt = [[NSOpenGLPixelFormat alloc] initWithAttributes:attrs];
    return fmt && [[NSOpenGLContext alloc] initWithFormat:fmt shareContext:nil] != nil;
}

int main(void)
{
    @autoreleasepool {
        [NSApplication sharedApplication];
        printf("layer=%d view=%d old_layer=%d old_view=%d soft_layer=%d soft_view=%d\n",
               layer(0, 1), view(0, 1), layer(24, 1), view(24, 1), layer(0, 0), view(0, 0));
    }
}
