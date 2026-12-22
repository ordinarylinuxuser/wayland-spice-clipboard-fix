/*
 * x11-offer: own the X11 clipboard with several formats at once.
 *
 *   x11-offer TARGET=FILE [TARGET=FILE ...]
 *
 * xclip can offer only one format. KWin mirrors the X11 clipboard back to
 * Wayland, so publishing with xclip strips HTML, copied files and so on from
 * the guest's own clipboard.
 *
 * TARGET "text" stands for all the usual plain text targets. The files are read
 * before returning. Exits 0 once the clipboard is owned; a background process
 * serves it until another program takes the clipboard.
 */
#include <gtk/gtk.h>
#include <string.h>
#include <unistd.h>

typedef struct {
    gchar *data;
    gsize len;
    gboolean text;
} Format;

static void serve(GtkClipboard *clipboard, GtkSelectionData *out, guint info, gpointer formats)
{
    Format *f = &((Format *)formats)[info];

    (void)clipboard;
    /* Not gtk_selection_data_set_text(): it would alter line endings. */
    gtk_selection_data_set(out, gtk_selection_data_get_target(out), 8, (guchar *)f->data, f->len);
}

static void lost(GtkClipboard *clipboard, gpointer formats)
{
    (void)clipboard;
    (void)formats;
    gtk_main_quit();
}

static int own_clipboard(int argc, char **argv, int ready_fd)
{
    static const char *const text_targets[] = {"UTF8_STRING", "text/plain;charset=utf-8",
                                               "STRING", "TEXT", "text/plain"};
    Format *formats = g_new0(Format, argc);
    GtkTargetList *list = gtk_target_list_new(NULL, 0);
    GtkTargetEntry *entries;
    gint count;

    for (int i = 1; i < argc; i++) {
        char *file = strrchr(argv[i], '='); /* a target may contain '=', our paths do not */
        GError *error = NULL;

        if (!file) {
            g_printerr("x11-offer: expected TARGET=FILE, got %s\n", argv[i]);
            return 1;
        }
        *file++ = '\0';
        if (!g_file_get_contents(file, &formats[i].data, &formats[i].len, &error)) {
            g_printerr("x11-offer: %s\n", error->message);
            return 1;
        }
        if (strcmp(argv[i], "text") == 0) {
            for (gsize t = 0; t < G_N_ELEMENTS(text_targets); t++)
                gtk_target_list_add(list, gdk_atom_intern(text_targets[t], FALSE), 0, i);
        } else {
            gtk_target_list_add(list, gdk_atom_intern(argv[i], FALSE), 0, i);
        }
    }

    entries = gtk_target_table_new_from_list(list, &count);
    if (!gtk_clipboard_set_with_data(gtk_clipboard_get(GDK_SELECTION_CLIPBOARD), entries, count,
                                     serve, lost, formats)) {
        g_printerr("x11-offer: could not take the clipboard\n");
        return 1;
    }
    gdk_display_sync(gdk_display_get_default());
    if (write(ready_fd, "", 1) != 1)
        return 1;
    close(ready_fd);

    gtk_main();
    return 0;
}

int main(int argc, char **argv)
{
    int fds[2];
    char byte;
    pid_t child;

    if (argc < 2) {
        g_printerr("usage: x11-offer TARGET=FILE [TARGET=FILE ...]\n");
        return 2;
    }
    if (pipe(fds) != 0)
        return 1;

    /* Fork before GTK opens the display: the connection cannot be shared. */
    child = fork();
    if (child < 0)
        return 1;
    if (child > 0) {
        close(fds[1]);
        return read(fds[0], &byte, 1) == 1 ? 0 : 1;
    }
    close(fds[0]);
    gdk_set_allowed_backends("x11");
    if (!gtk_init_check(NULL, NULL)) {
        g_printerr("x11-offer: can't open display\n");
        return 1;
    }
    return own_clipboard(argc, argv, fds[1]);
}
