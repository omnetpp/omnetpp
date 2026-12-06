//==========================================================================
//  QTENV.CC - part of
//
//                     OMNeT++/OMNEST
//            Discrete System Simulation in C++
//
//  contains:  Qtenv member functions
//
//==========================================================================

/*--------------------------------------------------------------*
  Copyright (C) 1992-2017 Andras Varga
  Copyright (C) 2006-2017 OpenSim Ltd.

  This file is distributed WITHOUT ANY WARRANTY. See the file
  `license' for details on this and other legal matters.
*--------------------------------------------------------------*/

#include <cassert>
#include <cstring>
#include <cstdarg>
#include <cstdlib>
#include <csignal>
#include <cstdio>
#include <string>
#include <regex>

#include <QtWidgets/QApplication>
#include <QtWidgets/QProxyStyle>
#include <QtWidgets/QTreeView>
#include <QtCore/QDir>
#include <QtCore/QDebug>
#include <QtWidgets/QStyleFactory>
#include <QtWidgets/QMessageBox>
#include <QtWidgets/QVBoxLayout>
#include <QtWidgets/QDialogButtonBox>
#include <QtWidgets/QCheckBox>
#include <QtWidgets/QLabel>
#include <QtWidgets/QLineEdit>
#include <QtGui/QFontDatabase>
#include <QtGui/QImageReader>
#include <QtGui/QStyleHints>
#include <QtCore/QThread>
#include <QtCore/QEventLoop>
#include <QtGui/QPainter>

#include "common/stringutil.h"
#include "common/stringtokenizer.h"
#include "common/fileutil.h"
#include "common/ver.h"
#include "common/unitconversion.h"
#include "envir/appreg.h"
#include "envir/speedometer.h"
#include "envir/matchableobject.h"
#include "envir/fsutils.h"
#include "omnetpp/platdep/platmisc.h" //getpid
#include "omnetpp/csimplemodule.h"
#include "omnetpp/cmessage.h"
#include "omnetpp/cscheduler.h"
#include "omnetpp/ccomponenttype.h"
#include "omnetpp/chasher.h"
#include "omnetpp/crng.h"
#include "omnetpp/crngmanager.h"
#include "omnetpp/csimulation.h"
#include "omnetpp/cconfigoption.h"
#include "omnetpp/regmacros.h"
#include "omnetpp/cproperties.h"
#include "omnetpp/cproperty.h"
#include "omnetpp/cfutureeventset.h"
#include "omnetpp/platdep/platmisc.h"
#include "omnetpp/ccontextswitcher.h"
#include "qtenvdefs.h"
#include "qtenv.h"
#include "inspector.h"
#include "inspectorfactory.h"
#include "inspectorutil.h"
#include "moduleinspector.h"
#include "loginspector.h"
#include "genericobjectinspector.h"
#include "figurerenderers.h"
#include "fileeditor.h"
#include "mainwindow.h"
#include "timelineinspector.h"
#include "objecttreeinspector.h"
#include "canvasinspector.h"
#include "iosgviewer.h"
#include "messageanimator.h"
#include "displayupdatecontroller.h"
#include "messageanimator.h"
#include "runselectiondialog.h"

// Not declared even in unistd.h on macOS, and produces
// warnings without the OPP_DLLIMPORT on Windows.
OPP_DLLIMPORT extern char **environ;

using namespace omnetpp::common;
using namespace omnetpp::envir;
using namespace omnetpp::internal;


// Explicit initialization also makes the resources available in static library builds.
void initIconResources()
{
    Q_INIT_RESOURCE(icons);
    Q_INIT_RESOURCE(icons_dark);
}

void initFontsResource()
{
    Q_INIT_RESOURCE(fonts);
}

namespace omnetpp {

namespace qtenv {

//
// Register the Qtenv user interface
//
Register_OmnetApp("Qtenv", Qtenv, 30, "Qt-based graphical user interface");

//
// The following function can be used to force linking with Qtenv; specify
// -u _qtenv_lib (gcc) or /include:_qtenv_lib (vc++) in the link command.
//
extern "C" QTENV_API void qtenv_lib() {}
// on some compilers (e.g. linux gcc 4.2) the functions are generated without _
extern "C" QTENV_API void _qtenv_lib() {}

Register_GlobalConfigOptionU(CFGID_QTENV_EXTRA_STACK, "qtenv-extra-stack", "B", "80KiB", "Specifies the extra amount of stack that is reserved for each `activity()` simple module when the simulation is run under Qtenv.");
Register_GlobalConfigOption(CFGID_QTENV_DEFAULT_CONFIG, "qtenv-default-config", CFG_STRING, nullptr, "Specifies which config Qtenv should set up automatically on startup. The default is to ask the user.");
Register_GlobalConfigOption(CFGID_QTENV_DEFAULT_RUN, "qtenv-default-run", CFG_STRING, nullptr, "Specifies which run (of the default config, see `qtenv-default-config`) Qtenv should set up automatically on startup. A run filter is also accepted. The default is to ask the user.");
Register_PerRunConfigOption(CFGID_QTENV_IDENTICON_SEED, "qtenv-identicon-seed", CFG_STRING, nullptr, "Overrides the default (computed) identicon seed for the current run. The identicon is a small image that is shown in the upper right corner of the Qtenv main window, and its purpose is help the user visually identify the window if there are multiple Qtenv simulations running at the same time. The image is generated from a seed. By default, the seed is computed from various properties of the simulation (config name, run number, configuration contents, etc) that ensures that different simulations result in different images, but multiple launches of the same simulation result in the same identicon. This configuration option allows the user to override this default behavior and force a specific seed.");


// According to: https://doc.qt.io/qt-5/qproxystyle.html#details
class QtenvProxyStyle : public QProxyStyle
{
  public:
    using QProxyStyle::QProxyStyle;
    QPixmap generatedIconPixmap(QIcon::Mode iconMode, const QPixmap &pixmap, const QStyleOption *opt) const override {
        // Override the disabled tool icon pixmap generator to make it simpler; dividing its alpha channel by 4 to
        // (hopefully) make it blend into the background better. Alternatively, we could keep the alpha as is, and
        // instead adjust the colors to be 1/4 part the pixel color and 3/4 parts the Active Window color of the Palette.
        // The original generator is at:
        // https://github.com/qt/qtbase/blob/ba3b53cb501a77144aa6259e48a8e0edc3d1481d/src/widgets/styles/qcommonstyle.cpp#L6402

        if (iconMode == QIcon::Disabled) {
            QImage im = pixmap.toImage().convertToFormat(QImage::Format_ARGB32);
            for (int y = 0; y < im.height(); ++y) {
                QRgb *scanLine = (QRgb*)im.scanLine(y);
                for (int x = 0; x < im.width(); ++x) {
                    QRgb pixel = *scanLine;
                    *scanLine = qRgba(qRed(pixel), qGreen(pixel), qBlue(pixel), qAlpha(pixel) / 4);
                    ++scanLine;
                }
            }
            return QPixmap::fromImage(im);
        }
        else
            return QProxyStyle::generatedIconPixmap(iconMode, pixmap, opt);
    }
};


// utility function
static bool moduleContains(cModule *potentialparent, cModule *mod)
{
    while (mod) {
        if (mod == potentialparent)
            return true;
        mod = mod->getParentModule();
    }
    return false;
}

static void checkQSettingsStatus(QSettings *settings)
{
    switch (settings->status()) {
        case QSettings::NoError:
            // nothing
            break;
        case QSettings::FormatError:
            std::cerr << "Qtenv: Format error with settings file: " << settings->fileName().toStdString() << std::endl;
            std::cerr << "Check that said file is valid INI." << std::endl;
            break;
        case QSettings::AccessError:
            std::cerr << "Qtenv: Access error with settings file: " << settings->fileName().toStdString() << std::endl;
            std::cerr << "Check that you have full read/write/create permissions on said file." << std::endl;
            break;
    }
}

bool Qtenv::isLocalPrefKey(const QString& key)
{
    return (key == "last-configname") || (key == "last-runnumber") || key.startsWith("RunModeProfiles");
}

void Qtenv::storeOptsInPrefs()
{
    setPref("updatefreq_express_ms", QVariant::fromValue<int>(opt->updateFreqExpress));
    setPref("event_banners", opt->printEventBanners);
    setPref("init_banners", opt->printInitBanners);
    setPref("short_banners", opt->shortBanners);
    setPref("allow_backward_arrows", opt->allowBackwardArrowsForHops);
    setPref("messagelog_digitgrouping", opt->messageLogDigitGrouping);
    setPref("no_logging_refreshdisplay", opt->noLoggingRefreshDisplay);
    setPref("animation_enabled", opt->animationEnabled);
    setPref("nexteventmarkers", opt->showNextEventMarkers);
    setPref("senddirect_arrows", opt->showSendDirectArrows);
    setPref("animation_methodcalls", opt->animateMethodCalls);
    setPref("methodcalls_duration", opt->methodCallAnimDuration);
    setPref("concurrent-anim", messageAnimator->getBroadcastAnimation());
    setPref("animation_msgnames", opt->animationMsgNames);
    setPref("animation_msgclassnames", opt->animationMsgClassNames);
    setPref("animation_msgcolors", opt->animationMsgColors);
    setPref("silent_event_filters", getSilentEventFilters());
    setPref("penguin_mode", opt->penguinMode);
    setPref("showlayouting", opt->showLayouting);

    QString layouterChoiceString;
    switch (opt->layouterChoice) {
        case LAYOUTER_FAST:     layouterChoiceString = "fast";     break;
        case LAYOUTER_ADVANCED: layouterChoiceString = "advanced"; break;
        case LAYOUTER_AUTO:     layouterChoiceString = "auto";     break;
    }
    setPref("layouterchoice", layouterChoiceString);

    setPref("bubbles", opt->showBubbles);
    setPref("expressmode_autoupdate", opt->autoupdateInExpress);

    QString stripNamespaceString;
    switch (opt->stripNamespace) {
        case STRIPNAMESPACE_NONE:    stripNamespaceString = "none";    break;
        case STRIPNAMESPACE_OMNETPP: stripNamespaceString = "omnetpp"; break;
        case STRIPNAMESPACE_ALL:     stripNamespaceString = "all";     break;
    }
    setPref("stripnamespace", stripNamespaceString);

    setPref("logformat", opt->logFormat.c_str());
    setPref("loglevel", cLog::getLogLevelName(opt->logLevel));

    setPref("logbuffer_maxnumevents", logBuffer.getMaxNumEntries());

    globalPrefs->sync();
    checkQSettingsStatus(globalPrefs);
    localPrefs->sync();
    checkQSettingsStatus(localPrefs);
}

void Qtenv::restoreOptsFromPrefs()
{
    auto pref = getPref("updatefreq_express_ms");
    if (pref.isValid())
        opt->updateFreqExpress = pref.toLongLong();

    pref = getPref("event_banners");
    if (pref.isValid())
        opt->printEventBanners = pref.toBool();

    pref = getPref("init_banners");
    if (pref.isValid())
        opt->printInitBanners = pref.toBool();

    pref = getPref("short_banners");
    if (pref.isValid())
        opt->shortBanners = pref.toBool();

    pref = getPref("allow_backward_arrows");
    if (pref.isValid())
        opt->allowBackwardArrowsForHops = pref.toBool();

    pref = getPref("messagelog_digitgrouping");
    if (pref.isValid())
        opt->messageLogDigitGrouping = pref.toBool();

    pref = getPref("no_logging_refreshdisplay");
    if (pref.isValid())
        opt->noLoggingRefreshDisplay = pref.toBool();

    pref = getPref("animation_enabled");
    if (pref.isValid())
        opt->animationEnabled = pref.toBool();

    pref = getPref("nexteventmarkers");
    if (pref.isValid())
        opt->showNextEventMarkers = pref.toBool();

    pref = getPref("senddirect_arrows");
    if (pref.isValid())
        opt->showSendDirectArrows = pref.toBool();

    pref = getPref("animation_methodcalls");
    if (pref.isValid())
        opt->animateMethodCalls = pref.toBool();

    pref = getPref("methodcalls_duration");
    if (pref.isValid())
        opt->methodCallAnimDuration = pref.toInt();

    pref = getPref("concurrent-anim");
    if (pref.isValid())
        messageAnimator->setBroadcastAnimation(pref.toBool());

    pref = getPref("animation_msgnames");
    if (pref.isValid())
        opt->animationMsgNames = pref.toBool();

    pref = getPref("animation_msgclassnames");
    if (pref.isValid())
        opt->animationMsgClassNames = pref.toBool();

    pref = getPref("animation_msgcolors");
    if (pref.isValid())
        opt->animationMsgColors = pref.toBool();

    pref = getPref("silent_event_filters");
    if (pref.isValid())
        setSilentEventFilters(pref.toString().toStdString().c_str());

    pref = getPref("penguin_mode");
    if (pref.isValid())
        opt->penguinMode = pref.toBool();

    pref = getPref("showlayouting");
    if (pref.isValid())
        opt->showLayouting = pref.toBool();

    pref = getPref("layouterchoice");
    if (pref.isValid()) {
        QString layouterChoiceString = pref.toString();
        if (layouterChoiceString == "fast") {
            opt->layouterChoice = LAYOUTER_FAST;
        }
        else if (layouterChoiceString == "advanced") {
            opt->layouterChoice = LAYOUTER_ADVANCED;
        }
        else if (layouterChoiceString == "auto") {
            opt->layouterChoice = LAYOUTER_AUTO;
        }
    }

    pref = getPref("bubbles");
    if (pref.isValid())
        opt->showBubbles = pref.toBool();

    pref = getPref("expressmode_autoupdate");
    if (pref.isValid())
        opt->autoupdateInExpress = pref.toBool();

    pref = getPref("stripnamespace");
    if (pref.isValid()) {
        QString stripNamespaceString = pref.toString();
        if (stripNamespaceString == "none") {
            opt->stripNamespace = STRIPNAMESPACE_NONE;
        }
        else if (stripNamespaceString == "omnetpp") {
            opt->stripNamespace = STRIPNAMESPACE_OMNETPP;
        }
        else if (stripNamespaceString == "all") {
            opt->stripNamespace = STRIPNAMESPACE_ALL;
        }
    }

    // overriding opts from prefs, but using the current ones (factory defaults) as fallback if no pref was stored yet
    opt->logFormat = getPref("logformat", opt->logFormat.c_str()).toString().toStdString();
    try { // level is stored as string, so we have to convert there and back. also have to store in opt, also forward to cLog via setter
        opt->logLevel = cLog::resolveLogLevel(getPref("loglevel", cLog::getLogLevelName(opt->logLevel)).toByteArray());
    } catch (cRuntimeError &) { } // resolveLogLevel might throw, but we can ignore it, and not change the factory default

    pref = getPref("logbuffer_maxnumevents");
    if (pref.isValid())
        logBuffer.setMaxNumEntries(pref.toInt());
}

void Qtenv::storeInspectors(bool closeThem)
{
    // erasing the previously stored inspectors from the rc file
    QStringList groups = localPrefs->childGroups();
    for (auto group : groups) {
        if (group.startsWith("Inspector"))
            localPrefs->remove(group);
    }

    std::vector<Inspector *> toBeClosed;

    int index = 0;  // no particular meaning, just a unique identifier
    for (Inspector *insp : inspectors) {
        if (insp->isToplevelInspector()) {
            cObject *obj = insp->getObject();

            if (!obj || obj->getFullPath().empty())
                continue;

            localPrefs->beginGroup(QString("Inspector-") + QString::number(index));
            localPrefs->setValue("object", obj->getFullPath().c_str());
            localPrefs->setValue("classname", getObjectShortTypeName(obj, STRIPNAMESPACE_NONE));
            localPrefs->setValue("id", QVariant::fromValue(getObjectId(obj)));
            // TODO use qRegisterMetaTypeStreamOperators to set operator which can serialize InspectorType
            localPrefs->setValue("type", insp->getType());
            localPrefs->setValue("geom", insp->geometry());
            localPrefs->setValue("fullscreen", insp->windowState().testFlag(Qt::WindowFullScreen));
            localPrefs->endGroup();

            if (closeThem)
                toBeClosed.push_back(insp);

            index++;
        }
    }

    for (auto i : toBeClosed)
        deleteInspector(i);
}

void Qtenv::updateStoredInspector(cObject *newObject, cObject *oldObject)
{
    if (!newObject || !oldObject)
        return;

    Inspector *inspector = dynamic_cast<Inspector *>(sender());
    ASSERT(inspector);

    QStringList groups = localPrefs->childGroups();
    for (auto group : groups) {
        if (group.startsWith("Inspector")) {
            bool ok = true;

            localPrefs->beginGroup(group);

            QVariant v = localPrefs->value("object");
            ok = ok && v.canConvert<QString>();
            QString object = v.value<QString>();

            v = localPrefs->value("classname");
            ok = ok && v.canConvert<QString>();
            QString classname = v.value<QString>();

            v = localPrefs->value("id");
            ok = ok && v.canConvert<long>();
            long objectId = v.value<long>();

            v = localPrefs->value("type");
            ok = ok && v.canConvert<int>();
            InspectorType type = (InspectorType)v.value<int>();

            if (!ok) {
                localPrefs->endGroup();
                continue;
            }

            if (object == oldObject->getFullPath().c_str()
                    && classname == getObjectShortTypeName(oldObject, STRIPNAMESPACE_NONE)
                    && objectId == getObjectId(oldObject)
                    && type == inspector->getType()) {
                localPrefs->setValue("object", newObject->getFullPath().c_str());
                localPrefs->setValue("classname", getObjectShortTypeName(newObject, STRIPNAMESPACE_NONE));
                localPrefs->setValue("id", QVariant::fromValue(getObjectId(newObject)));
            }

            localPrefs->endGroup();
        }
    }
}

void Qtenv::restoreInspectors()
{
    QStringList groups = localPrefs->childGroups();
    for (auto group : groups) {
        if (group.startsWith("Inspector")) {
            bool ok = true;

            localPrefs->beginGroup(group);

            QVariant v = localPrefs->value("object");
            ok = ok && v.canConvert<QString>();
            QString object = v.value<QString>();

            v = localPrefs->value("classname");
            ok = ok && v.canConvert<QString>();
            QString classname = v.value<QString>();

            v = localPrefs->value("id");
            ok = ok && v.canConvert<int>();
            int objectId = v.value<int>();

            v = localPrefs->value("type");
            ok = ok && v.canConvert<int>();
            InspectorType type = (InspectorType)v.value<int>();

            v = localPrefs->value("geom");
            ok = ok && v.canConvert<QRect>();
            QRect geom = v.value<QRect>();

            v = localPrefs->value("fullscreen");
            ok = ok && v.canConvert<bool>();
            bool fullscreen = v.value<bool>();

            if (!ok) {
                localPrefs->endGroup();
                continue;
            }

            auto o = object.toUtf8();  // we have to save these to variables
            auto c = classname.toUtf8();  // otherwise they are temporary
            cFindByPathVisitor visitor(o, c, objectId);
            visitor.process(getSimulation());

            for (int i = 0; i < visitor.getArraySize(); ++i) {
                if (!findFirstInspector(visitor.getArray()[i], type, true)) {
                    Inspector *insp = inspect(visitor.getArray()[i], type, true);

                    if (!insp)
                        continue;

                    if (fullscreen)
                        insp->setWindowState(insp->windowState() | Qt::WindowFullScreen);
                    else {
                        insp->setWindowState(insp->windowState() & ~Qt::WindowFullScreen);
                        insp->setGeometry(geom);
                    }
                }
            }

            localPrefs->endGroup();
        }
    }
}

double Qtenv::computeModelAnimationSpeedRequest()
{
    double animSpeed = DBL_MAX;

    for (auto i : inspectors) {
        if (auto mi = dynamic_cast<ModuleInspector *>(i))
            if (auto mod = dynamic_cast<cModule *>(mi->getObject()))
                if (auto canv = mod->getCanvasIfExists())
                    animSpeed = std::min(animSpeed, canv->getMinAnimationSpeed());

        // TODO
        //if (auto ci = dynamic_cast<CanvasInspector *>(i)) {
        //
        //}
    }

    if (animSpeed == DBL_MAX)
        animSpeed = 0.0; // or DBL_MAX, or NAN?

    return animSpeed;
}

double Qtenv::computeModelHoldEndTime()
{
    double holdEndTime = -1;

    for (auto i : inspectors) {
        if (auto mi = dynamic_cast<ModuleInspector *>(i))
            if (auto mod = dynamic_cast<cModule *>(mi->getObject()))
                if (auto canv = mod->getCanvasIfExists())
                    holdEndTime = std::max(holdEndTime, canv->getAnimationHoldEndTime());

        // TODO
        //if (auto ci = dynamic_cast<CanvasInspector *>(i)) {
        //
        //}
    }

    return holdEndTime;
}

Qtenv::Qtenv() : opt((QtenvOptions *&)EnvirBase::opt), icons(out)
{
    // Note: ctor should only contain trivial initializations, because
    // the class may be instantiated only for the purpose of calling
    // printUISpecificHelp() on it

    // set the name here, to prevent warning from StringPool on shutdown when Cmdenv runs
    inspectorfactories.getInstance()->setName("inspectorfactories");
}

Qtenv::~Qtenv()
{
    if (globalPrefs) {
        globalPrefs->sync();
        checkQSettingsStatus(globalPrefs);
        delete globalPrefs;
    }
    if (localPrefs) {
        localPrefs->sync();
        checkQSettingsStatus(localPrefs);
        delete localPrefs;
    }

    delete messageAnimator;
    for (auto silentEventFilter : silentEventFilters)
        delete silentEventFilter;
}

static void signalHandler(int signum)
{
    cStaticFlag::setExiting();

    Qtenv *qtenv = getQtenv();

    // The DisplayUpdateController loops check for this flag:
    if (qtenv)
        qtenv->setStopSimulationFlag();

    QApplication::exit(2);
}

void Qtenv::doRun()
{
    //
    // SETUP
    //

    // set signal handler
    signal(SIGINT, signalHandler);
    signal(SIGTERM, signalHandler);

    if (!QImageReader::supportedImageFormats().contains("svg"))
        std::cerr << "Warning: SVG image format support for Qt (the `qsvg` plugin) is not present, toolbar icons can't be displayed." << std::endl;

    icons.setVerbose(opt->verbose);
    icons.loadImages(opt->imagePath.c_str());

    // we need to flush streams, otherwise output written from Tcl tends to overtake
    // output written from C++ so far, at least in the IDE's console view
    fflush(stdout);
    fflush(stderr);

    // these three have to be available for the whole lifetime of the application
    static int argc = 1;
    static char arg[] = { 'Q', 't', 'e', 'n', 'v', '\0' };
    static char *argv[] = { arg, nullptr };

    // It's important to save this before QApplicaton is created, because later
    // the ones set by the system will override the factory defaults.
    QStyle *fusionStyle = QStyleFactory::create("fusion");
    QPalette defaultFusionPalette = fusionStyle->standardPalette();
    delete fusionStyle;

    // Let widgets with style sheets inherit palette changes from the application.
    QApplication::setAttribute(Qt::AA_UseStyleSheetPropagationInWidgetStyles);
    app = new QApplication(argc, argv);

    globalPrefs = new QSettings(QDir::homePath() + "/.qtenvrc", QSettings::IniFormat);
    checkQSettingsStatus(globalPrefs);
    localPrefs = new QSettings(".qtenvrc", QSettings::IniFormat);
    checkQSettingsStatus(localPrefs);

    // Apply saved style preference before setting up the UI
    QStyle *baseStyle = nullptr; // use system default
    QString stylePref = getPref("application-style", "").toString();
    if (!stylePref.isEmpty()) {
        // QApplication::setStyle docs state that it's recommended to call it
        // before the QApplication instance is created, but some styles (e.g.
        // Breeze, Kvantum) crash when created before the QApplication instance.
        baseStyle = QStyleFactory::create(stylePref);
        if (!baseStyle)
            std::cerr << "Warning: The requested application style '" << stylePref.toStdString() << "' is not available. Falling back to the default style." << std::endl;
    }
    app->setStyle(new QtenvProxyStyle(baseStyle));

    if (getPref("application-reset-palette", false).toBool())
        app->setPalette(defaultFusionPalette);

    initIconResources();
    notifyPaletteChanged();
    initFontsResource();

    QFontDatabase::addApplicationFont(":/fonts/FiraCode-Regular");
    QFontDatabase::addApplicationFont(":/fonts/FiraCode-Bold");

    pauseEventLoop = new QEventLoop(app);

    messageAnimator = new MessageAnimator(&logBuffer);

    restoreOptsFromPrefs();
    setLogLevel(opt->logLevel); // we have to tell cLog the level we want
    displayUpdateController = new DisplayUpdateController();

    // create windowtitle prefix
    if (getParsimNumPartitions() > 0) {
        char tmp[32];
        snprintf(tmp, sizeof(tmp), "Proc %d/%d - ", getParsimProcId(), getParsimNumPartitions());
        windowTitlePrefix = tmp;
    }

    mainWindow = new MainWindow(this);

    initFonts();
    updateQtFonts();

    moduleLayouter.loadSeeds();

    mainInspector = static_cast<GenericObjectInspector *>(addEmbeddedInspector(InspectorFactory::get("GenericObjectInspectorFactory"), mainWindow->getObjectInspectorArea()));
    mainNetworkView = static_cast<ModuleInspector *>(addEmbeddedInspector(InspectorFactory::get("ModuleInspectorFactory"), mainWindow->getMainInspectorArea()));
    mainLogView = static_cast<LogInspector *>(addEmbeddedInspector(InspectorFactory::get("LogInspectorFactory"), mainWindow->getLogInspectorArea()));
    mainTimeLine = static_cast<TimeLineInspector *>(addEmbeddedInspector(InspectorFactory::get("TimeLineInspectorFactory"), mainWindow->getTimeLineArea()));
    mainObjectTree = static_cast<ObjectTreeInspector *>(addEmbeddedInspector(InspectorFactory::get("ObjectTreeInspectorFactory"), mainWindow->getObjectTreeArea()));
    mainObjectTree->setObject(getSimulation());

    connect(mainNetworkView, SIGNAL(inspectedObjectChanged(cObject *,cObject *)), mainLogView, SLOT(setObject(cObject *)));
    connect(mainNetworkView, SIGNAL(inspectedObjectChanged(cObject *,cObject *)), mainInspector, SLOT(setObject(cObject *)));
    connect(mainNetworkView, &ModuleInspector::inspectedObjectChanged, this, [this](cObject *newObj, cObject *) {
        // NOTE: this should always succeed anyway
        if (cModule *module = dynamic_cast<cModule *>(newObj))
            mainObjectTree->highlightModule(module);
    });

    // Connect object tree Enter key navigation to main graphics area
    connect(mainObjectTree, SIGNAL(showInGraphicsRequested(cObject *)), mainNetworkView, SLOT(setObject(cObject *)));

    // Connect graphics clicks to tree highlighting
    connect(mainNetworkView, &Inspector::selectionChanged, this, [this](cObject *obj) {
        if (cModule *module = dynamic_cast<cModule *>(obj))
            mainObjectTree->highlightModule(module);
    });

    connect(&moduleLayouter, &ModuleLayouter::layoutVisualisationStarts, mainWindow, &MainWindow::enterLayoutingMode);
    connect(&moduleLayouter, &ModuleLayouter::layoutVisualisationEnds, mainWindow, &MainWindow::exitLayoutingMode);
    connect(mainWindow, &MainWindow::closed, &moduleLayouter, &ModuleLayouter::stop);
    connect(mainWindow->getStopAction(), &QAction::triggered, &moduleLayouter, &ModuleLayouter::stop);

    QApplication::processEvents(); // Part of the hack for Apple Menu functionality, see a few lines up.

    mainWindow->show();
    mainWindow->raise(); // Part of the hack for Apple Menu functionality, see a few lines up.

    mainWindow->restoreGeometry();
    mainInspector->setFocus();
    mainWindow->activateWindow();

    // We have to wait a bit for the window manager to process the trauma of having to show a window,
    // and only then pop up the RunSelectionDialog. If done instantly, our request to place it
    // centered over the MainWindow might get ignored/overridden.
    QTimer::singleShot(500, this, &Qtenv::initialSetUpConfiguration);

    // needs to be set here too, the setting in the Designer wasn't enough on Mac
    QApplication::setWindowIcon(QIcon(":/logo/logo128m"));

    try {
        setLogFormat(opt->logFormat.c_str());
    }
    catch (std::exception&) {
        // ignore
    }

    //
    // RUN
    //
    exitCode = QApplication::exec();

    //
    // SHUTDOWN
    //

    if (simulationState == SIM_READY && callFinishOnExitFlag)
        finishSimulation();

    // saving the open toplevel inspectors to the .qtenvrc file
    storeInspectors(false);

    // delete network if not yet done
    if (simulationState != SIM_NONET && simulationState != SIM_FINISHCALLED)
        notifyLifecycleListeners(LF_ON_RUN_END);
    getSimulation()->deleteNetwork();

    // close all inspectors before exiting,
    // making a copy of the list to avoid iterator invalidation
    // (inspectors will be removed from the main list when tey are deleted)
    InspectorList inspectorsCopy = inspectors;
    for (auto insp : inspectorsCopy)
        delete insp;
    inspectors.clear();

    IOsgViewer::uninit();

    // clear log
    logBuffer.clear();

    moduleLayouter.saveSeeds();

    storeOptsInPrefs();

    delete messageAnimator;
    messageAnimator = nullptr;
    delete displayUpdateController;
    displayUpdateController = nullptr;

    // pull down inspector factories
    inspectorfactories.clear();

    FigureRenderer::clearRendererCache();

    mainWindow->storeGeometry();
    saveFonts();

    delete mainWindow;
    mainWindow = nullptr;

    delete globalPrefs;
    globalPrefs = nullptr;
    delete localPrefs;
    localPrefs = nullptr;

    delete pauseEventLoop;
    pauseEventLoop = nullptr;

    delete app;
    app = nullptr;
}

void Qtenv::printUISpecificHelp()
{
    out << "\n";
    out << "Qtenv-specific information:\n";
    out << "    Qtenv allows the user to select a simulation run interactively.\n";
    out << "    The -c and -r options only serve as hints or default values for\n";
    out << "    the GUI.\n";
}

void Qtenv::rebuildSim()
{
    if (isConfigRun)
        newRun(std::string(getConfigEx()->getActiveConfigName()).c_str(), getConfigEx()->getActiveRunNumber());
    else if (getSimulation()->getNetworkType() != nullptr)
        newNetwork(getSimulation()->getNetworkType()->getName());
    else
        confirm(INFO, "Choose File|New Network or File|New Run.");
}

void Qtenv::runSimulation(RunMode mode, simtime_t until_time, eventnumber_t until_eventnum, cMessage *until_msg, cModule *until_module,
                          bool stopOnMsgCancel)
{
    if (!isPaused())
        ASSERT(simulationState == SIM_NEW || simulationState == SIM_READY);

    setSimulationRunMode(mode);

    runUntil.time = until_time;
    runUntil.eventNumber = until_eventnum;
    runUntil.msg = until_msg;
    runUntil.module = until_module;  // Note: this is NOT supported with RUNMODE_EXPRESS
    runUntil.stopOnMsgCancel = stopOnMsgCancel;

    stopSimulationFlag = false;
    simulationState = SIM_RUNNING;
    // if there's some animating to do before the event, only do that if stepping.

    if (isPaused()) {
        requestQuitFromPausePointEventLoop(mode);
        return;
    }

    doNextEventInStep = getSimulation()->isTrapOnNextEventRequested() || displayUpdateController->rightBeforeEvent();

    updateStatusDisplay();
    QApplication::processEvents();

    startClock();
    notifyLifecycleListeners(LF_ON_SIMULATION_RESUME);
    try {
        // funky while loop to handle switching to and from EXPRESS mode....
        bool cont = true;
        while (cont) {
            if (runMode == RUNMODE_EXPRESS)
                cont = doRunSimulationExpress();
            else
                cont = doRunSimulation();
        }
        if (runMode != RUNMODE_NORMAL) { // in NORMAL mode, doRunSimulation() already calls refreshDisplay() after each event
            if (runMode != RUNMODE_FAST)
                messageAnimator->updateAnimations();
            callRefreshDisplay();
        }
        simulationState = SIM_READY;
        notifyLifecycleListeners(LF_ON_SIMULATION_PAUSE);
    }
    catch (cTerminationException& e) {
        simulationState = SIM_TERMINATED;
        stoppedWithTerminationException(e);
        notifyLifecycleListeners(LF_ON_SIMULATION_SUCCESS);
        displayException(e);
    }
    catch (std::exception& e) {
        simulationState = SIM_ERROR;
        stoppedWithException(e);
        notifyLifecycleListeners(LF_ON_SIMULATION_ERROR);
        displayException(e);
        reportUnusedEntriesAfterError();
    }
    stopClock();
    stopSimulationFlag = false;

    messageAnimator->setShowAnimations(true);
    loggingEnabled = true;
    runUntil.msg = nullptr;

    runMode = RUNMODE_NOT_RUNNING;
    displayUpdateController->setRunMode(runMode);
    mainWindow->setGuiForRunmode(RUNMODE_NOT_RUNNING);
    if (!messageAnimator->isHoldActive())
        messageAnimator->setMarkedModule(getSimulation()->guessNextModule());

    if (simulationState == SIM_TERMINATED) {
        // call wrapper around simulation.callFinish() and simulation.endRun()
        //
        // NOTE: if the simulation is in SIM_ERROR, we don't want endRun() to be
        // called yet, because we want to allow the user to force finish() from
        // the GUI -- and finish() has to precede endRun(). endRun() will be called
        // just before a new network gets set up, or on Qtenv shutdown.
        //
        finishSimulation();
    }

    messageAnimator->updateAnimations();
    updateStatusDisplay();
    callRefreshDisplaySafe();
    callRefreshInspectors();
}

void Qtenv::setSimulationRunMode(RunMode mode)
{
    // We want to skip even in STEP mode, because we want the
    // next event to be executed immediately.
    skipHoldAnimations();

    if (mode == RUNMODE_STEP) { // if the user wants to step,
        // then if we are in between events, not stopped right before the next event, jumping there
        displayUpdateController->skipToNextEvent();
        // finally we indicate that the next event should be executed, and we should not stop before that
        doNextEventInStep = true;
    }

    runMode = mode;
}

void Qtenv::setSimulationRunUntil(simtime_t until_time, eventnumber_t until_eventnum, cMessage *until_msg, bool stopOnMsgCancel)
{
    runUntil.time = until_time;
    runUntil.eventNumber = until_eventnum;
    runUntil.msg = until_msg;
    runUntil.stopOnMsgCancel = stopOnMsgCancel;
}

void Qtenv::setSimulationRunUntilModule(cModule *until_module)
{
    runUntil.module = until_module;
}

// note: if restart is true and the interval did elapse, also updates "since" (sets it to the current time)
inline bool elapsed(long millis, int64_t& since, bool restart)
{
    int64_t now = opp_get_monotonic_clock_usecs();

    bool ret = (now - since) >= millis * 1000;
    if (ret && restart)
        since = now;
    return ret;
}

bool Qtenv::doRunSimulation()
{
    //
    // IMPORTANT:
    // The following variables may change during execution (as a result of user interaction
    // during QApplication::processEvents()
    //  - runmode, runUntil.time, runUntil.eventNumber, runUntil.msg, runUntil.module;
    //  - stopsimulation_flag
    //
    cSimulation *sim = getSimulation();
    speedometer.start(sim->getSimTime());
    loggingEnabled = true;
    bool firstevent = true;

    while (true) {
        if (runMode == RUNMODE_EXPRESS)
            return true;  // should continue, but in a different mode

        displayUpdateController->setRunMode(runMode);
        bool stoppedBeforeEventReached = !displayUpdateController->animateUntilNextEvent();

        if (runMode != RUNMODE_FAST)
            performHoldAnimations();
        else
            skipHoldAnimations();

        // if there is no event, we have to let the control through to
        // takeNextEvent, and it will terminate the simulation with an exception.
        if (stoppedBeforeEventReached && sim->guessNextEvent())
            break;

        // if there is no event, we have to let the control through to
        // takeNextEvent, and it will terminate the simulation with an exception.
        if (runMode == RUNMODE_STEP && !doNextEventInStep && sim->guessNextEvent())
            break;

        // query which module will execute the next event
        cEvent *event = sim->takeNextEvent();
        if (!event)
            break;  // takeNextEvent() interrupted (parsim)

        // "run until message": stop if desired event was reached
        if (runUntil.msg && event == runUntil.msg) {
            sim->putBackEvent(event);
            break;
        }

        // if stepping locally in module, we stop both immediately
        // *before* and *after* executing the event in that module,
        // but we always execute at least one event
        cModule *mod = event->isMessage() ? static_cast<cMessage *>(event)->getArrivalModule() : nullptr;
        bool untilmodule_reached = runUntil.module && moduleContains(runUntil.module, mod);
        if (untilmodule_reached && !firstevent) {
            sim->putBackEvent(event);
            break;
        }
        firstevent = false;

        ASSERT(simTime() <= event->getArrivalTime());
        sim->setSimTime(event->getArrivalTime());

        messageAnimator->setShowAnimations((runMode == RUNMODE_NORMAL || runMode == RUNMODE_STEP || runMode == RUNMODE_FAST) || untilmodule_reached);

        speedometer.addEvent(sim->getSimTime());

        doNextEventInStep = false;

        // do a simulation step
        sim->executeEvent(event);

        inspectorsFresh = false;
        pausePointNumber = 0;

        if (messageAnimator->getShowAnimations() && runMode != RUNMODE_FAST)
            performHoldAnimations();
        else
            skipHoldAnimations();

        messageAnimator->setMarkedModule(sim->guessNextModule());

        // flush so that output from different modules don't get mixed
        cLogProxy::flushLastLine();

        // exit conditions
        if (stopSimulationFlag)
            break;

        if (runUntil.time > SIMTIME_ZERO && sim->guessNextSimtime() >= runUntil.time)
            break; // TODO: animate until the target simtime

        if (untilmodule_reached // run until module or message reached:
                || (runUntil.eventNumber > 0 && sim->getEventNumber() + 1 >= runUntil.eventNumber)) {
            displayUpdateController->animateUntilNextEvent();
            callRefreshInspectors();
            break;
        }

        checkTimeLimits();
    }
    return false;
}

bool Qtenv::doRunSimulationExpress()
{
    //
    // IMPORTANT:
    // The following variables may change during execution (as a result of user interaction
    // during QApplication::processEvents():
    //  - runMode, runUntil.time, runUntil.eventNumber, runUntil.msg, runUntil.module;
    //  - stopSimulationFlag
    //  - opt->autoupdateInExpress
    //
    // EXPRESS does not support runUntil.module!
    //

    char info[128];
    snprintf(info, sizeof(info), "** Running in Express mode from event #%" PRId64 "  t=%s ...\n",
            getSimulation()->getEventNumber(), SIMTIME_STR(getSimulation()->getSimTime()));
    logBuffer.addInfo(info);

    // update, just to get the above notice displayed
    callRefreshInspectors();
    QApplication::processEvents();

    // OK, let's begin
    speedometer.start(getSimulation()->getSimTime());
    loggingEnabled = false;

    messageAnimator->setShowAnimations(false);
    messageAnimator->clear();

    int64_t last_update = opp_get_monotonic_clock_usecs();

    bool result = false;
    do {
        cEvent *event = getSimulation()->takeNextEvent();
        if (!event)
            break;  // takeNextEvent() interrupted (parsim)

        // "run until message": stop if desired event was reached
        if (runUntil.msg && event == runUntil.msg) {
            getSimulation()->putBackEvent(event);
            break;
        }

        speedometer.addEvent(getSimulation()->getSimTime());

        getSimulation()->executeEvent(event);
        pausePointNumber = 0;

        // only on every 256. event to make it fast
        if ((getSimulation()->getEventNumber() & 0xff) == 0) {
            // to make the stopDialog more responsive
            if (elapsed(100, last_update, false)) {
                inspectorsFresh = false;
                QApplication::processEvents();
            }

            if (elapsed(opt->updateFreqExpress, last_update, true)) {
                inspectorsFresh = false;
                speedometer.beginNewInterval();  // should precede updateStatusDisplay()
                if (opt->autoupdateInExpress) {
                    callRefreshDisplay();
                    callRefreshInspectors();
                }
                updateStatusDisplay();
                QApplication::processEvents();
                last_update = opp_get_monotonic_clock_usecs();  // exclude UI update time [bug #52]
                if (runMode != RUNMODE_EXPRESS) {
                    result = true;  // should continue, but in a different mode
                    break;
                }
            }
        }

        checkTimeLimits();
    } while (!stopSimulationFlag &&
             (runUntil.time <= SIMTIME_ZERO || getSimulation()->guessNextSimtime() < runUntil.time) &&
             (runUntil.eventNumber <= 0 || getSimulation()->getEventNumber() + 1 < runUntil.eventNumber)
             );

    inspectorsFresh = false;

    snprintf(info, sizeof(info), "** Leaving Express mode at event #%" PRId64 "  t=%s\n",
            getSimulation()->getEventNumber(), SIMTIME_STR(getSimulation()->getSimTime()));
    logBuffer.addInfo(info);

    return result;
}

void Qtenv::startAll()
{
    confirm(INFO, "Not implemented.");
}

void Qtenv::finishSimulation()
{
    // strictly speaking, we shouldn't allow callFinish() after SIM_ERROR, but it comes handy in practice...
    ASSERT(simulationState != SIM_NONET && simulationState != SIM_FINISHCALLED);

    if (simulationState == SIM_NEW || simulationState == SIM_READY) {
        cTerminationException e("The user has finished the simulation");
        stoppedWithTerminationException(e);
    }

    logBuffer.addInfo("** Calling finish() methods of modules\n");

    // now really call finish()
    try {
        getSimulation()->callFinish();
        callRefreshDisplaySafe();
        cLogProxy::flushLastLine();

        checkFingerprint();
        checkUnusedEntries(true);
    }
    catch (std::exception& e) {
        stoppedWithException(e);
        notifyLifecycleListeners(LF_ON_SIMULATION_ERROR);
        displayException(e);
        reportUnusedEntriesAfterError();
    }
    // then endrun
    try {
        notifyLifecycleListeners(LF_ON_RUN_END);
    }
    catch (std::exception& e) {
        notifyLifecycleListeners(LF_ON_SIMULATION_ERROR);
        displayException(e);
    }

    simulationState = SIM_FINISHCALLED;

    updateStatusDisplay();
    callRefreshInspectors();
}

bool Qtenv::checkRunning()
{
    const char *message = nullptr;

    if (getSimulationState() == Qtenv::SIM_RUNNING) {
        if (getQtenv()->isPaused())
            message = "The simulation is paused in the middle of an event -- please first Step the simulation (F4) until the event is done.";
        else
            message = "Sorry, you cannot do this while the simulation is running. Please stop it first.";
    }
    if (getSimulationState() == Qtenv::SIM_BUSY)
        message = "The simulation is waiting for external synchronization -- press STOP to interrupt it.";

    if (message != nullptr) {
        QMessageBox::critical(mainWindow, "Error", message, QMessageBox::Ok);
        return true;
    }
    else
        return false;
}

std::vector<int> Qtenv::resolveRunFilter(const char *configName, const char *runFilter)
{
    return EnvirBase::resolveRunFilter(configName, runFilter);
}

void Qtenv::loadNedFile(const char *fname, const char *expectedPackage, bool isXML)
{
    try {
        getSimulation()->loadNedFile(fname, expectedPackage, isXML);
    }
    catch (std::exception& e) {
        displayException(e);
    }
}

// XXX too similar to newRun
void Qtenv::newNetwork(const char *networkname)
{
    bool networkSetupDone = false;
    try {
        // finish & cleanup previous run if we haven't done so yet
        if (simulationState != SIM_NONET) {
            storeInspectors(true);
            if (simulationState != SIM_FINISHCALLED)
                notifyLifecycleListeners(LF_ON_RUN_END);
            getSimulation()->deleteNetwork();
            simulationState = SIM_NONET;
        }

        refreshDisplayCount = 0;
        messageAnimator->clear();
        displayUpdateController->reset();
        answers.clear();
        logBuffer.clear();
        componentHistory.clear();

        cModuleType *network = resolveNetwork(networkname);
        ASSERT(network);

        // set up new network with config General.
        isConfigRun = false;
        getConfigEx()->activateConfig("General", 0);
        readPerRunOptions();
        opt->networkName = network->getName();  // override config setting
        setupNetwork(network);
        networkSetupDone = true;
        prepareForRun();

        simulationState = SIM_NEW;
        callRefreshDisplay(); // the one without exception handling!

    }
    catch (std::exception& e) {
        notifyLifecycleListeners(LF_ON_SIMULATION_ERROR);
        displayException(e);
        if (networkSetupDone)
            reportUnusedEntriesAfterError();
        simulationState = SIM_ERROR;
    }

    // update GUI
    auto module = getSimulation()->getSystemModule();
    mainNetworkView->setObject(module);
    mainInspector->setObject(module);

    messageAnimator->setShowAnimations(true);  // affects how network graphics is drawn!
    messageAnimator->redrawMessages();
    messageAnimator->setMarkedModule(getSimulation()->guessNextModule());
    updateNetworkRunDisplay();
    updateStatusDisplay();
    callRefreshInspectors();
}

// XXX too similar to newNetwork
void Qtenv::newRun(const char *configname, int runnumber)
{
    bool networkSetupDone = false;
    try {
        // finish & cleanup previous run if we haven't done so yet
        if (simulationState != SIM_NONET) {
            storeInspectors(true);
            if (simulationState != SIM_FINISHCALLED)
                notifyLifecycleListeners(LF_ON_RUN_END);
            getSimulation()->deleteNetwork();
            simulationState = SIM_NONET;
        }

        refreshDisplayCount = 0;
        messageAnimator->clear();
        displayUpdateController->reset();
        answers.clear();
        logBuffer.clear();
        componentHistory.clear();

        // set up new network
        isConfigRun = true;
        getConfigEx()->activateConfig(configname, runnumber);
        readPerRunOptions();

        if (opt->networkName.empty()) {
            confirm(ERROR, "No network specified in the configuration.");
            return;
        }

        cModuleType *network = resolveNetwork(opt->networkName.c_str());
        ASSERT(network);

        setupNetwork(network);
        networkSetupDone = true;
        prepareForRun();

        simulationState = SIM_NEW;
        callRefreshDisplay(); // the one without exception handling!
     }
    catch (std::exception& e) {
        notifyLifecycleListeners(LF_ON_SIMULATION_ERROR);
        displayException(e);
        if (networkSetupDone)
            reportUnusedEntriesAfterError();
        simulationState = SIM_ERROR;
    }

    // update GUI
    auto module = getSimulation()->getSystemModule();
    mainNetworkView->setObject(module);
    mainInspector->setObject(module);

    messageAnimator->setShowAnimations(true);  // affects how network graphics is drawn!
    messageAnimator->redrawMessages();
    messageAnimator->setMarkedModule(getSimulation()->guessNextModule());
    updateNetworkRunDisplay();
    updateStatusDisplay();
    callRefreshInspectors();
}

void Qtenv::setupNetwork(cModuleType *network)
{
    EnvirBase::setupNetwork(network);

    // Set identicon
    QString configName = getConfigEx()->getActiveConfigName();
    int runNumber = getConfigEx()->getActiveRunNumber();
    QString label = configName + " #" + QString::number(runNumber);

    std::string configuredSeed = getConfigEx()->getAsString(CFGID_QTENV_IDENTICON_SEED);
    QString seed = configuredSeed.empty() ? computeSimulationHash() : configuredSeed.c_str();
    mainWindow->updateSimulationIdenticon(label, seed);

    // collapsing all nodes in the object tree, because even if a new network is
    // loaded, there is a chance that some objects will be on the same place
    // (have the same pointer) as some of the old ones, so random nodes may
    // be expanded in the new tree depending on what was expanded before
    // TODO this should be done in the tree view inspector
    // mainwindow->getObjectTree()->collapseAll();
}

QString Qtenv::computeSimulationHash()
{
    cHasher hasher;

    // omnetpp version
    hasher.add(OMNETPP_VERSION_STR);
    hasher.add(OMNETPP_BUILDID);
    hasher.add(OMNETPP_EDITION);

    // basics: working dir, primary inifile, config name, run number
    cConfigurationEx *cfg = getConfigEx();
    hasher.add(getWorkingDir().c_str());
    hasher.add(cfg->getFileName());
    hasher.add(cfg->getActiveConfigName());
    hasher.add(cfg->getActiveRunNumber());
    hasher.add(getParsimProcId());
    hasher.add(getParsimNumPartitions());

    // loaded libs
    for (const std::string& lib : getLoadedExtensionLibraries())
        hasher.add(lib.c_str());

    // itervars
    std::vector<const char *> itervars = cfg->getIterationVariableNames();
    for (const char *itervar : itervars) {
        hasher.add(itervar);
        hasher.add(cfg->getVariable(itervar));
    }

    // configuration contents
    std::vector<const char *> keysValues = cfg->getKeyValuePairs(cConfigurationEx::FILT_ALL);
    for (int i = 0; i < (int)keysValues.size(); i += 2) {
        const char *key = keysValues[i];
        const char *value = keysValues[i+1];
        hasher.add(key);
        hasher.add(value); // should call removeOptionalQuotes() on value, see resultfileutils.cc
    }

    // RNGs
    cIRngManager *rngMgr = getSimulation()->getRngManager();
    for (int i = 0; i < rngMgr->getTotalNumRngs(); i++) {
        cRNG *rng = rngMgr->getGlobalRng(i);
        hasher.add(rng->getClassName());
        hasher.add(rng->str());
    }

    // name, types, parameters and gates of components
    cSimulation *sim = getSimulation();
    int lastId = sim->getLastComponentId();
    for (int id = 0; id <= lastId; ++id) {
        cComponent *component = sim->getComponent(id);
        if (component != nullptr) {
            hasher.add(component->getFullPath().c_str());
            hasher.add(component->getNedTypeName());
            hasher.add(component->getClassName());

            int numParams = component->getNumParams();
            for (int i = 0; i < numParams; ++i) {
                cPar& par = component->par(i);
                hasher.add(par.getName());
                hasher.add(par.unparse().c_str());
            }

            cModule *module = dynamic_cast<cModule *>(component);
            if (module) {
                for (cModule::GateIterator gi(module); !gi.end(); gi++) {
                    cGate *gate = *gi;
                    hasher.add(gate->getFullName());
                    cGate *nextGate = gate->getNextGate();
                    int nextId = (nextGate != nullptr) ? nextGate->getOwnerModule()->getId() : -1;
                    hasher.add(nextId);
                }
            }
        }
    }

    uint64_t hashValue = hasher.getHash();
    return QString::number(hashValue);
}

static void printConfig(std::ostream& out, const std::string& title, cConfigurationEx *cfg, int filterFlag, bool sort)
{
    std::vector<const char *> keysValues = cfg->getKeyValuePairs(filterFlag);
    if (!keysValues.empty()) {
        out << title << ":\n";
        if (sort) {
            std::map<std::string, std::string> map;
            for (int i = 0; i < (int)keysValues.size(); i += 2) {
                const char *key = keysValues[i];
                const char *value = keysValues[i + 1];
                if (!containsKey(map, std::string(key)))  // first occurrence should win
                    map[key] = value;
            }
            for (auto& kv : map) {
                out << "  " << kv.first << " = " << kv.second << "\n";
            }
        }
        else {
            for (int i = 0; i < (int)keysValues.size(); i += 2) {
                const char *key = keysValues[i];
                const char *value = keysValues[i + 1];
                out << "  " << key << " = " << value << "\n";
            }
        }
        out << "\n";
    }
}

std::string Qtenv::getSimulationInfo()
{
    std::stringstream out;

    // command line
    int argc = getArgCount();
    char **argv = getArgVector();
    std::string cmdline;
    for (int i=0; i<argc; i++) {
        if (i > 0) cmdline += " ";
        cmdline += argv[i];
    }

    cConfigurationEx *cfg = getConfigEx();
    int numRunsInConfig = cfg->getNumRunsInConfig(cfg->getActiveConfigName());

    // Basics: working dir, primary inifile, config name, run number, etc
    out << "Command line: " << cmdline << "\n";
    out << "Working dir: " << getWorkingDir().c_str() << "\n";
    out << "Process ID: " << getpid() << "\n";
    out << "\n";

    // env vars
    std::regex envvarRegex("^(PATH|LD_LIBRARY_PATH|DYLD_LIBRARY_PATH|LD_PRELOAD|HOME|USER|HOST|HOSTNAME|COMPUTERNAME|NEDPATH|IMAGE_PATH|OMNETPP_.*|INET_.*|VEINS_.*|SIMULTE_.*|SIMU5G_.*|.*4CORE.*)$");
    std::vector<std::string> envvars;
    for (char **envp = environ; *envp != nullptr; ++envp) {
        std::string envvar = opp_substringbefore(*envp, "=");
        if (std::regex_match(envvar, envvarRegex))
            envvars.push_back(envvar);
    }
    std::sort(envvars.begin(), envvars.end());
    out << "Selected environment variables:\n";
    for (const std::string& envvar : envvars)
        out << "  " << envvar << "=" << opp_nulltoempty(getenv(envvar.c_str())) << "\n";
    out << "\n";

    out << "Primary inifile: " << cfg->getFileName() << "\n";
    out << "Config name: " << cfg->getActiveConfigName() << "\n";
    if (numRunsInConfig == 1)
        out << "Run number: #" << cfg->getActiveRunNumber() << "\n";
    else
        out << "Run number: #" << cfg->getActiveRunNumber() << " (of " << numRunsInConfig << ")\n";
    out << "\n";

    // parallel simulation info
    if (getParsimNumPartitions() > 1)
        out << "Parallel simulation: partition " << getParsimProcId() << " of " << getParsimNumPartitions() << "\n\n";

    auto loadedExtensionLibraries = getLoadedExtensionLibraries();
    if (!loadedExtensionLibraries.empty()) {
        out << "Loaded extension libraries:\n";
        for (const std::string& lib : loadedExtensionLibraries)
        out << "  " << lib << "\n";
        out << "\n";
    }

    out << "OMNeT++ version: " OMNETPP_VERSION_STR << "\n";
    out << "OMNeT++ build: " OMNETPP_BUILDID << "\n";
    out << "OMNeT++ edition: " OMNETPP_EDITION << "\n";
    out << "\n";

    // config variables
    out << "Configuration variables:\n";
    std::vector<const char *> vars = cfg->getPredefinedVariableNames();
    for (const char *var : vars)
        out << "  " << var << " = " << cfg->getVariable(var) << "\n";
    out << "\n";

    // iteration variables
    out << "Iteration variables:\n";
    std::vector<const char *> itervars = cfg->getIterationVariableNames();
    if (itervars.empty())
        out << "  none\n";
    else
        for (const char *itervar : itervars)
            out << "  " << itervar << " = " << cfg->getVariable(itervar) << "\n";
    out << "\n";

    // config options
    printConfig(out, "Configuration options", cfg, cConfigurationEx::FILT_GLOBAL_CONFIG, true);
    printConfig(out, "Per-object configuration options", cfg, cConfigurationEx::FILT_PER_OBJECT_CONFIG, false);
    printConfig(out, "Parameter configuration", cfg, cConfigurationEx::FILT_PARAM, false);

    // RNGs, FES, etc.
    out << "RNGs:\n";
    cIRngManager *rngMgr = getSimulation()->getRngManager();
    for (int i = 0; i < rngMgr->getTotalNumRngs(); i++) {
        cRNG *rng = rngMgr->getGlobalRng(i);
        out << "  rng[" << i << "]: " << rng->getClassName() << ", " << rng->str() << "\n";
    }
    out << "\n";

    // FES, scheduler, result managers, etc
    cSimulation *sim = getSimulation();
    out << "Scheduler, result recording, etc.:\n";
    out << "  FES: " << sim->getFES()->getClassName() << ", " << sim->getFES()->str() << "\n";
    out << "  scheduler: " << sim->getScheduler()->getClassName() << " " << sim->getScheduler()->str() << "\n";
    if (outScalarManager)
        out << "  output scalar manager: " << outScalarManager->getClassName() << "\n";
    if (outvectorManager)
        out << "  output vector manager: " << outvectorManager->getClassName() << "\n";
    if (eventlogManager)
        out << "  eventlog manager: " << eventlogManager->getClassName() << "\n";
    if (snapshotManager)
        out << "  snapshot manager: " << snapshotManager->getClassName() << "\n";
    out << "\n";

    // name, types, parameters and gates of components
    int lastId = sim->getLastComponentId();
    for (int id = 0; id <= lastId; ++id) {
        cComponent *component = sim->getComponent(id);
        if (component != nullptr) {
            out << (component->isModule() ? "module " : "channel ") << component->getFullPath();
            out << " (" << component->getNedTypeName() << ", " << component->getClassName() << "): " << component->str() << "\n";
            int numParams = component->getNumParams();
            for (int i = 0; i < numParams; ++i) {
                cPar& par = component->par(i);
                out << "  " << par.getName() << " = " << par.str() << "\n";
            }

            cModule *module = dynamic_cast<cModule *>(component);
            if (module) {
                for (cModule::GateIterator gi(module); !gi.end(); gi++) {
                    cGate *gate = *gi;
                    out << "  " << gate->getFullName() << ": " << gate->str() << "\n";
                }
            }
            out << "\n";
        }
    }

    return out.str();
}

Inspector *Qtenv::inspect(cObject *obj, InspectorType type, bool ignoreEmbedded)
{
    // first, try finding and displaying existing inspector
    Inspector *inspector = findFirstInspector(obj, type, ignoreEmbedded);
    if (inspector) {
        if (inspector->isToplevelInspector())
            inspector->showWindow();
        return inspector;
    }

    InspectorFactory *factory = findInspectorFactoryFor(obj, type);
    if (!factory) {
        confirm(ERROR, opp_stringf("Class '%s' has no associated inspectors.", obj->getClassName()).c_str());
        return nullptr;
    }

    InspectorType actualType = factory->getInspectorType();
    inspector = findFirstInspector(obj, actualType, ignoreEmbedded);
    if (inspector) {
        if (inspector->isToplevelInspector())
            inspector->showWindow();
        return inspector;
    }

    // create inspector
    inspector = factory->createInspector(mainWindow, true);
    if (!inspector) {
        // message: object has no such inspector
        confirm(ERROR, opp_stringf("Class '%s' has no '%s' inspector.", obj->getClassName(), insptypeNameFromCode(type)).c_str());
        return nullptr;
    }

    connect(inspector, SIGNAL(selectionChanged(cObject *)), this, SLOT(onSelectionChanged(cObject *)));
    connect(inspector, SIGNAL(objectDoubleClicked(cObject *)), this, SLOT(onObjectDoubleClicked(cObject *)));
    connect(inspector, SIGNAL(inspectedObjectChanged(cObject *,cObject *)), this, SLOT(updateStoredInspector(cObject *,cObject *)));

    // everything ok, finish inspector
    inspectors.push_back(inspector);

    try {
        inspector->setObject(obj);
    }
    catch (std::exception& e) {
        displayException(e);
    }
    return inspector;
}

Inspector *Qtenv::addEmbeddedInspector(InspectorFactory *factory, QWidget *parent)
{
    Inspector *insp = factory->createInspector(parent, false);
    inspectors.push_back(insp);

    connect(insp, SIGNAL(selectionChanged(cObject *)), this, SLOT(onSelectionChanged(cObject *)));
    connect(insp, SIGNAL(objectDoubleClicked(cObject *)), this, SLOT(onObjectDoubleClicked(cObject *)));

    insp->refresh();
    return insp;
}

Inspector *Qtenv::findFirstInspector(const cObject *obj, InspectorType type, bool ignoreEmbedded)
{
    for (auto insp : inspectors) {
        if (insp->getObject() == obj && insp->getType() == type && (!ignoreEmbedded || insp->isToplevelInspector()))
            return insp;
    }
    return nullptr;
}

void Qtenv::deleteInspector(Inspector *insp)
{
    ASSERT(insp->isToplevelInspector());
    ASSERT(insp->testAttribute(Qt::WA_DeleteOnClose));
    ASSERT(std::find(inspectors.begin(), inspectors.end(), insp) != inspectors.end());

    // this will also make Qt call delete on it later, because of the Qt::WA_DeleteOnClose attribute
    delete insp;
}

void Qtenv::inspectorDeleted(Inspector *insp)
{
    // this should be idempotent, because of Inspector::closeEvent()
    inspectors.remove(insp);
}

void Qtenv::callRefreshDisplay()
{
    ASSERT(simulationState != SIM_ERROR && simulationState != SIM_NONET);

    LogLevel oldLogLevel = cLog::logLevel;
    if (opt->noLoggingRefreshDisplay)
        setLogLevel(LOGLEVEL_OFF);

    try {
        getSimulation()->callRefreshDisplay();
        ++refreshDisplayCount;
    } catch (std::exception&) {
        inspectorsFresh = false;
        setLogLevel(oldLogLevel);
        throw;
    }

    inspectorsFresh = false;
    setLogLevel(oldLogLevel);
}

void Qtenv::callRefreshDisplaySafe()
{
    try { // if we are _in_ a callback, inside deleteNetwork, the state might not have been updated yet...
        if (simulationState != SIM_ERROR && simulationState != SIM_NONET && getSimulation()->getSystemModule())
            callRefreshDisplay();
    }
    catch (std::exception& e) {
        ASSERT(simulationState != SIM_ERROR); // the exception must have come from refreshDisplay calls in the model
        simulationState = SIM_ERROR;
        stoppedWithException(e);
        notifyLifecycleListeners(LF_ON_SIMULATION_ERROR);
        displayException(e);
        reportUnusedEntriesAfterError();
    }
}

void Qtenv::refreshInspectors()
{
    // update inspectors
    for (auto it : inspectors)
        it->refresh();

    messageAnimator->updateNextEventMarkers();
    messageAnimator->redrawMessages();

    // clear the change flags on all inspected canvases
    for (auto it : inspectors)
        it->postRefresh();

    // try opening "pending" inspectors
    restoreInspectors();

    inspectorsFresh = true;
}

void Qtenv::callRefreshInspectors()
{
    try {
        refreshInspectors();
    }
    catch (std::exception& e) {
        simulationState = SIM_ERROR;
        stoppedWithException(e);
        notifyLifecycleListeners(LF_ON_SIMULATION_ERROR);
        displayException(e);
    }
}

void Qtenv::createSnapshot(const char *label)
{
    getSimulation()->snapshot(getSimulation(), label);
}

void Qtenv::performHoldAnimations()
{
    displayUpdateController->setRunMode(runMode);
    messageAnimator->updateAnimations();
    displayUpdateController->animateUntilHoldEnds();
}

void Qtenv::skipHoldAnimations()
{
    // TODO

    messageAnimator->skipCurrentHoldingAnims();
    displayUpdateController->skipHold();
    messageAnimator->updateAnimations();
}

std::string Qtenv::getWindowTitle()
{
    const char *configName = getConfigEx()->getActiveConfigName();
    int runNumber = getConfigEx()->getActiveRunNumber();
    const char *inifile = getConfigEx()->getFileName();

#ifdef NDEBUG
    bool ndebug = true;
#else
    bool ndebug = false;
#endif

    std::stringstream os;
    os << OMNETPP_PRODUCT "/Qtenv (" << (ndebug ? "release" : "debug") << ") - " << getWindowTitlePrefix();
    if (opp_isempty(configName))
        os << "No network";
    else
        os << configName << " #" << runNumber;
    if (!opp_isempty(inifile))
        os << " - " << inifile;
    os << " - " << getWorkingDir();
    return os.str();
}

void Qtenv::updateNetworkRunDisplay()
{
    mainWindow->updateNetworkRunDisplay();
    mainWindow->setWindowTitle(getWindowTitle().c_str());
}

void Qtenv::updateSimtimeDisplay()
{
    mainWindow->updateSimtimeDisplay();
}

void Qtenv::updateStatusDisplay()
{
    mainWindow->updateStatusDisplay();
}

void Qtenv::addEventToLog(cEvent *event)
{
    cObject *target = event->getTargetObject();
    cMessage *msg = event->isMessage() ? static_cast<cMessage *>(event) : nullptr;
    cModule *module = msg ? msg->getArrivalModule() : nullptr;

    char banner[2*MAX_OBJECTFULLPATH+2*MAX_CLASSNAME+60];
    const char *endbuf = banner + sizeof(banner);
    banner[0] = '\0';

    // produce banner text if enabled
    if (opt->printEventBanners) {
        char *p = banner;
        p += snprintf(p, endbuf-p, "** Event #%" PRId64 "  t=%s  ",
                    getSimulation()->getEventNumber(),
                    SIMTIME_STR(getSimulation()->getSimTime()));

        if (opt->shortBanners) {
            // just object names
            if (target)
                p += snprintf(p, endbuf-p, "%s ", target->getFullPath().c_str());
            p += snprintf(p, endbuf-p, "on %s", event->getFullName());
        }
        else {
            // print event and module type names and IDs, too
            if (module)
                p += snprintf(p, endbuf-p, "%s (%s, id=%d) ",
                            module->getFullPath().c_str(),
                            module->getComponentType()->getName(),
                            module->getId());
            else if (target)
                p += snprintf(p, endbuf-p, "%s (%s) ",
                            target->getFullPath().c_str(),
                            target->getClassName());
            if (msg)
                p += snprintf(p, endbuf-p, " on %s%s (%s, id=%" PRId64 ")",
                            msg->isSelfMessage() ? "selfmsg " : "",
                            msg->getFullName(),
                            msg->getClassName(),
                            msg->getId());
            else
                p += snprintf(p, endbuf-p, " on %s (%s)",
                            event->getFullName(),
                            event->getClassName());
        }
        strcpy(p, "\n");
    }

    // insert into log buffer
    logBuffer.addEvent(getSimulation()->getEventNumber(), getSimulation()->getSimTime(), module, banner);
}

void Qtenv::displayException(std::exception& ex)
{
    // print exception text into main window
    cException *e = dynamic_cast<cException *>(&ex);
    if (e && e->getSimulationStage() != CTX_NONE) {
        std::string txt = opp_stringf("<!> %s\n", e->getFormattedMessage().c_str());
        logBuffer.addInfo(txt.c_str());
    }

    showException(ex);
}

void Qtenv::componentInitBegin(cComponent *component, int stage)
{
    EnvirBase::componentInitBegin(component, stage);

    auto logLevel = getPref(QString("ComponentLogLevels/") + component->getFullPath().c_str());
    if (logLevel.isValid() && logLevel.canConvert(QVariant::Int))
        setComponentLogLevel(component, (LogLevel)logLevel.toInt());

    if (!opt->printInitBanners || runMode == RUNMODE_EXPRESS)
        return;

    // produce banner text
    char banner[MAX_OBJECTFULLPATH+60];
    snprintf(banner, sizeof(banner), "Initializing %s %s, stage %d\n",
            component->isModule() ? "module" : "channel", component->getFullPath().c_str(), stage);

    // insert into log buffer
    logBuffer.addInitialize(component, banner);
}

void Qtenv::setSilentEventFilters(const char *filterLines)
{
    // parse into tmp
    MatchExpressions tmp;
    try {
        StringTokenizer tokenizer(filterLines, "\n");
        while (tokenizer.hasMoreTokens()) {
            const char *line = tokenizer.nextToken();
            if (!opp_isblank(line)) {
                tmp.push_back(new MatchExpression());
                tmp.back()->setPattern(line, false, true, true);
            }
        }
    }
    catch (std::exception& e) {  // parse error
        for (auto & i : tmp)
            delete i;
        throw;
    }
    // parsing successful, store the result
    for (auto & silentEventFilter : silentEventFilters)
        delete silentEventFilter;
    silentEventFilterLines = opp_trim(filterLines) + "\n";
    silentEventFilters = tmp;
}

bool Qtenv::isSilentEvent(cMessage *msg)
{
    MatchableObjectAdapter wrappedMsg(MatchableObjectAdapter::FULLNAME, msg);
    for (auto & silentEventFilter : silentEventFilters)
        if (silentEventFilter->matches(&wrappedMsg))
            return true;

    return false;
}

//=========================================================================

void Qtenv::readOptions()
{
    EnvirBase::readOptions();

    cConfiguration *cfg = getConfig();

    opt->extraStack = (size_t)cfg->getAsDouble(CFGID_QTENV_EXTRA_STACK);

    const char *s = args->optionValue('c');
    opt->defaultConfig = s ? s : cfg->getAsString(CFGID_QTENV_DEFAULT_CONFIG);

    const char *r = args->optionValue('r');
    opt->runFilter = r ? r : cfg->getAsString(CFGID_QTENV_DEFAULT_RUN);
}

void Qtenv::readPerRunOptions()
{
    bool origDebugOnErrors = debugOnErrors;

    EnvirBase::readPerRunOptions();

    // don't let the configuration turn off a debug-on-errors setting that the user (presumably) turned
    // on manually, using the menu
    if (origDebugOnErrors == true && debugOnErrors == false)
        debugOnErrors = true;
}

void Qtenv::initialSetUpConfiguration()
{
    if (checkRunning())
        return;

    std::string config;
    int run = -1;

    auto conf = getConfigEx();

    if (conf->getConfigNames().empty()) {
        mainWindow->configureNetwork();
        return;
    }
    else {
        try {
            // defaultConfig and runFilter are what were specified in either the omnetpp.ini file or as a command line argument
            RunSelectionDialog dialog(conf, opt->defaultConfig, opt->runFilter, mainWindow);

            // only show if needed, but if cancelled, stop.
            if (dialog.needsShowing() && !dialog.exec())
                return;

            config = dialog.getConfigName();
            run = dialog.getRunNumber();
        }
        catch (std::exception& e) {
            // if nonexistent config was given as argument or the run filter couldn't be applied, etc...
            displayException(e);
            return;
        }
    }

    mainWindow->busy("Setting up run...");
    newRun(config.c_str(), run);
    mainWindow->busy();
    mainWindow->reflectConfigOnUi();

    QTimer::singleShot(0, mainWindow, &MainWindow::activateWindow);

    // limited "run until event" feature -- the "-Xev=123" option should cause Qtenv to run until event #123
    std::string stopEventNumberString;
    for (std::string xarg : args->optionValues('X'))
        if (opp_stringbeginswith(xarg.c_str(), "ev="))
            stopEventNumberString = xarg.substr(3); // no break -- choose last value
    if (!stopEventNumberString.empty()) {
        eventnumber_t stopEventNumber = opp_atoll(stopEventNumberString.c_str());
        runSimulation(RUNMODE_FAST, 0, stopEventNumber, nullptr, nullptr);
    }
}

void Qtenv::askParameter(cPar *par, bool unassigned)
{
    // use a value entered by the user earlier ("[x] use this value for similar parameters")
    std::string key = std::string(((cComponent *)par->getOwner())->getNedTypeName()) + ":" + par->getName();
    if (answers.find(key) != answers.end()) {
        std::string answer = answers[key];
        par->parse(answer.c_str());
        return;
    }

    // really ask
    bool success = false;
    bool useForAll = false;
    while (!success) {
        cProperties *props = par->getProperties();
        cProperty *prop = props->get("prompt");
        std::string prompt = prop ? prop->getValue(cProperty::DEFAULTKEY) : "";
        if (prompt.empty())
            prompt = std::string("Enter parameter '") + par->getFullPath() + "':";

        std::string reply;
        std::string title = unassigned ? "Unassigned Parameter" : "Requested to Ask Parameter";
        std::string defaultValue = par->unparse();
        bool ok = inputDialog(title.c_str(), prompt.c_str(),
                    "Use this value for all similar parameters",
                    defaultValue.c_str(), reply, useForAll);
        if (!ok)
            throw cRuntimeError(E_CANCEL);

        try {
            par->parse(reply.c_str());
            success = true;
            if (useForAll)
                answers[key] = reply;
        }
        catch (std::exception& e) {
            printfmsg("%s -- please try again.", e.what());
        }
    }
}

bool Qtenv::idle()
{
    // process UI events
    eState origsimstate = simulationState;
    simulationState = SIM_BUSY;

    displayUpdateController->idle();

    simulationState = origsimstate;

    return stopSimulationFlag;
}

void Qtenv::pausePoint()
{
    if (getSimulation()->getSimulationStage() != CTX_EVENT)
        return;

    ASSERT(!pauseEventLoop->isRunning());
    ++pausePointNumber;

    if (getStopSimulationFlag() || isExpressMode())
        return;

    if (runMode != RUNMODE_FAST) {
        updateSimtimeDisplay();
        callRefreshInspectors();
    }

    // have to do it _before_ the blocking event loop,
    // and this will also process GUI events anyway
    if (runMode != RUNMODE_FAST && messageAnimator->getShowAnimations() && opt->animationEnabled)
        performHoldAnimations();
    else
        skipHoldAnimations();

    // only actually blocking the execution of the event if the user stepped
    if (runMode == RUNMODE_STEP) {
        // pop out all the "play" buttons
        mainWindow->setGuiForRunmode(RUNMODE_NOT_RUNNING);

        displayUpdateController->pause();
        pauseEventLoop->exec();
        displayUpdateController->resume();

        mainWindow->setGuiForRunmode(runMode);
    }

    if (getSimulation()->isTrapOnNextEventRequested()) {
        getSimulation()->clearTrapOnNextEvent();
        if (ensureDebugger())
            DEBUG_TRAP;
        // YOU ARE ABOUT TO LEAVE THE pausePoint() CALL YOU REQUESTED -- SELECT "STEP OUT" IN YOUR DEBUGGER
    }
}

void Qtenv::requestQuitFromPausePointEventLoop(RunMode continueIn)
{
    ASSERT(pauseEventLoop->isRunning());
    pauseEventLoop->quit();
    runMode = continueIn;
}

bool Qtenv::ensureDebugger(cRuntimeError *error)
{
    bool debuggerPresent = detectDebugger() == DebuggerPresence::PRESENT;

    QString title;
    QString message;

    if (error) {
        title = "Runtime Error";
        message = QString("A runtime error occurred:\n\n") +
                error->getFormattedMessage().c_str();
        error->displayed = true;

        if (debuggerPresent)
            message += "\n\nDebug now?";
    }
    else if (!debuggerPresent) {
        title = "Debugging Requested";
        message = "You requested debugging.";
    }

    if (!debuggerPresent) {
        std::string debuggerCommand = makeDebuggerCommand();
        if (!debuggerCommand.empty())
            message += QString("\n\nLaunch a debugger with the following command?\n\n") + debuggerCommand.c_str();
    }

    QMessageBox messageBox(QMessageBox::Icon::Question, title, message, QMessageBox::NoButton, getMainWindow());

    QPushButton *acceptButton;

    if (debuggerPresent)
        acceptButton = messageBox.addButton("Break into debugger", QMessageBox::AcceptRole);
    else {
        acceptButton = messageBox.addButton("Launch debugger then break", QMessageBox::AcceptRole);
        messageBox.addButton("Just break (likely crash)", QMessageBox::DestructiveRole);
    }

    messageBox.addButton(error ? "Ignore" : "Cancel", QMessageBox::RejectRole);

    messageBox.setDefaultButton(acceptButton);

    QMessageBox::ButtonRole clickedRole = QMessageBox::AcceptRole;

    if (!message.isEmpty()) {
        messageBox.exec();
        clickedRole = messageBox.buttonRole(messageBox.clickedButton());
    }

    if (clickedRole == QMessageBox::RejectRole)
        return false; // the user doesn't want to debug now
    else if (debuggerPresent || clickedRole == QMessageBox::DestructiveRole)
        return true; // either we can safely TRAP, or the user told us to do it (even if we didn't detect a debugger)
    else if (debuggerAttachmentPermitted() != DebuggerAttachmentPermission::DENIED)
        attachDebugger();
    else { // no debugger, and can't attach either
        QMessageBox::critical(getMainWindow(), "Debugger Attachment Blocked",
                    "No attached debugger was detected, and your current system setup does not "
                    "permit attaching a debugger to a non-child process.\nStart your simulation "
                    "in a debugger, or see this for how to allow on-demand attachment:\n\n"
                    "https://askubuntu.com/questions/41629/after-upgrade-gdb-wont-attach-to-process/41656#41656",
                    QMessageBox::StandardButton::Close);

        // The user might have allowed attachment and attached a debugger
        // while the dialog was up, so let's check again.
    }

    return detectDebugger() != DebuggerPresence::NOT_PRESENT;
}

void Qtenv::objectDeleted(cObject *object)
{
    if (object == runUntil.msg) {
        // message to "run until" deleted -- stop the simulation by other means
        runUntil.msg = nullptr;
        runUntil.eventNumber = getSimulation()->getEventNumber();
        if (simulationState == SIM_RUNNING || simulationState == SIM_BUSY)
            confirm(INFO, "Message to run until has just been deleted.");
    }

    if (messageAnimator && object == messageAnimator->getMarkedModule())
        messageAnimator->setMarkedModule(nullptr);

    Q_EMIT objectDeletedSignal(object);

    // TODO: use signals
    for (InspectorList::iterator it = inspectors.begin(); it != inspectors.end(); ) {
        InspectorList::iterator next = it;
        ++next;
        Inspector *insp = *it;

        insp->objectDeleted(object);

        it = next;
    }
}

void Qtenv::simulationEvent(cEvent *event)
{
    EnvirBase::simulationEvent(event);

    if (loggingEnabled)
        addEventToLog(event);  // must be done here, because eventnum and simtime are updated inside executeEvent()

    displayUpdateController->simulationEvent();

    if (messageAnimator->getShowAnimations() && opt->animationEnabled) {
        if (event->isMessage()) {
            cMessage *msg = static_cast<cMessage *>(event);
            cGate *arrivalGate = msg->getArrivalGate();
            if (!arrivalGate)
                return;

            if (loggingEnabled)
                logBuffer.delivery(msg);

            if (!isSilentEvent(msg)) {
                // if arrivalgate is connected, msg arrived on a connection, otherwise via sendDirect()
                if (arrivalGate->getPreviousGate())
                    messageAnimator->delivery(msg);
                else
                    messageAnimator->deliveryDirect(msg);
            }

            // deliveries must be played immediately, since we
            // are right before the processing of the message,
            // and it would disappear otherwise
            if (runMode != RUNMODE_FAST)
                performHoldAnimations();
            else
                skipHoldAnimations();
        }
    }
}

void Qtenv::messageScheduled(cMessage *msg)
{
    EnvirBase::messageScheduled(msg);
}

void Qtenv::messageCancelled(cMessage *msg)
{
    if (msg == runUntil.msg && runUntil.stopOnMsgCancel) {
        if (simulationState == SIM_RUNNING || simulationState == SIM_BUSY)
            confirm(INFO, opp_stringf("Run-until message '%s' got cancelled.", msg->getFullName()).c_str());
        runUntil.msg = nullptr;
        runUntil.eventNumber = getSimulation()->getEventNumber();  // stop the simulation using the event number limit
    }
    EnvirBase::messageCancelled(msg);
}

void Qtenv::beginSend(cMessage *msg, const SendOptions& options)
{
    EnvirBase::beginSend(msg, options);

    if (loggingEnabled)
        logBuffer.beginSend(msg, options);

    if (messageAnimator->getShowAnimations() && opt->animationEnabled && !isSilentEvent(msg))
        messageAnimator->beginSend(msg, options);
}

void Qtenv::messageSendDirect(cMessage *msg, cGate *toGate, const ChannelResult& result)
{
    EnvirBase::messageSendDirect(msg, toGate, result);

    if (loggingEnabled)
        logBuffer.messageSendDirect(msg, toGate, result);

    if (messageAnimator->getShowAnimations() && opt->animationEnabled && !isSilentEvent(msg))
        messageAnimator->sendDirect(msg, msg->getSenderModule(), toGate, result);
}

void Qtenv::messageSendHop(cMessage *msg, cGate *srcGate)
{
    EnvirBase::messageSendHop(msg, srcGate);

    if (loggingEnabled)
        logBuffer.messageSendHop(msg, srcGate);

    if (messageAnimator->getShowAnimations() && opt->animationEnabled && !isSilentEvent(msg)) {
        bool isLastHop = srcGate->getNextGate() == msg->getArrivalGate();
        messageAnimator->sendHop(msg, srcGate, isLastHop);
    }
}

void Qtenv::messageSendHop(cMessage *msg, cGate *srcGate, const cChannel::Result& result)
{
    EnvirBase::messageSendHop(msg, srcGate, result);

    if (loggingEnabled)
        logBuffer.messageSendHop(msg, srcGate, result);

    if (messageAnimator->getShowAnimations() && opt->animationEnabled && !isSilentEvent(msg)) {
        bool isLastHop = srcGate->getNextGate() == msg->getArrivalGate();
        messageAnimator->sendHop(msg, srcGate, isLastHop, result);
    }
}

void Qtenv::endSend(cMessage *msg)
{
    EnvirBase::endSend(msg);

    if (loggingEnabled)
        logBuffer.endSend(msg);

    if (messageAnimator->getShowAnimations() && opt->animationEnabled && !isSilentEvent(msg))
        messageAnimator->endSend(msg);
}

void Qtenv::messageDeleted(cMessage *msg)
{
    EnvirBase::messageDeleted(msg);

    if (messageAnimator)
        messageAnimator->removeMessagePointer(msg);
}

void Qtenv::componentMethodBegin(cComponent *fromComp, cComponent *toComp, const char *methodFmt, va_list va, bool silent)
{
    va_list va2;
    va_copy(va2, va);  // see bug #107
    EnvirBase::componentMethodBegin(fromComp, toComp, methodFmt, va2, silent);
    va_end(va2);

    if (messageAnimator->getShowAnimations() && opt->animateMethodCalls && messageAnimator) {
        static char methodText[MAX_METHODCALL];
        vsnprintf(methodText, MAX_METHODCALL, opp_nulltoempty(methodFmt), va);
        methodText[MAX_METHODCALL-1] = '\0';

        messageAnimator->methodcallBegin(fromComp, toComp, methodText, silent);
    }
}

void Qtenv::componentMethodEnd()
{
    EnvirBase::componentMethodEnd();

    if (messageAnimator->getShowAnimations() && opt->animateMethodCalls && messageAnimator)
        messageAnimator->methodcallEnd();
}

void Qtenv::moduleCreated(cModule *newmodule)
{
    EnvirBase::moduleCreated(newmodule);

    cModule *mod = newmodule->getParentModule();

    for (auto & inspector : inspectors) {
        ModuleInspector *insp = isModuleInspectorFor(mod, inspector);
        if (insp)
            insp->submoduleCreated(newmodule);
    }
}

void Qtenv::moduleDeleted(cModule *module)
{
    EnvirBase::moduleDeleted(module);

    componentHistory.componentDeleted(module);

    moduleLayouter.clearLayout(module);
    moduleLayouter.forgetPosition(module);

    cModule *mod = module->getParentModule();

    for (auto & inspector : inspectors) {
        ModuleInspector *insp = isModuleInspectorFor(mod, inspector);
        if (insp)
            insp->submoduleDeleted(module);
    }
}

void Qtenv::moduleReparented(cModule *module, cModule *oldParent, int oldId)
{
    EnvirBase::moduleReparented(module, oldParent, oldId);

    componentHistory.componentReparented(module, oldParent, oldId);

    // pretend it got deleted from under the 1st module, and got created under the 2nd
    for (auto & inspector : inspectors) {
        ModuleInspector *insp = isModuleInspectorFor(oldParent, inspector);
        if (insp)
            insp->submoduleDeleted(module);
    }

    cModule *mod = module->getParentModule();
    for (auto & inspector : inspectors) {
        ModuleInspector *insp = isModuleInspectorFor(mod, inspector);
        if (insp)
            insp->submoduleCreated(module);
    }
}

void Qtenv::connectionCreated(cGate *srcgate)
{
    EnvirBase::connectionCreated(srcgate);

    // notify compound module where the connection (whose source is this gate) is displayed
    cModule *notifymodule = nullptr;
    if (srcgate->getType() == cGate::OUTPUT)
        notifymodule = srcgate->getOwnerModule()->getParentModule();
    else
        notifymodule = srcgate->getOwnerModule();

    for (auto inspector : inspectors)
        if (ModuleInspector *insp = isModuleInspectorFor(notifymodule, inspector))
            insp->connectionCreated(srcgate);
}

void Qtenv::connectionDeleted(cGate *srcgate)
{
    EnvirBase::connectionDeleted(srcgate);

    if (srcgate->getChannel())
        componentHistory.componentDeleted(srcgate->getChannel());

    // notify compound module where the connection (whose source is this gate) is displayed
    // note: almost the same code as above
    cModule *notifymodule;
    if (srcgate->getType() == cGate::OUTPUT)
        notifymodule = srcgate->getOwnerModule()->getParentModule();
    else
        notifymodule = srcgate->getOwnerModule();

    for (auto inspector : inspectors)
        if (ModuleInspector *insp = isModuleInspectorFor(notifymodule, inspector))
            insp->connectionDeleted(srcgate);
}

void Qtenv::displayStringChanged(cComponent *component)
{
    EnvirBase::displayStringChanged(component);

    if (cModule *module = dynamic_cast<cModule *>(component))
        moduleDisplayStringChanged(module);
    else if (cChannel *channel = dynamic_cast<cChannel *>(component))
        channelDisplayStringChanged(channel);
}

void Qtenv::getImageSize(const char *imageName, double& outWidth, double& outHeight)
{
    auto size = icons.getImage(imageName)->size();
    outWidth = size.width();
    outHeight = size.height();
}

void Qtenv::getTextExtent(const cFigure::Font& font, const char *text, double& outWidth, double& outHeight, double& outAscent)
{
    if (!*text) {
        outWidth = outHeight = outAscent = 0;
        return;
    }

    std::string typeFace = font.typeface.c_str();
    if (typeFace.empty())
        typeFace = canvasFont.family().toStdString();

    int pointSize = font.pointSize;
    if (pointSize <= 0)
        pointSize = canvasFont.pointSize();

    QFont f(typeFace.c_str(), pointSize);

    f.setBold(font.style & cFigure::FONT_BOLD);
    f.setItalic(font.style & cFigure::FONT_ITALIC);
    f.setUnderline(font.style & cFigure::FONT_UNDERLINE);

    QFontMetricsF metrics(f);

    QStringList lines = QString(text).split(QChar('\n'));

    double w = 0;
    for (const auto& l : lines)
        w = std::max(metrics.boundingRect(l).width(), w);

    outWidth = w;
    // No need to account for interline leading, or use lineSpacing,
    // as the default QGraphicsSimpleTextItem (wrongly) uses line
    // height to advance the baseline, so this is "correct".
    outHeight = lines.length() * metrics.height();
    outAscent = metrics.ascent();
}

void Qtenv::appendToImagePath(const char *directory)
{
    icons.loadImages(directory);
}

void Qtenv::loadImage(const char *fileName, const char *imageName)
{
    icons.loadImage(fileName, imageName);
}

cFigure::Rectangle Qtenv::getSubmoduleBounds(const cModule *submodule)
{
    cObject *parentObject = static_cast<cObject*>(submodule->getParentModule());

    // If no inspector inspects the parent of submodule, will fall back to these, which is reasonable methinks.
    double zoomFactor = 1.0;
    double iconScale = 1.0;

    // This is the inspector (if any) that will convert the submodule rectangle
    // into canvas coordinates. It will only be guaranteed to be correct when
    // viewed in this inspector, since the zoom level and the icon scaling
    // both affect the submodule rectangle relative to the canvas, and they
    // are not shared among different inspector instances viewing the same
    // module, in contrast with the layout, which is global (now...).
    // All other inspectors will display the canvas the same way as this one,
    // except the submodule boundary in those will not necessarily match up with
    // the rectangle on the canvas that we're going to return from here right now.
    // The one embedded module inspector takes precedence, but if it's not
    // suitable, we try finding another one, a top-level.
    ModuleInspector *primaryInsp = (mainNetworkView->getObject() == parentObject)
            ? mainNetworkView
            : dynamic_cast<ModuleInspector*>(findFirstInspector(parentObject, INSP_GRAPHICAL, true));

    if (primaryInsp) {
        zoomFactor = primaryInsp->getZoomFactor();
        iconScale = primaryInsp->getImageSizeFactor();
    }

    // If we passed these two parameters directly to the layouter, it would return the rectangle in scene
    // coordinates. (This is really useful for us to draw the non-canvas parts of the network, like
    // connections and messages, but not quite for the model.) Those are the ones that get bigger when
    // zoomed in, unlike canvas coords, which stay the same, only the "output" is transformed with zoom.
    // So to make both the size and the position match perfectly, we have to pretend that there is no zoom.
    // This way when the rectangle is mapped back again from canvas coordinates into scene coordinates with a
    // simple scaling by the zoom factor (in both position and size of course), everyone will be happy.
    // Note though that the ratio of the icon factor and the zoom factor is still important, because the submodule
    // can have the appearance of one or both of an icon and a shape (box or oval). The shape scales only with
    // zoom, so dividing that with the zoom level obviously gives one, but the icon is scaled independently,
    // with the icon size factor, so that's why the division is there.
    QRectF r = moduleLayouter.getModuleRectangle(const_cast<cModule *>(submodule), 1.0, iconScale / zoomFactor);
    return cFigure::Rectangle(r.x(), r.y(), r.width(), r.height());
}

std::vector<cFigure::Point> Qtenv::getConnectionLine(const cGate *sourceGate)
{
    const cGate *nextGate = sourceGate ? sourceGate->getNextGate() : nullptr;
    if (!nextGate)
        return {};

    cModule *parentObject = (sourceGate->getType() == cGate::OUTPUT)
        ? sourceGate->getOwnerModule()->getParentModule()
        : sourceGate->getOwnerModule();

    ModuleInspector *primaryInsp = (mainNetworkView->getObject() == parentObject)
            ? mainNetworkView
            : dynamic_cast<ModuleInspector*>(findFirstInspector(parentObject, INSP_GRAPHICAL, true));

    if (!primaryInsp)
        return {};

    double zoomFactor = primaryInsp->getZoomFactor();

    QPolygonF poly = primaryInsp->getConnectionLine(const_cast<cGate *>(sourceGate));

    if (poly.isEmpty())
        return {};

    std::vector<cFigure::Point> result;
    for (const QPointF& pt : poly)
        result.push_back(cFigure::Point(pt.x(), pt.y()) / zoomFactor);
    return result;
}

double Qtenv::getZoomLevel(const cModule *module)
{
    const cObject *object = static_cast<const cObject*>(module);

    // This is the inspector (if any) which we will ask for the zoom level.
    // It will only be guaranteed to be correct in this inspector, since the
    // zoom level is not shared among different inspector instances viewing the
    // same module. The one embedded module inspector takes precedence, but if
    // it's not suitable, we try finding another one, a top-level.
    ModuleInspector *primaryInsp = (mainNetworkView->getObject() == object)
            ? mainNetworkView
            : dynamic_cast<ModuleInspector*>(findFirstInspector(object, INSP_GRAPHICAL, true));

    return primaryInsp ? primaryInsp->getZoomFactor() : NAN;
}

double Qtenv::getAnimationTime() const
{
    return displayUpdateController->getAnimationTime();
}

double Qtenv::getAnimationSpeed() const
{
    return displayUpdateController->getAnimationSpeed();
}

double Qtenv::getRemainingAnimationHoldTime() const
{
    return std::max(0.0, displayUpdateController->getAnimationHoldEndTime() - displayUpdateController->getAnimationTime());
}

void Qtenv::channelDisplayStringChanged(cChannel *channel)
{
    cGate *gate = channel->getSourceGate();

    // notify module inspector which displays connection
    cModule *notifymodule;
    if (gate->getType() == cGate::OUTPUT)
        notifymodule = gate->getOwnerModule()->getParentModule();
    else
        notifymodule = gate->getOwnerModule();

    for (auto inspector : inspectors)
        if (ModuleInspector *insp = isModuleInspectorFor(notifymodule, inspector))
            insp->displayStringChanged(gate);
}

void Qtenv::moduleDisplayStringChanged(cModule *module)
{
    // refresh inspector where this module is a submodule
    cModule *parentmodule = module->getParentModule();

    for (auto inspector : inspectors)
        if (ModuleInspector *insp = isModuleInspectorFor(parentmodule, inspector))
            insp->displayStringChanged(module);

    // refresh inspector where this module is the parent (i.e. this is a
    // background display string change)
    for (auto inspector : inspectors) {
        if (ModuleInspector *insp = isModuleInspectorFor(module, inspector))
            insp->displayStringChanged();
    }
}

void Qtenv::onSelectionChanged(cObject *object)
{
    mainInspector->setObject(object);
}

void Qtenv::onObjectDoubleClicked(cObject *object)
{
    if (cModule *module = dynamic_cast<cModule *>(object)) {
        mainNetworkView->setObject(module);
    }
    else {
        inspect(object, INSP_DEFAULT, true);
    }
}

void Qtenv::bubble(cComponent *component, const char *text)
{
    EnvirBase::bubble(component, text);

    if (!opt->showBubbles)
        return;

    if (component->getParentModule()) {
        cModule *enclosingmod = component->getParentModule();
        for (auto inspector : inspectors)
            if (ModuleInspector *insp = isModuleInspectorFor(enclosingmod, inspector))
                insp->bubble(component, text);
    }
}

void Qtenv::confirm(DialogKind kind, const char *msg)
{
    if (!mainWindow) {
        // fallback in case Qt didn't fire up correctly
        const char *prefix = kind==ERROR ? "Error: " : kind==WARNING ? "Warning: " : "";
        out << "\n<!> " << prefix << msg << endl << endl;
    }
    else {
        switch (kind) {
        case INFO: QMessageBox::information(mainWindow, "Confirm", msg, QMessageBox::StandardButton::Ok); break;
        case WARNING: QMessageBox::warning(mainWindow, "Warning", msg, QMessageBox::StandardButton::Ok); break;
        case ERROR: QMessageBox::critical(mainWindow, "Error", msg, QMessageBox::StandardButton::Ok); break;
        }
    }
}

void Qtenv::displayWarning(const char *text)
{
    std::string msg = std::string("<!> Warning: ") + text + "\n";
    logBuffer.addInfo(msg.c_str());
}

void Qtenv::alert(const char *msg)
{
    confirm(WARNING, msg);
}

void Qtenv::log(cLogEntry *entry)
{
    EnvirBase::log(entry);

    if (!loggingEnabled)
        return;

    std::string prefix = logFormatter.formatPrefix(entry);
    const char *s = entry->text;
    int n = entry->textLength;

    // rough guard against forgotten "\n"'s in the code
    const int maxLen = 5000;
    if (n > maxLen) {
        const char *ellipsis = "... [line too long, truncated]\n";
        strcpy(const_cast<char *>(s) + maxLen - strlen(ellipsis), ellipsis);  // khmm...
        n = maxLen;
    }

    // insert into log buffer
    if (getSimulation()->getContextType() == CTX_SCHEDULER) {
        if (!logBuffer.getEntries().back()->isScheduler()) {
            std::string message = "** Scheduler after event #" + std::to_string(getSimulation()->getEventNumber());
            logBuffer.addScheduler(message.c_str());
        }
        logBuffer.addLogLine(entry->logLevel, prefix.c_str(), s, n);
    }
    else {
        cModule *module = getSimulation()->getContextModule();
        ContextType type = getSimulation()->getContextType();

        if (module || type == CTX_EVENT)
            logBuffer.addLogLine(entry->logLevel, prefix.c_str(), s, n);
        else
            logBuffer.addInfo(s, n);
    }
}

bool Qtenv::inputDialog(const char *title, const char *prompt,
        const char *checkboxLabel, const char *defaultValue,
        std::string& outResult, bool& inoutCheckState)
{
    QDialog *dialog = new QDialog(mainWindow);
    dialog->setFont(boldFont);
    dialog->setWindowTitle(title);

    QVBoxLayout *layout = new QVBoxLayout();
    layout->addWidget(new QLabel(prompt));
    QLineEdit *edit = new QLineEdit(opp_nulltoempty(defaultValue));
    layout->addWidget(edit);

    QCheckBox *checkBox = nullptr;
    if (checkboxLabel) {
        checkBox = new QCheckBox(checkboxLabel);
        layout->addWidget(checkBox);
    }

    QDialogButtonBox *buttonBox = new QDialogButtonBox(QDialogButtonBox::Ok | QDialogButtonBox::Cancel, Qt::Horizontal);
    connect(buttonBox, SIGNAL(accepted()), dialog, SLOT(accept()));
    connect(buttonBox, SIGNAL(rejected()), dialog, SLOT(reject()));
    layout->addWidget(buttonBox);

    dialog->setLayout(layout);

    if (dialog->exec() == QDialog::Rejected)
        return false;

    outResult = edit->text().toStdString();
    if (checkBox)
        inoutCheckState = checkBox->isChecked();

    delete dialog;
    return true;
}

void Qtenv::showException(std::exception& e)
{
    if (cRuntimeError *runtimeError = dynamic_cast<cRuntimeError*>(&e))
        // do not pop up dialog if this error was already displayed
        // (by the dialog that asks the user if they want a debugger)
        if (runtimeError->displayed)
            return;

    confirm(dynamic_cast<cTerminationException*>(&e) ? INFO : ERROR, getFormattedMessage(e).c_str());
}

std::string Qtenv::gets(const char *prompt, const char *defaultReply)
{
    cModule *mod = getSimulation()->getContextModule();
    std::string title = mod ? mod->getFullPath() : getSimulation()->getNetworkType()->getName();
    std::string result;
    bool dummy;
    bool ok = inputDialog(title.c_str(), prompt, nullptr, defaultReply, result, dummy);
    if (!ok)
        throw cRuntimeError(E_CANCEL);
    return result;
}

bool Qtenv::askYesNo(const char *question)
{
    cModule *mod = getSimulation()->getContextModule();
    std::string title = mod ? mod->getFullPath() : getSimulation()->getNetworkType()->getName();

    switch (QMessageBox::question(getMainWindow(), title.c_str(), question,
                                  QMessageBox::Yes | QMessageBox::No)) { // XXX: should allow cancel?
        case QMessageBox::Yes: return true;
        case QMessageBox::No:  return false;
        default: throw cRuntimeError(E_CANCEL);
    }
}

unsigned Qtenv::getExtraStackForEnvir() const
{
    return opt->extraStack;
}

QPoint Qtenv::getDefaultStopDialogCorner(const QPoint& offset)
{
    auto insp = getQtenv()->getMainModuleInspector();
    return insp->mapToGlobal(insp->contentsRect().topRight() + offset);  // not covering the toolbar
}

void Qtenv::setPref(const QString& key, const QVariant& value)
{
    QSettings *settings = (isLocalPrefKey(key) ? localPrefs : globalPrefs);
    if (value.isValid())
        settings->setValue(key, value);
    else
        settings->remove(key);
}

QVariant Qtenv::getPref(const QString& key, const QVariant& defaultValue)
{
    QSettings *settings = (isLocalPrefKey(key) ? localPrefs : globalPrefs);
    return settings->value(key, defaultValue);
}

QStringList Qtenv::getKeysInPrefGroup(const QString &prefGroup)
{
    globalPrefs->beginGroup(prefGroup);
    auto keys = globalPrefs->allKeys();
    globalPrefs->endGroup();
    return keys;
}

void Qtenv::runSimulationLocal(RunMode runMode, cObject *object, Inspector *insp)
{
    MainWindow *mainWindow = getQtenv()->getMainWindow();
    if (mainWindow->isRunning()) {
        mainWindow->setGuiForRunmode(runMode, true);
        getQtenv()->setSimulationRunMode(runMode);
        mainWindow->setRunUntilModule(insp);
    }
    else {
        if (!mainWindow->networkReady())
            return;
        mainWindow->setGuiForRunmode(runMode, true);
        if (object == nullptr && insp)
            object = insp->getObject();

        cModule *mod = dynamic_cast<cModule *>(object);
        if (!mod) {
            // TODO log "object is not a module"
            return;
        }
        getQtenv()->runSimulation(runMode, 0, 0, nullptr, mod);
        mainWindow->setGuiForRunmode(RUNMODE_NOT_RUNNING);
    }
}

void Qtenv::refOsgNode(osg::Node *scene)
{
    IOsgViewer::refNode(scene);
}

void Qtenv::unrefOsgNode(osg::Node *scene)
{
    IOsgViewer::unrefNode(scene);
}

void Qtenv::inspect()
{
    QVariant variant = static_cast<QAction *>(QObject::sender())->data();
    if (variant.isValid()) {
        auto data = variant.value<InspectActionData>();
        inspect(data.object, data.type, true);
    }
}

void Qtenv::runUntilModule()
{
    QVariant variant = static_cast<QAction *>(QObject::sender())->data();
    if (variant.isValid()) {
        RunUntilNextEventActionData data = variant.value<RunUntilNextEventActionData>();
        runSimulationLocal(data.runMode, data.object, data.insp);
    }
}

void Qtenv::runUntilMessage()
{
    QVariant variant = static_cast<QAction *>(QObject::sender())->data();
    if (variant.isValid()) {
        auto data = variant.value<RunUntilActionData>();
        getQtenv()->getMainWindow()->runUntilMsg(static_cast<cMessage *>(data.object), data.runMode);
    }
}

void Qtenv::excludeMessage()
{
    QVariant variant = static_cast<QAction *>(QObject::sender())->data();
    if (variant.isValid())
        getQtenv()->getMainWindow()->excludeMessageFromAnimation(variant.value<cObject *>());
}

void Qtenv::utilitiesSubMenu()
{
    auto action = dynamic_cast<QAction *>(sender());
    if (action) {
        auto variant = action->data();
        if (variant.isValid()) {
            CopyActionData data = variant.value<CopyActionData>();
            InspectorUtil::copyToClipboard(static_cast<cMessage *>(data.object), data.copy);
        }
    }
}

void Qtenv::viewNedSource()
{
    QAction *action = qobject_cast<QAction *>(sender());
    if (!action)
        return;

    cComponent *component = dynamic_cast<cComponent *>(action->data().value<cObject *>());
    if (!component)
        return;

    cComponentType *componentType = component->getComponentType();
    std::string documentation = componentType->getNedSource();
    QString title = QString("NED Source: ") + componentType->getName();

    FileEditor *editor = new FileEditor(getMainWindow());
    editor->setContent(QString::fromStdString(documentation));
    editor->setWindowTitle(title);
    editor->setDisplayFilename(QString("From ") + componentType->getSourceFileName());
    editor->setReadOnly(true);
    editor->setAttribute(Qt::WA_DeleteOnClose);
    editor->show();
}

void Qtenv::setComponentLogLevel()
{
    auto action = dynamic_cast<QAction *>(sender());
    if (action) {
        auto variant = action->data();
        if (variant.isValid() && variant.canConvert<ComponentLogActionData>()) {
            auto data = variant.value<ComponentLogActionData>();
            setComponentLogLevel(data.component, data.logLevel, true);
        }
    }
}

// the save parameter will be false when restoring the levels from the prefs
// without it, the loglevels of all children would be erased when restoring
// the level of one of its ancestor components
void Qtenv::setComponentLogLevel(cComponent *component, LogLevel level, bool save)
{
    cCollectObjectsOfTypeVisitor<cComponent> v;  // should include the component itself
    v.process(component);
    cComponent **objs = (cComponent **)v.getArray();

    for (int i = 0; i < v.getArraySize(); ++i) {
        // have to remove the explicitly saved loglevels of the children, so
        // they won't have their old levels restored in the next session
        if (save)
            setPref(QString("ComponentLogLevels/") + objs[i]->getFullPath().c_str(), QVariant());
        objs[i]->setLogLevel(level);
    }

    // only saving the pref for the one which got explicitly set, the restoring
    // part will take care of the descendants (and the ini file won't grow too much)
    // have to do this after the removal up there, because component is in objs
    if (save)
        setPref(QString("ComponentLogLevels/") + component->getFullPath().c_str(), level);
}

void Qtenv::initFonts()
{
    // TODO Check default time font in Windows and Mac
#ifdef Q_OS_WIN
    // Windows
    defaultFonts.boldFont = getFirstAvailableFontFamily({ "Segoe UI", "MS Sans Serif", "Arial" }, 9);
    defaultFonts.canvasFont = defaultFonts.boldFont;
    defaultFonts.timelineFont = getFirstAvailableFontFamily({ "Segoe Condensed", "Gill Sans MT Condensed", "Liberation Sans Narrow" }, defaultFonts.boldFont.pointSize(), defaultFonts.boldFont);
    defaultFonts.logFont = getFirstAvailableFontFamily({ "Fira Code", "DejaVu Sans Mono", "Courier New", "Consolas", "Terminal" }, 9);
    defaultFonts.timeFont = defaultFonts.boldFont;
    defaultFonts.timeFont.setPointSize(12);
#elif defined(Q_OS_MACOS)
    // Mac
    defaultFonts.boldFont = getFirstAvailableFontFamily({ "Lucida Grande", "Helvetica" }, 13);
    defaultFonts.canvasFont = defaultFonts.boldFont;
    defaultFonts.timelineFont = getFirstAvailableFontFamily({ "Arial Narrow" }, defaultFonts.boldFont.pointSize(), defaultFonts.boldFont);
    defaultFonts.logFont = getFirstAvailableFontFamily({ "Fira Code", "Monaco", "Courier" }, 13);
    defaultFonts.timeFont = defaultFonts.boldFont;
    defaultFonts.timeFont.setPointSize(16);
#else
    // Linux and other systems
    defaultFonts.boldFont = getFirstAvailableFontFamily({ "Ubuntu", "Arial", "Verdana", "Helvetica", "Tahoma", "DejaVu Sans", "Nimbus Sans L", "FreeSans", "Sans" }, 9);
    defaultFonts.canvasFont = defaultFonts.boldFont;
    defaultFonts.timelineFont = getFirstAvailableFontFamily({ "Ubuntu Condensed", "Arial Narrow", "DejaVu Sans Condensed" }, defaultFonts.boldFont.pointSize(), defaultFonts.boldFont);
    defaultFonts.logFont = getFirstAvailableFontFamily({ "Fira Code", "Ubuntu Mono", "DejaVu Sans Mono", "Courier New", "FreeMono", "Courier" }, 9);
    defaultFonts.timeFont = defaultFonts.boldFont;
    defaultFonts.timeFont.setPointSize(12);
#endif

    auto initFont = [this](const QString &key, QFont &font, const QFont &defaultFont) {
        QStringList sl = getPref("Fonts/" + key).toStringList();
        if (sl.length() == 2) {
            bool ok = false;
            int size = sl[1].toInt(&ok);
            if (ok) {
                font = QFont(sl[0], size);
                return;
            }
        }
        font = defaultFont;
    };

    initFont("bold", boldFont, defaultFonts.boldFont);
    initFont("canvas", canvasFont, defaultFonts.canvasFont);
    initFont("timeline", timelineFont, defaultFonts.timelineFont);
    initFont("log", logFont, defaultFonts.logFont);
    initFont("time", timeFont, defaultFonts.timeFont);
}

// Returns the first font family from the given preference list that is
// available on the system. If none are available, returns defaultValue.
QFont Qtenv::getFirstAvailableFontFamily(std::initializer_list<QString> preferenceList, int pointSize, QFont defaultValue)
{
    QFontDatabase fontDb;
    for (QString str : preferenceList) {
        QFont font = fontDb.font(str, "Normal", pointSize);
        if (font != QFont())
            return font;
    }
    return defaultValue;
}

void Qtenv::saveFonts()
{
    auto saveFont = [this](const QString &key, const QFont &font) {
        setPref("Fonts/" + key, QStringList() << font.family() << QString::number(font.pointSize()));
    };

    saveFont("bold", boldFont);
    saveFont("canvas", canvasFont);
    saveFont("timeline", timelineFont);
    saveFont("log", logFont);
    saveFont("time", timeFont);
}

void Qtenv::notifyPaletteChanged()
{
    // The lightness cutoff is halfway between the two monochrome icon colors.
    darkIconTheme = app->palette().window().color().lightnessF() < 0.6;
    // Styles can recolor disabled pixmaps even when the SVG variant stays the same.
    Q_EMIT paletteChanged();
}

void Qtenv::updateQtFonts()
{
    Q_EMIT fontChanged();
    mainWindow->setStyleSheet(
                // if we dont reapply the font here, it will be overwritten with the default, because Qt.
                "* { font: " + QString::number(boldFont.pointSize()) + "pt " + boldFont.family() + "; } "
                "QLabel#simTimeLabel, QLabel#eventNumLabel { font: " + QString::number(timeFont.pointSize()) + "pt " + timeFont.family() + ";"
                "background-color: palette(base); border: 1px solid palette(mid); }"
                // avoids too tall toolbars on Mac
                "QToolButton { width: 24px; height: 24px; margin: 0px; }"
                // makes tool buttons tighty packed, background explicitly painted, frame disabled
                "QToolBar { spacing: 0px; background: palette(window); border-style: none; icon-size: 24px; }"
          #ifdef Q_WS_MAC // Mac-specific workarounds
                // replacing the ugly default gradient
                "QToolBar::separator { background: palette(window); }"
                "QToolButton { background: palette(window); }"

                // as a workaround to a Qt4 bug, should be unnecessary with Qt5
                // (vertical splitter handles had white background without this,
                // but this makes the little dots on them disappear...)
                "QSplitter::handle { background-color: palette(window); }"
          #endif
        );
}

//======================================================================
// dummy function to force Unix linkers collect all symbols needed

void _dummy_for_genericobjectinspector();
void _dummy_for_moduleinspector();
void _dummy_for_loginspector();
void _dummy_for_histograminspector();
void _dummy_for_outputvectorinspector();
void _dummy_for_objecttreeinspector();

void _dummy_func()
{
    _dummy_for_genericobjectinspector();
    _dummy_for_moduleinspector();
    _dummy_for_loginspector();
    _dummy_for_histograminspector();
    _dummy_for_outputvectorinspector();
    _dummy_for_objecttreeinspector();
}

}  // namespace qtenv
}  // namespace omnetpp
