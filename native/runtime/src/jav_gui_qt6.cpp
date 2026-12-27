#include "jav_gui.h"

#include <QAction>
#include <QApplication>
#include <QCheckBox>
#include <QClipboard>
#include <QColor>
#include <QComboBox>
#include <QCoreApplication>
#include <QEvent>
#include <QFileDialog>
#include <QFocusEvent>
#include <QFont>
#include <QFrame>
#include <QGridLayout>
#include <QHBoxLayout>
#include <QHeaderView>
#include <QIcon>
#include <QImage>
#include <QKeyEvent>
#include <QKeySequence>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QMainWindow>
#include <QMenu>
#include <QMenuBar>
#include <QMessageBox>
#include <QMetaObject>
#include <QMouseEvent>
#include <QPainter>
#include <QPalette>
#include <QPixmap>
#include <QPlainTextEdit>
#include <QProcess>
#include <QProgressBar>
#include <QPushButton>
#include <QRadioButton>
#include <QResizeEvent>
#include <QScrollArea>
#include <QShortcut>
#include <QSlider>
#include <QStandardPaths>
#include <QString>
#include <QStyleFactory>
#include <QTabWidget>
#include <QTableWidget>
#include <QTimer>
#include <QToolBar>
#include <QVBoxLayout>
#include <QWidget>

#include <cstdlib>
#include <cstring>
#include <functional>
#include <map>
#include <memory>
#include <string>
#include <unordered_set>
#include <vector>

namespace {

struct CallbackSlot {
    JavGuiEventTrampoline cb = nullptr;
    void *ctx = nullptr;
};

static char *dup_qstr(const QString &s) {
    QByteArray utf8 = s.toUtf8();
    char *out = static_cast<char *>(std::malloc(static_cast<size_t>(utf8.size()) + 1));
    if (!out) return nullptr;
    std::memcpy(out, utf8.constData(), static_cast<size_t>(utf8.size()));
    out[utf8.size()] = '\0';
    return out;
}

class JavQtWindow : public QMainWindow {
public:
    std::map<int, CallbackSlot> callbacks;
    std::string cached_title;

    JavQtWindow(const char *title, int w, int h, bool resizable) {
        QString qt = QString::fromUtf8(title ? title : "JAV Application");
        setWindowTitle(qt);
        cached_title = qt.toStdString();
        resize(w > 0 ? w : 800, h > 0 ? h : 600);
        if (!resizable) {
            setFixedSize(w > 0 ? w : 800, h > 0 ? h : 600);
        }
    }

protected:
    void closeEvent(QCloseEvent *ev) override {
        auto it = callbacks.find(JAV_GUI_EV_CLOSE);
        if (it != callbacks.end() && it->second.cb) {
            it->second.cb(it->second.ctx, JAV_GUI_EV_CLOSE, 0, 0, nullptr);
        }
        QMainWindow::closeEvent(ev);
    }

    void resizeEvent(QResizeEvent *ev) override {
        QMainWindow::resizeEvent(ev);
        auto it = callbacks.find(JAV_GUI_EV_RESIZE);
        if (it != callbacks.end() && it->second.cb) {
            it->second.cb(it->second.ctx, JAV_GUI_EV_RESIZE, ev->size().width(), ev->size().height(), nullptr);
        }
    }
};

class JavWidgetFilter : public QObject {
public:
    std::map<int, CallbackSlot> callbacks;

    explicit JavWidgetFilter(QObject *parent = nullptr) : QObject(parent) {}

protected:
    bool eventFilter(QObject *obj, QEvent *ev) override {
        switch (ev->type()) {
            case QEvent::KeyPress: {
                auto it = callbacks.find(JAV_GUI_EV_KEY_PRESS);
                if (it != callbacks.end() && it->second.cb) {
                    auto *ke = static_cast<QKeyEvent *>(ev);
                    it->second.cb(it->second.ctx, JAV_GUI_EV_KEY_PRESS, ke->key(), 0, nullptr);
                }
                break;
            }
            case QEvent::KeyRelease: {
                auto it = callbacks.find(JAV_GUI_EV_KEY_RELEASE);
                if (it != callbacks.end() && it->second.cb) {
                    auto *ke = static_cast<QKeyEvent *>(ev);
                    it->second.cb(it->second.ctx, JAV_GUI_EV_KEY_RELEASE, ke->key(), 0, nullptr);
                }
                break;
            }
            case QEvent::MouseButtonPress: {
                auto it = callbacks.find(JAV_GUI_EV_MOUSE_PRESS);
                if (it != callbacks.end() && it->second.cb) {
                    auto *me = static_cast<QMouseEvent *>(ev);
                    it->second.cb(it->second.ctx, JAV_GUI_EV_MOUSE_PRESS,
                                  static_cast<int64_t>(me->position().x()),
                                  static_cast<int64_t>(me->position().y()), nullptr);
                }
                break;
            }
            case QEvent::MouseButtonRelease: {
                auto it = callbacks.find(JAV_GUI_EV_MOUSE_RELEASE);
                if (it != callbacks.end() && it->second.cb) {
                    auto *me = static_cast<QMouseEvent *>(ev);
                    it->second.cb(it->second.ctx, JAV_GUI_EV_MOUSE_RELEASE,
                                  static_cast<int64_t>(me->position().x()),
                                  static_cast<int64_t>(me->position().y()), nullptr);
                }
                break;
            }
            case QEvent::FocusIn: {
                auto it = callbacks.find(JAV_GUI_EV_FOCUS);
                if (it != callbacks.end() && it->second.cb) {
                    it->second.cb(it->second.ctx, JAV_GUI_EV_FOCUS, 0, 0, nullptr);
                }
                break;
            }
            case QEvent::FocusOut: {
                auto it = callbacks.find(JAV_GUI_EV_BLUR);
                if (it != callbacks.end() && it->second.cb) {
                    it->second.cb(it->second.ctx, JAV_GUI_EV_BLUR, 0, 0, nullptr);
                }
                break;
            }
            default:
                break;
        }
        return QObject::eventFilter(obj, ev);
    }
};

static std::map<QWidget *, JavWidgetFilter *> g_filters;
static std::unordered_set<void *> g_live_widgets;
static std::unordered_set<void *> g_live_containers;

static QWidget *track_widget(QWidget *w) {
    if (!w) return nullptr;
    g_live_widgets.insert(w);
    QObject::connect(w, &QObject::destroyed, [w]() { g_live_widgets.erase(w); });
    return w;
}

static JavWidgetFilter *get_filter(QWidget *w) {
    auto it = g_filters.find(w);
    if (it != g_filters.end()) return it->second;
    auto *f = new JavWidgetFilter(w);
    f->setObjectName("__jav_ev_filter");
    w->installEventFilter(f);
    g_filters[w] = f;
    QObject::connect(w, &QObject::destroyed, [w]() { g_filters.erase(w); });
    return f;
}

struct JavQtLayoutBox {
    int kind = JAV_GUI_L_VERTICAL;
    QWidget *container = nullptr;
    QLayout *layout = nullptr;
};

struct DrawCmd {
    enum Kind {
        CLEAR, LINE, RECT, ROUNDED_RECT, CIRCLE, TEXT, IMAGE,
        SAVE, RESTORE, TRANSLATE, ROTATE, SCALE, CLIP
    } kind;
    double a = 0, b = 0, c = 0, d = 0, e = 0, f = 0;
    QString color;
    QString stroke;
    QString text;
};

class JavQtCanvas : public QWidget {
public:
    std::vector<DrawCmd> cmds;
    QString bg = "#ffffff";

    JavQtCanvas(int w, int h) {
        setMinimumSize(w, h);
        resize(w, h);
    }

    void paint_all(QPainter &p) const {
        p.setRenderHint(QPainter::Antialiasing, true);
        p.fillRect(rect(), QColor(bg));
        for (const auto &cmd : cmds) {
            switch (cmd.kind) {
                case DrawCmd::CLEAR:
                    p.fillRect(rect(), QColor(cmd.color));
                    break;
                case DrawCmd::LINE: {
                    QPen pen(QColor(cmd.color));
                    pen.setWidthF(cmd.e > 0 ? cmd.e : 1.0);
                    p.setPen(pen);
                    p.drawLine(QPointF(cmd.a, cmd.b), QPointF(cmd.c, cmd.d));
                    break;
                }
                case DrawCmd::RECT: {
                    if (!cmd.color.isEmpty()) p.setBrush(QColor(cmd.color));
                    else p.setBrush(Qt::NoBrush);
                    if (!cmd.stroke.isEmpty()) p.setPen(QPen(QColor(cmd.stroke), cmd.e > 0 ? cmd.e : 1.0));
                    else p.setPen(Qt::NoPen);
                    p.drawRect(QRectF(cmd.a, cmd.b, cmd.c, cmd.d));
                    break;
                }
                case DrawCmd::ROUNDED_RECT: {
                    if (!cmd.color.isEmpty()) p.setBrush(QColor(cmd.color));
                    else p.setBrush(Qt::NoBrush);
                    if (!cmd.stroke.isEmpty()) p.setPen(QPen(QColor(cmd.stroke), cmd.f > 0 ? cmd.f : 1.0));
                    else p.setPen(Qt::NoPen);
                    p.drawRoundedRect(QRectF(cmd.a, cmd.b, cmd.c, cmd.d), cmd.e, cmd.e);
                    break;
                }
                case DrawCmd::CIRCLE: {
                    if (!cmd.color.isEmpty()) p.setBrush(QColor(cmd.color));
                    else p.setBrush(Qt::NoBrush);
                    if (!cmd.stroke.isEmpty()) p.setPen(QPen(QColor(cmd.stroke), cmd.d > 0 ? cmd.d : 1.0));
                    else p.setPen(Qt::NoPen);
                    p.drawEllipse(QPointF(cmd.a, cmd.b), cmd.c, cmd.c);
                    break;
                }
                case DrawCmd::TEXT: {
                    p.setPen(QColor(cmd.color));
                    QFont fnt = p.font();
                    fnt.setPointSizeF(cmd.c > 0 ? cmd.c : 14.0);
                    p.setFont(fnt);
                    p.drawText(QPointF(cmd.a, cmd.b), cmd.text);
                    break;
                }
                case DrawCmd::IMAGE: {
                    QPixmap pm(cmd.text);
                    if (!pm.isNull()) {
                        p.drawPixmap(QRectF(cmd.a, cmd.b, cmd.c, cmd.d), pm, pm.rect());
                    }
                    break;
                }
                case DrawCmd::SAVE: p.save(); break;
                case DrawCmd::RESTORE: p.restore(); break;
                case DrawCmd::TRANSLATE: p.translate(cmd.a, cmd.b); break;
                case DrawCmd::ROTATE: p.rotate(cmd.a); break;
                case DrawCmd::SCALE: p.scale(cmd.a, cmd.b); break;
                case DrawCmd::CLIP: p.setClipRect(QRectF(cmd.a, cmd.b, cmd.c, cmd.d)); break;
            }
        }
    }

protected:
    void paintEvent(QPaintEvent *) override {
        QPainter p(this);
        paint_all(p);
    }
};

/* Global Qt application state */
static int g_argc = 1;
static char g_arg0[] = "jav-gui";
static char *g_argv[] = { g_arg0, nullptr };
static QApplication *g_app = nullptr;
static bool g_owns_app = false;

static int qt_init() {
    if (!g_app) {
        if (auto *existing = qobject_cast<QApplication *>(QCoreApplication::instance())) {
            g_app = existing;
            g_owns_app = false;
        } else {
            g_app = new QApplication(g_argc, g_argv);
            g_app->setApplicationName("JAV Desktop App");
            g_owns_app = true;
        }
    }
    return g_app ? 0 : -1;
}

static void qt_shutdown() {
    if (g_app) {
        g_app->processEvents();
        if (g_owns_app) {
            delete g_app;
        }
        g_app = nullptr;
        g_owns_app = false;
    }
}

static int qt_run() {
    return g_app ? g_app->exec() : -1;
}

static void qt_poll(int max_ms) {
    if (g_app) {
        g_app->processEvents(QEventLoop::AllEvents, max_ms >= 0 ? max_ms : 10);
    }
}

static void qt_quit() {
    if (g_app) {
        g_app->quit();
    }
}

static const char *qt_platform_name() {
    static std::string pname;
    if (g_app) pname = QGuiApplication::platformName().toStdString();
    else pname = "uninitialized";
    return pname.c_str();
}

static double qt_dpi_scale(void *win) {
    if (win) return static_cast<QWidget *>(win)->devicePixelRatioF();
    return g_app ? g_app->devicePixelRatio() : 1.0;
}

static int qt_set_theme(const char *theme_name) {
    if (!g_app || !theme_name) return 0;
    std::string t(theme_name);
    if (t == "dark") {
        g_app->setStyle(QStyleFactory::create("Fusion"));
        QPalette pal;
        pal.setColor(QPalette::Window, QColor(32, 34, 40));
        pal.setColor(QPalette::WindowText, QColor(235, 238, 244));
        pal.setColor(QPalette::Base, QColor(24, 26, 31));
        pal.setColor(QPalette::AlternateBase, QColor(38, 41, 48));
        pal.setColor(QPalette::Text, QColor(235, 238, 244));
        pal.setColor(QPalette::Button, QColor(48, 52, 62));
        pal.setColor(QPalette::ButtonText, QColor(235, 238, 244));
        pal.setColor(QPalette::Highlight, QColor(64, 128, 255));
        pal.setColor(QPalette::HighlightedText, Qt::white);
        g_app->setPalette(pal);
        return 1;
    }
    if (t == "light") {
        g_app->setStyle(QStyleFactory::create("Fusion"));
        QPalette pal;
        pal.setColor(QPalette::Window, QColor(246, 247, 250));
        pal.setColor(QPalette::WindowText, QColor(24, 26, 32));
        pal.setColor(QPalette::Base, Qt::white);
        pal.setColor(QPalette::Text, QColor(24, 26, 32));
        pal.setColor(QPalette::Button, QColor(232, 235, 242));
        pal.setColor(QPalette::ButtonText, QColor(24, 26, 32));
        pal.setColor(QPalette::Highlight, QColor(51, 102, 255));
        pal.setColor(QPalette::HighlightedText, Qt::white);
        g_app->setPalette(pal);
        return 1;
    }
    g_app->setPalette(g_app->style()->standardPalette());
    return 1;
}

static int qt_dispatch_async(JavGuiDispatchTrampoline fn, void *ctx) {
    if (!g_app || !fn) return 0;
    QMetaObject::invokeMethod(g_app, [fn, ctx]() { fn(ctx); }, Qt::QueuedConnection);
    return 1;
}

static int qt_dispatch_after(int delay_ms, JavGuiDispatchTrampoline fn, void *ctx) {
    if (!g_app || !fn) return 0;
    QMetaObject::invokeMethod(g_app, [delay_ms, fn, ctx]() {
        QTimer::singleShot(delay_ms, g_app, [fn, ctx]() { fn(ctx); });
    }, Qt::QueuedConnection);
    return 1;
}

/* Windows */
static void *qt_win_create(const char *title, int w, int h, int resizable) {
    return new JavQtWindow(title, w, h, resizable != 0);
}
static void qt_win_destroy(void *win) { delete static_cast<JavQtWindow *>(win); }
static void qt_win_show(void *win) { static_cast<JavQtWindow *>(win)->show(); }
static void qt_win_hide(void *win) { static_cast<JavQtWindow *>(win)->hide(); }
static void qt_win_close(void *win) { static_cast<JavQtWindow *>(win)->close(); }
static void qt_win_set_title(void *win, const char *t) {
    auto *w = static_cast<JavQtWindow *>(win);
    QString qt = QString::fromUtf8(t ? t : "");
    w->setWindowTitle(qt);
    w->cached_title = qt.toStdString();
}
static const char *qt_win_get_title(void *win) { return static_cast<JavQtWindow *>(win)->cached_title.c_str(); }
static void qt_win_resize(void *win, int w, int h) { static_cast<JavQtWindow *>(win)->resize(w, h); }
static void qt_win_get_size(void *win, int *ow, int *oh) {
    auto sz = static_cast<JavQtWindow *>(win)->size();
    if (ow) *ow = sz.width();
    if (oh) *oh = sz.height();
}
static void qt_win_set_min(void *win, int w, int h) { static_cast<JavQtWindow *>(win)->setMinimumSize(w, h); }
static void qt_win_set_max(void *win, int w, int h) { static_cast<JavQtWindow *>(win)->setMaximumSize(w, h); }
static void qt_win_min(void *win) { static_cast<JavQtWindow *>(win)->showMinimized(); }
static void qt_win_max(void *win) { static_cast<JavQtWindow *>(win)->showMaximized(); }
static void qt_win_restore(void *win) { static_cast<JavQtWindow *>(win)->showNormal(); }
static void qt_win_fullscreen(void *win, int en) {
    auto *w = static_cast<JavQtWindow *>(win);
    if (en) w->showFullScreen();
    else w->showNormal();
}
static int qt_win_is_visible(void *win) { return static_cast<JavQtWindow *>(win)->isVisible() ? 1 : 0; }
static int qt_win_set_icon(void *win, const char *path) {
    QIcon ic(QString::fromUtf8(path ? path : ""));
    if (ic.isNull()) return 0;
    static_cast<JavQtWindow *>(win)->setWindowIcon(ic);
    return 1;
}
static void qt_win_set_content_w(void *win, void *w) {
    static_cast<JavQtWindow *>(win)->setCentralWidget(static_cast<QWidget *>(w));
}
static void qt_win_set_content_l(void *win, void *l) {
    static_cast<JavQtWindow *>(win)->setCentralWidget(static_cast<JavQtLayoutBox *>(l)->container);
}
static void qt_win_set_cb(void *win, int ev, JavGuiEventTrampoline cb, void *ctx) {
    static_cast<JavQtWindow *>(win)->callbacks[ev] = { cb, ctx };
}
static void qt_win_add_shortcut(void *win, const char *seq, JavGuiEventTrampoline cb, void *ctx) {
    auto *w = static_cast<JavQtWindow *>(win);
    auto *sc = new QShortcut(QKeySequence(QString::fromUtf8(seq ? seq : "")), w);
    QObject::connect(sc, &QShortcut::activated, [cb, ctx]() {
        if (cb) cb(ctx, JAV_GUI_EV_SHORTCUT, 0, 0, nullptr);
    });
}
static void qt_win_add_menu(void *win, void *menu_w) {
    auto *w = static_cast<JavQtWindow *>(win);
    auto *m = qobject_cast<QMenu *>(static_cast<QWidget *>(menu_w));
    if (m) w->menuBar()->addMenu(m);
}
static void qt_win_add_toolbar(void *win, void *tb_w) {
    auto *w = static_cast<JavQtWindow *>(win);
    auto *tb = qobject_cast<QToolBar *>(static_cast<QWidget *>(tb_w));
    if (tb) w->addToolBar(tb);
}

/* Widgets */
static void *qt_widget_create(int kind, const char *txt) {
    QString qs = QString::fromUtf8(txt ? txt : "");
    switch (kind) {
        case JAV_GUI_W_LABEL: return track_widget(new QLabel(qs));
        case JAV_GUI_W_BUTTON: return track_widget(new QPushButton(qs));
        case JAV_GUI_W_INPUT: {
            auto *le = new QLineEdit();
            le->setPlaceholderText(qs);
            return track_widget(le);
        }
        case JAV_GUI_W_TEXTAREA: {
            auto *te = new QPlainTextEdit();
            te->setPlainText(qs);
            return track_widget(te);
        }
        case JAV_GUI_W_CHECKBOX: return track_widget(new QCheckBox(qs));
        case JAV_GUI_W_RADIO: return track_widget(new QRadioButton(qs));
        case JAV_GUI_W_DROPDOWN: return track_widget(new QComboBox());
        case JAV_GUI_W_SLIDER: {
            auto *sl = new QSlider(Qt::Horizontal);
            sl->setRange(0, 100);
            return track_widget(sl);
        }
        case JAV_GUI_W_PROGRESS: {
            auto *pb = new QProgressBar();
            pb->setRange(0, 100);
            return track_widget(pb);
        }
        case JAV_GUI_W_IMAGE: {
            auto *lb = new QLabel();
            if (!qs.isEmpty()) {
                QPixmap pm(qs);
                if (!pm.isNull()) lb->setPixmap(pm);
            }
            return track_widget(lb);
        }
        case JAV_GUI_W_SCROLL: {
            auto *sa = new QScrollArea();
            sa->setWidgetResizable(true);
            return track_widget(sa);
        }
        case JAV_GUI_W_LIST: return track_widget(new QListWidget());
        case JAV_GUI_W_TABLE: {
            auto *tw = new QTableWidget();
            tw->horizontalHeader()->setStretchLastSection(true);
            return track_widget(tw);
        }
        case JAV_GUI_W_SEPARATOR: {
            auto *fr = new QFrame();
            fr->setFrameShape(qs == "vertical" ? QFrame::VLine : QFrame::HLine);
            fr->setFrameShadow(QFrame::Sunken);
            return track_widget(fr);
        }
        case JAV_GUI_W_TABS: return track_widget(new QTabWidget());
        case JAV_GUI_W_MENU: return track_widget(new QMenu(qs));
        case JAV_GUI_W_TOOLBAR: return track_widget(new QToolBar(qs));
        default: return track_widget(new QWidget());
    }
}

static void qt_widget_destroy(void *w) {
    if (!w || g_live_widgets.find(w) == g_live_widgets.end()) return;
    auto *qw = static_cast<QWidget *>(w);
    if (!qw->parent()) delete qw;
}

static void qt_widget_set_text(void *w, const char *t) {
    QString qs = QString::fromUtf8(t ? t : "");
    auto *qw = static_cast<QWidget *>(w);
    if (auto *o = qobject_cast<QLabel *>(qw)) o->setText(qs);
    else if (auto *o = qobject_cast<QPushButton *>(qw)) o->setText(qs);
    else if (auto *o = qobject_cast<QLineEdit *>(qw)) o->setText(qs);
    else if (auto *o = qobject_cast<QPlainTextEdit *>(qw)) o->setPlainText(qs);
    else if (auto *o = qobject_cast<QCheckBox *>(qw)) o->setText(qs);
    else if (auto *o = qobject_cast<QRadioButton *>(qw)) o->setText(qs);
    else if (auto *o = qobject_cast<QMenu *>(qw)) o->setTitle(qs);
}

static char *qt_widget_get_text(void *w) {
    auto *qw = static_cast<QWidget *>(w);
    if (auto *o = qobject_cast<QLabel *>(qw)) return dup_qstr(o->text());
    if (auto *o = qobject_cast<QPushButton *>(qw)) return dup_qstr(o->text());
    if (auto *o = qobject_cast<QLineEdit *>(qw)) return dup_qstr(o->text());
    if (auto *o = qobject_cast<QPlainTextEdit *>(qw)) return dup_qstr(o->toPlainText());
    if (auto *o = qobject_cast<QCheckBox *>(qw)) return dup_qstr(o->text());
    if (auto *o = qobject_cast<QRadioButton *>(qw)) return dup_qstr(o->text());
    if (auto *o = qobject_cast<QComboBox *>(qw)) return dup_qstr(o->currentText());
    return dup_qstr("");
}

static void qt_free_str(char *s) { std::free(s); }
static void qt_w_set_enabled(void *w, int en) { static_cast<QWidget *>(w)->setEnabled(en != 0); }
static int qt_w_is_enabled(void *w) { return static_cast<QWidget *>(w)->isEnabled() ? 1 : 0; }
static void qt_w_set_visible(void *w, int vis) { static_cast<QWidget *>(w)->setVisible(vis != 0); }
static void qt_w_set_checked(void *w, int c) {
    auto *qw = static_cast<QWidget *>(w);
    if (auto *cb = qobject_cast<QCheckBox *>(qw)) cb->setChecked(c != 0);
    else if (auto *rb = qobject_cast<QRadioButton *>(qw)) rb->setChecked(c != 0);
}
static int qt_w_is_checked(void *w) {
    auto *qw = static_cast<QWidget *>(w);
    if (auto *cb = qobject_cast<QCheckBox *>(qw)) return cb->isChecked() ? 1 : 0;
    if (auto *rb = qobject_cast<QRadioButton *>(qw)) return rb->isChecked() ? 1 : 0;
    return 0;
}
static void qt_w_set_value(void *w, int val) {
    auto *qw = static_cast<QWidget *>(w);
    if (auto *sl = qobject_cast<QSlider *>(qw)) sl->setValue(val);
    else if (auto *pb = qobject_cast<QProgressBar *>(qw)) pb->setValue(val);
}
static int qt_w_get_value(void *w) {
    auto *qw = static_cast<QWidget *>(w);
    if (auto *sl = qobject_cast<QSlider *>(qw)) return sl->value();
    if (auto *pb = qobject_cast<QProgressBar *>(qw)) return pb->value();
    return 0;
}
static void qt_w_set_range(void *w, int a, int b) {
    auto *qw = static_cast<QWidget *>(w);
    if (auto *sl = qobject_cast<QSlider *>(qw)) sl->setRange(a, b);
    else if (auto *pb = qobject_cast<QProgressBar *>(qw)) pb->setRange(a, b);
}
static void qt_w_set_placeholder(void *w, const char *t) {
    if (auto *le = qobject_cast<QLineEdit *>(static_cast<QWidget *>(w))) {
        le->setPlaceholderText(QString::fromUtf8(t ? t : ""));
    }
}
static void qt_w_set_min(void *w, int a, int b) { static_cast<QWidget *>(w)->setMinimumSize(a, b); }
static void qt_w_set_max(void *w, int a, int b) { static_cast<QWidget *>(w)->setMaximumSize(a, b); }
static void qt_w_set_tip(void *w, const char *t) { static_cast<QWidget *>(w)->setToolTip(QString::fromUtf8(t ? t : "")); }
static void qt_w_focus(void *w) { static_cast<QWidget *>(w)->setFocus(); }
static void qt_w_style(void *w, const char *css) { static_cast<QWidget *>(w)->setStyleSheet(QString::fromUtf8(css ? css : "")); }
static void qt_w_accessible(void *w, const char *name, const char *desc, const char *) {
    auto *qw = static_cast<QWidget *>(w);
    qw->setAccessibleName(QString::fromUtf8(name ? name : ""));
    qw->setAccessibleDescription(QString::fromUtf8(desc ? desc : ""));
}

static void qt_w_set_cb(void *w, int ev, JavGuiEventTrampoline cb, void *ctx) {
    auto *qw = static_cast<QWidget *>(w);
    if (ev == JAV_GUI_EV_CLICK) {
        if (auto *btn = qobject_cast<QPushButton *>(qw)) {
            QObject::connect(btn, &QPushButton::clicked, [cb, ctx]() {
                if (cb) cb(ctx, JAV_GUI_EV_CLICK, 0, 0, nullptr);
            });
            return;
        }
    }
    if (ev == JAV_GUI_EV_CHANGE) {
        if (auto *le = qobject_cast<QLineEdit *>(qw)) {
            QObject::connect(le, &QLineEdit::textChanged, [cb, ctx](const QString &t) {
                QByteArray u = t.toUtf8();
                if (cb) cb(ctx, JAV_GUI_EV_CHANGE, 0, 0, u.constData());
            });
            return;
        }
        if (auto *te = qobject_cast<QPlainTextEdit *>(qw)) {
            QObject::connect(te, &QPlainTextEdit::textChanged, [te, cb, ctx]() {
                QByteArray u = te->toPlainText().toUtf8();
                if (cb) cb(ctx, JAV_GUI_EV_CHANGE, 0, 0, u.constData());
            });
            return;
        }
        if (auto *chk = qobject_cast<QCheckBox *>(qw)) {
            QObject::connect(chk, &QCheckBox::toggled, [cb, ctx](bool on) {
                if (cb) cb(ctx, JAV_GUI_EV_CHANGE, on ? 1 : 0, 0, nullptr);
            });
            return;
        }
        if (auto *rb = qobject_cast<QRadioButton *>(qw)) {
            QObject::connect(rb, &QRadioButton::toggled, [cb, ctx](bool on) {
                if (cb) cb(ctx, JAV_GUI_EV_CHANGE, on ? 1 : 0, 0, nullptr);
            });
            return;
        }
        if (auto *sl = qobject_cast<QSlider *>(qw)) {
            QObject::connect(sl, &QSlider::valueChanged, [cb, ctx](int v) {
                if (cb) cb(ctx, JAV_GUI_EV_CHANGE, v, 0, nullptr);
            });
            return;
        }
        if (auto *dd = qobject_cast<QComboBox *>(qw)) {
            QObject::connect(dd, qOverload<int>(&QComboBox::currentIndexChanged), [cb, ctx](int idx) {
                if (cb) cb(ctx, JAV_GUI_EV_CHANGE, idx, 0, nullptr);
            });
            return;
        }
        if (auto *lw = qobject_cast<QListWidget *>(qw)) {
            QObject::connect(lw, &QListWidget::currentRowChanged, [cb, ctx](int row) {
                if (cb) cb(ctx, JAV_GUI_EV_CHANGE, row, 0, nullptr);
            });
            return;
        }
    }
    auto *f = get_filter(qw);
    f->callbacks[ev] = { cb, ctx };
}

static void qt_w_trigger_click(void *w) {
    if (auto *btn = qobject_cast<QPushButton *>(static_cast<QWidget *>(w))) {
        btn->click();
    }
}

static void qt_w_add_item(void *w, const char *item) {
    QString qs = QString::fromUtf8(item ? item : "");
    auto *qw = static_cast<QWidget *>(w);
    if (auto *dd = qobject_cast<QComboBox *>(qw)) dd->addItem(qs);
    else if (auto *lw = qobject_cast<QListWidget *>(qw)) lw->addItem(qs);
}
static void qt_w_clear_items(void *w) {
    auto *qw = static_cast<QWidget *>(w);
    if (auto *dd = qobject_cast<QComboBox *>(qw)) dd->clear();
    else if (auto *lw = qobject_cast<QListWidget *>(qw)) lw->clear();
}
static int qt_w_item_count(void *w) {
    auto *qw = static_cast<QWidget *>(w);
    if (auto *dd = qobject_cast<QComboBox *>(qw)) return dd->count();
    if (auto *lw = qobject_cast<QListWidget *>(qw)) return lw->count();
    return 0;
}
static void qt_w_set_sel(void *w, int idx) {
    auto *qw = static_cast<QWidget *>(w);
    if (auto *dd = qobject_cast<QComboBox *>(qw)) dd->setCurrentIndex(idx);
    else if (auto *lw = qobject_cast<QListWidget *>(qw)) lw->setCurrentRow(idx);
}
static int qt_w_get_sel(void *w) {
    auto *qw = static_cast<QWidget *>(w);
    if (auto *dd = qobject_cast<QComboBox *>(qw)) return dd->currentIndex();
    if (auto *lw = qobject_cast<QListWidget *>(qw)) return lw->currentRow();
    return -1;
}
static void qt_tbl_size(void *w, int r, int c) {
    if (auto *t = qobject_cast<QTableWidget *>(static_cast<QWidget *>(w))) {
        t->setRowCount(r);
        t->setColumnCount(c);
    }
}
static void qt_tbl_hdr(void *w, int col, const char *txt) {
    if (auto *t = qobject_cast<QTableWidget *>(static_cast<QWidget *>(w))) {
        t->setHorizontalHeaderItem(col, new QTableWidgetItem(QString::fromUtf8(txt ? txt : "")));
    }
}
static void qt_tbl_set(void *w, int r, int c, const char *txt) {
    if (auto *t = qobject_cast<QTableWidget *>(static_cast<QWidget *>(w))) {
        t->setItem(r, c, new QTableWidgetItem(QString::fromUtf8(txt ? txt : "")));
    }
}
static char *qt_tbl_get(void *w, int r, int c) {
    if (auto *t = qobject_cast<QTableWidget *>(static_cast<QWidget *>(w))) {
        if (auto *it = t->item(r, c)) return dup_qstr(it->text());
    }
    return dup_qstr("");
}
static int qt_img_load(void *w, const char *path) {
    auto *lb = qobject_cast<QLabel *>(static_cast<QWidget *>(w));
    if (!lb) return 0;
    QPixmap pm(QString::fromUtf8(path ? path : ""));
    if (pm.isNull()) return 0;
    lb->setPixmap(pm);
    return 1;
}
static void qt_scroll_child(void *sw, void *cw) {
    if (auto *sa = qobject_cast<QScrollArea *>(static_cast<QWidget *>(sw))) {
        sa->setWidget(static_cast<QWidget *>(cw));
    }
}
static void qt_tabs_add(void *tw, const char *title, void *cw) {
    if (auto *tabs = qobject_cast<QTabWidget *>(static_cast<QWidget *>(tw))) {
        tabs->addTab(static_cast<QWidget *>(cw), QString::fromUtf8(title ? title : "Tab"));
    }
}
static void qt_menu_add(void *mw, const char *title, const char *sc, JavGuiEventTrampoline cb, void *ctx) {
    if (auto *m = qobject_cast<QMenu *>(static_cast<QWidget *>(mw))) {
        QAction *act = m->addAction(QString::fromUtf8(title ? title : ""));
        if (sc && sc[0]) act->setShortcut(QKeySequence(QString::fromUtf8(sc)));
        QObject::connect(act, &QAction::triggered, [cb, ctx]() {
            if (cb) cb(ctx, JAV_GUI_EV_CLICK, 0, 0, nullptr);
        });
    }
}
static void qt_tb_add(void *tbw, const char *title, JavGuiEventTrampoline cb, void *ctx) {
    if (auto *tb = qobject_cast<QToolBar *>(static_cast<QWidget *>(tbw))) {
        QAction *act = tb->addAction(QString::fromUtf8(title ? title : ""));
        QObject::connect(act, &QAction::triggered, [cb, ctx]() {
            if (cb) cb(ctx, JAV_GUI_EV_CLICK, 0, 0, nullptr);
        });
    }
}
static void qt_tab_order(void *a, void *b) {
    QWidget::setTabOrder(static_cast<QWidget *>(a), static_cast<QWidget *>(b));
}

/* Layouts */
static void *qt_layout_create(int kind, int spacing, int padding) {
    auto *box = new JavQtLayoutBox();
    box->kind = kind;
    box->container = new QWidget();
    QWidget *cnt = box->container;
    g_live_containers.insert(cnt);
    QObject::connect(cnt, &QObject::destroyed, [cnt]() { g_live_containers.erase(cnt); });
    if (kind == JAV_GUI_L_VERTICAL) {
        auto *l = new QVBoxLayout(box->container);
        l->setSpacing(spacing);
        l->setContentsMargins(padding, padding, padding, padding);
        box->layout = l;
    } else if (kind == JAV_GUI_L_HORIZONTAL) {
        auto *l = new QHBoxLayout(box->container);
        l->setSpacing(spacing);
        l->setContentsMargins(padding, padding, padding, padding);
        box->layout = l;
    } else if (kind == JAV_GUI_L_GRID) {
        auto *l = new QGridLayout(box->container);
        l->setSpacing(spacing);
        l->setContentsMargins(padding, padding, padding, padding);
        box->layout = l;
    } else {
        box->layout = nullptr;
    }
    return box;
}
static void qt_layout_destroy(void *l) {
    auto *box = static_cast<JavQtLayoutBox *>(l);
    if (box->container && g_live_containers.find(box->container) != g_live_containers.end() && !box->container->parent()) {
        delete box->container;
    }
    delete box;
}
static void qt_layout_add_w(void *l, void *w, int stretch, int) {
    auto *box = static_cast<JavQtLayoutBox *>(l);
    auto *qw = static_cast<QWidget *>(w);
    if (auto *bl = qobject_cast<QBoxLayout *>(box->layout)) bl->addWidget(qw, stretch);
    else if (auto *gl = qobject_cast<QGridLayout *>(box->layout)) gl->addWidget(qw);
    else qw->setParent(box->container);
}
static void qt_layout_add_l(void *l, void *cl, int stretch) {
    auto *box = static_cast<JavQtLayoutBox *>(l);
    auto *cbox = static_cast<JavQtLayoutBox *>(cl);
    if (auto *bl = qobject_cast<QBoxLayout *>(box->layout)) bl->addWidget(cbox->container, stretch);
    else if (auto *gl = qobject_cast<QGridLayout *>(box->layout)) gl->addWidget(cbox->container);
}
static void qt_layout_add_grid(void *l, void *w, int r, int c, int rs, int cs) {
    auto *box = static_cast<JavQtLayoutBox *>(l);
    if (auto *gl = qobject_cast<QGridLayout *>(box->layout)) {
        gl->addWidget(static_cast<QWidget *>(w), r, c, rs, cs);
    }
}
static void qt_layout_place(void *l, void *w, int x, int y, int bw, int bh) {
    auto *box = static_cast<JavQtLayoutBox *>(l);
    auto *qw = static_cast<QWidget *>(w);
    qw->setParent(box->container);
    qw->setGeometry(x, y, bw, bh);
}
static void qt_layout_margins(void *l, int lf, int tp, int rt, int bt) {
    auto *box = static_cast<JavQtLayoutBox *>(l);
    if (box->layout) box->layout->setContentsMargins(lf, tp, rt, bt);
}
static void qt_layout_spacing(void *l, int sp) {
    auto *box = static_cast<JavQtLayoutBox *>(l);
    if (box->layout) box->layout->setSpacing(sp);
}
static void *qt_layout_container(void *l) {
    return static_cast<JavQtLayoutBox *>(l)->container;
}

/* Canvas */
static void *qt_canvas_create(int w, int h) { return track_widget(new JavQtCanvas(w, h)); }
static void qt_c_clear(void *c, const char *col) {
    auto *cv = static_cast<JavQtCanvas *>(c);
    cv->cmds.clear();
    cv->bg = QString::fromUtf8(col ? col : "#ffffff");
    cv->update();
}
static void qt_c_line(void *c, double x1, double y1, double x2, double y2, const char *col, double w) {
    auto *cv = static_cast<JavQtCanvas *>(c);
    cv->cmds.push_back({ DrawCmd::LINE, x1, y1, x2, y2, w, 0, QString::fromUtf8(col ? col : "#000000"), "", "" });
    cv->update();
}
static void qt_c_rect(void *c, double x, double y, double w, double h, const char *fill, const char *stroke, double sw) {
    auto *cv = static_cast<JavQtCanvas *>(c);
    cv->cmds.push_back({ DrawCmd::RECT, x, y, w, h, sw, 0, QString::fromUtf8(fill ? fill : ""), QString::fromUtf8(stroke ? stroke : ""), "" });
    cv->update();
}
static void qt_c_rrect(void *c, double x, double y, double w, double h, double rx, double, const char *fill, const char *stroke, double sw) {
    auto *cv = static_cast<JavQtCanvas *>(c);
    cv->cmds.push_back({ DrawCmd::ROUNDED_RECT, x, y, w, h, rx, sw, QString::fromUtf8(fill ? fill : ""), QString::fromUtf8(stroke ? stroke : ""), "" });
    cv->update();
}
static void qt_c_circle(void *c, double cx, double cy, double r, const char *fill, const char *stroke, double sw) {
    auto *cv = static_cast<JavQtCanvas *>(c);
    cv->cmds.push_back({ DrawCmd::CIRCLE, cx, cy, r, sw, 0, 0, QString::fromUtf8(fill ? fill : ""), QString::fromUtf8(stroke ? stroke : ""), "" });
    cv->update();
}
static void qt_c_text(void *c, const char *txt, double x, double y, const char *col, double sz) {
    auto *cv = static_cast<JavQtCanvas *>(c);
    cv->cmds.push_back({ DrawCmd::TEXT, x, y, sz, 0, 0, 0, QString::fromUtf8(col ? col : "#111111"), "", QString::fromUtf8(txt ? txt : "") });
    cv->update();
}
static int qt_c_img(void *c, const char *path, double x, double y, double w, double h) {
    QPixmap pm(QString::fromUtf8(path ? path : ""));
    if (pm.isNull()) return 0;
    auto *cv = static_cast<JavQtCanvas *>(c);
    cv->cmds.push_back({ DrawCmd::IMAGE, x, y, w, h, 0, 0, "", "", QString::fromUtf8(path) });
    cv->update();
    return 1;
}
static void qt_c_save(void *c) { static_cast<JavQtCanvas *>(c)->cmds.push_back({ DrawCmd::SAVE, 0, 0, 0, 0, 0, 0, "", "", "" }); }
static void qt_c_restore(void *c) { static_cast<JavQtCanvas *>(c)->cmds.push_back({ DrawCmd::RESTORE, 0, 0, 0, 0, 0, 0, "", "", "" }); }
static void qt_c_translate(void *c, double dx, double dy) { static_cast<JavQtCanvas *>(c)->cmds.push_back({ DrawCmd::TRANSLATE, dx, dy, 0, 0, 0, 0, "", "", "" }); }
static void qt_c_rotate(void *c, double deg) { static_cast<JavQtCanvas *>(c)->cmds.push_back({ DrawCmd::ROTATE, deg, 0, 0, 0, 0, 0, "", "", "" }); }
static void qt_c_scale(void *c, double sx, double sy) { static_cast<JavQtCanvas *>(c)->cmds.push_back({ DrawCmd::SCALE, sx, sy, 0, 0, 0, 0, "", "", "" }); }
static void qt_c_clip(void *c, double x, double y, double w, double h) { static_cast<JavQtCanvas *>(c)->cmds.push_back({ DrawCmd::CLIP, x, y, w, h, 0, 0, "", "", "" }); }
static int qt_c_render_png(void *c, const char *path) {
    auto *cv = static_cast<JavQtCanvas *>(c);
    QImage img(cv->size(), QImage::Format_ARGB32);
    img.fill(QColor(cv->bg));
    QPainter p(&img);
    cv->paint_all(p);
    p.end();
    return img.save(QString::fromUtf8(path ? path : ""), "PNG") ? 1 : 0;
}

/* Dialogs, Clipboard, Notifications */
static char *qt_open_file(void *p, const char *t, const char *f) {
    return dup_qstr(QFileDialog::getOpenFileName(static_cast<QWidget *>(p), QString::fromUtf8(t ? t : "Open"), QString(), QString::fromUtf8(f ? f : "")));
}
static char *qt_save_file(void *p, const char *t, const char *f) {
    return dup_qstr(QFileDialog::getSaveFileName(static_cast<QWidget *>(p), QString::fromUtf8(t ? t : "Save"), QString(), QString::fromUtf8(f ? f : "")));
}
static char *qt_pick_dir(void *p, const char *t) {
    return dup_qstr(QFileDialog::getExistingDirectory(static_cast<QWidget *>(p), QString::fromUtf8(t ? t : "Select Directory")));
}
static void qt_msg(void *p, const char *t, const char *txt) {
    QMessageBox::information(static_cast<QWidget *>(p), QString::fromUtf8(t ? t : "Message"), QString::fromUtf8(txt ? txt : ""));
}
static int qt_confirm(void *p, const char *t, const char *txt) {
    return QMessageBox::question(static_cast<QWidget *>(p), QString::fromUtf8(t ? t : "Confirm"), QString::fromUtf8(txt ? txt : "")) == QMessageBox::Yes ? 1 : 0;
}
static void qt_clip_set(const char *t) {
    if (g_app && g_app->clipboard()) g_app->clipboard()->setText(QString::fromUtf8(t ? t : ""));
}
static char *qt_clip_get() {
    if (g_app && g_app->clipboard()) return dup_qstr(g_app->clipboard()->text());
    return dup_qstr("");
}
static int qt_notify(const char *title, const char *body) {
    QString bin = QStandardPaths::findExecutable("notify-send");
    if (bin.isEmpty()) return 0;
    return QProcess::startDetached(bin, { QString::fromUtf8(title ? title : "JAV"), QString::fromUtf8(body ? body : "") }) ? 1 : 0;
}

static const JavGuiBackend g_qt6_table = {
    JAV_GUI_BACKEND_ABI,
    "qt6",
    QT_VERSION_STR,
    qt_init,
    qt_shutdown,
    qt_run,
    qt_poll,
    qt_quit,
    qt_platform_name,
    qt_dpi_scale,
    qt_set_theme,
    qt_dispatch_async,
    qt_dispatch_after,
    qt_win_create,
    qt_win_destroy,
    qt_win_show,
    qt_win_hide,
    qt_win_close,
    qt_win_set_title,
    qt_win_get_title,
    qt_win_resize,
    qt_win_get_size,
    qt_win_set_min,
    qt_win_set_max,
    qt_win_min,
    qt_win_max,
    qt_win_restore,
    qt_win_fullscreen,
    qt_win_is_visible,
    qt_win_set_icon,
    qt_win_set_content_w,
    qt_win_set_content_l,
    qt_win_set_cb,
    qt_win_add_shortcut,
    qt_win_add_menu,
    qt_win_add_toolbar,
    qt_widget_create,
    qt_widget_destroy,
    qt_widget_set_text,
    qt_widget_get_text,
    qt_free_str,
    qt_w_set_enabled,
    qt_w_is_enabled,
    qt_w_set_visible,
    qt_w_set_checked,
    qt_w_is_checked,
    qt_w_set_value,
    qt_w_get_value,
    qt_w_set_range,
    qt_w_set_placeholder,
    qt_w_set_min,
    qt_w_set_max,
    qt_w_set_tip,
    qt_w_focus,
    qt_w_style,
    qt_w_accessible,
    qt_w_set_cb,
    qt_w_trigger_click,
    qt_w_add_item,
    qt_w_clear_items,
    qt_w_item_count,
    qt_w_set_sel,
    qt_w_get_sel,
    qt_tbl_size,
    qt_tbl_hdr,
    qt_tbl_set,
    qt_tbl_get,
    qt_img_load,
    qt_scroll_child,
    qt_tabs_add,
    qt_menu_add,
    qt_tb_add,
    qt_tab_order,
    qt_layout_create,
    qt_layout_destroy,
    qt_layout_add_w,
    qt_layout_add_l,
    qt_layout_add_grid,
    qt_layout_place,
    qt_layout_margins,
    qt_layout_spacing,
    qt_layout_container,
    qt_canvas_create,
    qt_c_clear,
    qt_c_line,
    qt_c_rect,
    qt_c_rrect,
    qt_c_circle,
    qt_c_text,
    qt_c_img,
    qt_c_save,
    qt_c_restore,
    qt_c_translate,
    qt_c_rotate,
    qt_c_scale,
    qt_c_clip,
    qt_c_render_png,
    qt_open_file,
    qt_save_file,
    qt_pick_dir,
    qt_msg,
    qt_confirm,
    qt_clip_set,
    qt_clip_get,
    qt_notify,
};

} // namespace

extern "C" const JavGuiBackend *jav_gui_backend_table(void) {
    return &g_qt6_table;
}
