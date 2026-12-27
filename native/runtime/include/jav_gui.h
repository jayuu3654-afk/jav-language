#ifndef JAV_GUI_H
#define JAV_GUI_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/*
 * Backend-Independent Native GUI VTable (JAV v1.4.0, ABI v9)
 *
 * Isolates all toolkit-specific code (Qt6, future GTK4/SDL3/Win32/Cocoa)
 * behind opaque `void*` handles and plain C function pointers.
 * Zero Qt/GTK/SDL headers are exposed to core JAV runtime or user code.
 */

#define JAV_GUI_BACKEND_ABI 1

/* Widget kinds */
#define JAV_GUI_W_LABEL      1
#define JAV_GUI_W_BUTTON     2
#define JAV_GUI_W_INPUT      3
#define JAV_GUI_W_TEXTAREA   4
#define JAV_GUI_W_CHECKBOX   5
#define JAV_GUI_W_RADIO      6
#define JAV_GUI_W_DROPDOWN   7
#define JAV_GUI_W_SLIDER     8
#define JAV_GUI_W_PROGRESS   9
#define JAV_GUI_W_IMAGE      10
#define JAV_GUI_W_SCROLL     11
#define JAV_GUI_W_LIST       12
#define JAV_GUI_W_TABLE      13
#define JAV_GUI_W_SEPARATOR  14
#define JAV_GUI_W_TABS       15
#define JAV_GUI_W_MENU       16
#define JAV_GUI_W_TOOLBAR    17
#define JAV_GUI_W_CANVAS     18
#define JAV_GUI_W_CONTAINER  19

/* Layout kinds */
#define JAV_GUI_L_VERTICAL   1
#define JAV_GUI_L_HORIZONTAL 2
#define JAV_GUI_L_GRID       3
#define JAV_GUI_L_FIXED      4

/* Event kinds */
#define JAV_GUI_EV_CLICK         1
#define JAV_GUI_EV_CHANGE        2
#define JAV_GUI_EV_KEY_PRESS     3
#define JAV_GUI_EV_KEY_RELEASE   4
#define JAV_GUI_EV_MOUSE_PRESS   5
#define JAV_GUI_EV_MOUSE_RELEASE 6
#define JAV_GUI_EV_MOUSE_MOVE    7
#define JAV_GUI_EV_CLOSE         8
#define JAV_GUI_EV_RESIZE        9
#define JAV_GUI_EV_FOCUS         10
#define JAV_GUI_EV_BLUR          11
#define JAV_GUI_EV_SHORTCUT      12

/* Backend -> jav_gui.c event callback trampoline */
typedef void (*JavGuiEventTrampoline)(
    void *user_ctx,
    int event_kind,
    int64_t a0,
    int64_t a1,
    const char *s0
);

typedef void (*JavGuiDispatchTrampoline)(void *user_ctx);

typedef struct JavGuiBackend {
    int32_t abi_version;
    const char *name;        /* e.g. "qt6" */
    const char *version;     /* e.g. "6.8.2" */

    /* App lifecycle */
    int  (*init)(void);
    void (*shutdown)(void);
    int  (*run)(void);
    void (*poll)(int max_ms);
    void (*quit)(void);
    const char *(*platform_name)(void);
    double (*dpi_scale)(void *win_handle);
    int  (*set_theme)(const char *theme_name); /* "light" | "dark" | "system" */

    /* Worker-to-UI thread-safe dispatch */
    int  (*dispatch_async)(JavGuiDispatchTrampoline fn, void *ctx);
    int  (*dispatch_after)(int delay_ms, JavGuiDispatchTrampoline fn, void *ctx);

    /* Window management */
    void *(*window_create)(const char *title, int w, int h, int resizable);
    void  (*window_destroy)(void *win);
    void  (*window_show)(void *win);
    void  (*window_hide)(void *win);
    void  (*window_close)(void *win);
    void  (*window_set_title)(void *win, const char *title);
    const char *(*window_get_title)(void *win);
    void  (*window_resize)(void *win, int w, int h);
    void  (*window_get_size)(void *win, int *out_w, int *out_h);
    void  (*window_set_min_size)(void *win, int w, int h);
    void  (*window_set_max_size)(void *win, int w, int h);
    void  (*window_minimize)(void *win);
    void  (*window_maximize)(void *win);
    void  (*window_restore)(void *win);
    void  (*window_set_fullscreen)(void *win, int enable);
    int   (*window_is_visible)(void *win);
    int   (*window_set_icon)(void *win, const char *path);
    void  (*window_set_content_widget)(void *win, void *widget);
    void  (*window_set_content_layout)(void *win, void *layout_container);
    void  (*window_set_event_cb)(void *win, int event_kind, JavGuiEventTrampoline cb, void *ctx);
    void  (*window_add_shortcut)(void *win, const char *key_seq, JavGuiEventTrampoline cb, void *ctx);
    void  (*window_add_menu)(void *win, void *menu_widget);
    void  (*window_add_toolbar)(void *win, void *toolbar_widget);

    /* Widgets */
    void *(*widget_create)(int widget_kind, const char *text_or_path);
    void  (*widget_destroy)(void *w);
    void  (*widget_set_text)(void *w, const char *text);
    char *(*widget_get_text)(void *w); /* caller frees via free_str */
    void  (*free_str)(char *s);
    void  (*widget_set_enabled)(void *w, int enabled);
    int   (*widget_is_enabled)(void *w);
    void  (*widget_set_visible)(void *w, int visible);
    void  (*widget_set_checked)(void *w, int checked);
    int   (*widget_is_checked)(void *w);
    void  (*widget_set_value)(void *w, int val);
    int   (*widget_get_value)(void *w);
    void  (*widget_set_range)(void *w, int min_v, int max_v);
    void  (*widget_set_placeholder)(void *w, const char *text);
    void  (*widget_set_min_size)(void *w, int mw, int mh);
    void  (*widget_set_max_size)(void *w, int mw, int mh);
    void  (*widget_set_tooltip)(void *w, const char *tip);
    void  (*widget_set_focus)(void *w);
    void  (*widget_set_style)(void *w, const char *qss);
    void  (*widget_set_accessible)(void *w, const char *name, const char *desc, const char *role);
    void  (*widget_set_event_cb)(void *w, int event_kind, JavGuiEventTrampoline cb, void *ctx);
    void  (*widget_trigger_click)(void *w); /* programmatic trigger for testing */

    /* Widget-specific operations */
    void  (*widget_add_item)(void *w, const char *item);
    void  (*widget_clear_items)(void *w);
    int   (*widget_item_count)(void *w);
    void  (*widget_set_selected_index)(void *w, int idx);
    int   (*widget_get_selected_index)(void *w);
    void  (*table_set_size)(void *w, int rows, int cols);
    void  (*table_set_header)(void *w, int col, const char *text);
    void  (*table_set_cell)(void *w, int row, int col, const char *text);
    char *(*table_get_cell)(void *w, int row, int col);
    int   (*image_load)(void *w, const char *path);
    void  (*scroll_set_child)(void *scroll_w, void *child_w);
    void  (*tabs_add_tab)(void *tabs_w, const char *title, void *child_w);
    void  (*menu_add_action)(void *menu_w, const char *title, const char *shortcut, JavGuiEventTrampoline cb, void *ctx);
    void  (*toolbar_add_action)(void *tb_w, const char *title, JavGuiEventTrampoline cb, void *ctx);
    void  (*set_tab_order)(void *first_w, void *second_w);

    /* Layouts (wrapped in a container QWidget* internally so any layout can nest cleanly) */
    void *(*layout_create)(int layout_kind, int spacing, int padding);
    void  (*layout_destroy)(void *l);
    void  (*layout_add_widget)(void *l, void *w, int stretch, int align_flag);
    void  (*layout_add_layout)(void *l, void *child_l, int stretch);
    void  (*layout_add_grid)(void *l, void *w, int row, int col, int row_span, int col_span);
    void  (*layout_place_fixed)(void *l, void *w, int x, int y, int width, int height);
    void  (*layout_set_margins)(void *l, int left, int top, int right, int bottom);
    void  (*layout_set_spacing)(void *l, int spacing);
    void *(*layout_container_widget)(void *l);

    /* Drawing Canvas (2D vector graphics + offscreen PNG export) */
    void *(*canvas_create)(int w, int h);
    void  (*canvas_clear)(void *c, const char *color);
    void  (*canvas_draw_line)(void *c, double x1, double y1, double x2, double y2, const char *color, double width);
    void  (*canvas_draw_rect)(void *c, double x, double y, double w, double h, const char *fill, const char *stroke, double stroke_w);
    void  (*canvas_draw_rounded_rect)(void *c, double x, double y, double w, double h, double rx, double ry, const char *fill, const char *stroke, double stroke_w);
    void  (*canvas_draw_circle)(void *c, double cx, double cy, double r, const char *fill, const char *stroke, double stroke_w);
    void  (*canvas_draw_text)(void *c, const char *text, double x, double y, const char *color, double size);
    int   (*canvas_draw_image)(void *c, const char *path, double x, double y, double w, double h);
    void  (*canvas_save)(void *c);
    void  (*canvas_restore)(void *c);
    void  (*canvas_translate)(void *c, double dx, double dy);
    void  (*canvas_rotate)(void *c, double deg);
    void  (*canvas_scale)(void *c, double sx, double sy);
    void  (*canvas_clip_rect)(void *c, double x, double y, double w, double h);
    int   (*canvas_render_png)(void *c, const char *path);

    /* Dialogs, Clipboard & Desktop Notifications */
    char *(*dialog_open_file)(void *parent_win, const char *title, const char *filter);
    char *(*dialog_save_file)(void *parent_win, const char *title, const char *filter);
    char *(*dialog_pick_dir)(void *parent_win, const char *title);
    void  (*dialog_message)(void *parent_win, const char *title, const char *text);
    int   (*dialog_confirm)(void *parent_win, const char *title, const char *text);
    void  (*clipboard_set)(const char *text);
    char *(*clipboard_get)(void);
    int   (*notify)(const char *title, const char *body);
} JavGuiBackend;

/* Exported symbol implemented by backend shared libraries (e.g. libjav_gui_qt6.so) */
const JavGuiBackend *jav_gui_backend_table(void);

#ifdef __cplusplus
}
#endif

#endif
