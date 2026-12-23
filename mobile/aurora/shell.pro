TARGET = @id@
AURORAAPP_ICONS = @icons@
TEMPLATE = app
CONFIG += auroraapp c++14 link_pkgconfig
QT += quick qml dbus
PKGCONFIG += aurorawebview
SOURCES += main.cpp
DISTFILES += qml/Shell.qml qml/Profile.js $$TARGET.desktop rpm/$$TARGET.spec
