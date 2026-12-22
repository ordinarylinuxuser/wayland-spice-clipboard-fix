/*
 * LD_PRELOAD shim: stop spice-vdagent from sharing the PRIMARY selection.
 *
 * spice-vdagent shares both CLIPBOARD (explicit copy) and PRIMARY (any
 * highlighted text) with the SPICE client and has no option to turn PRIMARY
 * off. When the host echoes PRIMARY back as CLIPBOARD, highlighting text in an
 * X11 app overwrites the guest clipboard.
 *
 * The agent reaches both selections through gtk_clipboard_get(). Handing it an
 * unused selection in place of PRIMARY leaves its bookkeeping intact while it
 * never sees, or sets, the real one.
 *
 * GTK types are opaque pointers here so the build needs no GTK headers.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>

#define GDK_SELECTION_PRIMARY ((void *)1) /* GDK_SELECTION_PRIMARY, gdkselection.h */

/* Child processes (e.g. a file manager opened after a file transfer) need the
 * real PRIMARY selection, so do not let them inherit the shim. */
__attribute__((constructor)) static void drop_preload(void)
{
    unsetenv("LD_PRELOAD");
}

void *gtk_clipboard_get(void *selection)
{
    static void *(*real_get)(void *);
    static void *(*intern)(const char *);

    if (!real_get) {
        real_get = dlsym(RTLD_NEXT, "gtk_clipboard_get");
        intern = dlsym(RTLD_NEXT, "gdk_atom_intern_static_string");
        if (!real_get || !intern) {
            fprintf(stderr, "vdagent-no-primary: GTK symbols not found\n");
            abort();
        }
    }

    if (selection == GDK_SELECTION_PRIMARY)
        selection = intern("_SPICE_VDAGENT_UNUSED_PRIMARY");
    return real_get(selection);
}
